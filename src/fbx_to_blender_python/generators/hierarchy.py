"""親子関係の復元コード生成。bpy には依存しない。

親子関係は object_id で結び付ける。オブジェクト名は参照キーに使わない。
"""

from __future__ import annotations

from dataclasses import dataclass

from fbx_to_blender_python.generators.helpers import INDENT, GenerationError, comment_token, py_float, py_str
from fbx_to_blender_python.schema import ObjectData, SceneData

MESH = "MESH"
EMPTY = "EMPTY"
ARMATURE = "ARMATURE"
SUBSTITUTE = "SUBSTITUTE"
SKIPPED = "SKIPPED"

NATIVE_OBJECT_TYPES = frozenset({"MESH", "EMPTY"})
SUPPORTED_PARENT_TYPES = frozenset({"OBJECT"})
BONE_PARENT_TYPES = frozenset({"BONE", "BONE_RELATIVE"})


def restorable_armature_ids(scene: SceneData) -> set[str]:
    from fbx_to_blender_python.armature_validator import armature_restorable

    return {armature.armature_id for armature in scene.armatures if armature_restorable(armature)}


@dataclass(frozen=True)
class ObjectPlan:
    """IR のオブジェクトをどう生成するか。"""

    object_id: str
    action: str
    original_type: str
    reason: str = ""

    @property
    def generated(self) -> bool:
        return self.action != SKIPPED


def original_type_of(obj: ObjectData) -> str:
    return obj.original_type or obj.object_type


def validate_hierarchy(scene: SceneData) -> None:
    """存在しない親への参照と親子関係の循環を検出する。"""
    by_id = {obj.object_id: obj for obj in scene.objects}
    details: list[str] = []
    for obj in scene.objects:
        if obj.parent_id is not None and obj.parent_id not in by_id:
            details.append(
                f"MISSING_PARENT_OBJECT: オブジェクト {obj.object_id} が存在しない親 {obj.parent_id} を参照しています。"
            )
    if details:
        raise GenerationError(
            "存在しない親オブジェクトへの参照があるため、コード生成を中止しました。",
            code="MISSING_PARENT_OBJECT",
            details=details,
        )

    state: dict[str, int] = {}
    for obj in scene.objects:
        if state.get(obj.object_id) == 2:
            continue
        path: list[str] = []
        current: str | None = obj.object_id
        while current is not None:
            if state.get(current) == 2:
                break
            if state.get(current) == 1:
                cycle = path[path.index(current) :] + [current]
                raise GenerationError(
                    f"親子関係が循環しています: {' -> '.join(cycle)}",
                    code="OBJECT_HIERARCHY_CYCLE",
                    details=[f"OBJECT_HIERARCHY_CYCLE: {' -> '.join(cycle)}"],
                )
            state[current] = 1
            path.append(current)
            current = by_id[current].parent_id
        for node in path:
            state[node] = 2


def plan_objects(scene: SceneData) -> dict[str, ObjectPlan]:
    """各オブジェクトの生成方法を決める。

    MESH、EMPTY、抽出済み ARMATURE はそのまま生成する。
    未抽出の ARMATURE、CAMERA、LIGHT、OTHER は、MESH、EMPTY、ARMATURE と同じ
    親子関係の連結成分に含まれる場合だけ EMPTY で代替する。それ以外は生成しない。
    """
    validate_hierarchy(scene)
    by_id = {obj.object_id: obj for obj in scene.objects}
    children: dict[str, list[str]] = {obj.object_id: [] for obj in scene.objects}
    for obj in scene.objects:
        if obj.parent_id is not None:
            children[obj.parent_id].append(obj.object_id)

    def root_of(object_id: str) -> str:
        current = object_id
        while by_id[current].parent_id is not None:
            current = by_id[current].parent_id  # type: ignore[assignment]
        return current

    restorable = restorable_armature_ids(scene)

    def is_native(obj: ObjectData) -> bool:
        if obj.object_type in NATIVE_OBJECT_TYPES:
            return True
        return obj.object_type == "ARMATURE" and obj.data_id in restorable

    native_roots = {root_of(obj.object_id) for obj in scene.objects if is_native(obj)}

    def has_native_descendant(object_id: str) -> bool:
        stack = list(children[object_id])
        while stack:
            node = stack.pop()
            if is_native(by_id[node]):
                return True
            stack.extend(children[node])
        return False

    plans: dict[str, ObjectPlan] = {}
    for obj in scene.objects:
        kind = original_type_of(obj)
        if obj.object_type == "MESH":
            plans[obj.object_id] = ObjectPlan(obj.object_id, MESH, kind)
        elif obj.object_type == "EMPTY":
            plans[obj.object_id] = ObjectPlan(obj.object_id, EMPTY, kind)
        elif obj.object_type == "ARMATURE" and obj.data_id in restorable:
            plans[obj.object_id] = ObjectPlan(obj.object_id, ARMATURE, kind)
        elif root_of(obj.object_id) in native_roots:
            if has_native_descendant(obj.object_id):
                reason = (
                    f"{kind} は今回の復元対象外ですが、子孫の MESH / EMPTY の親子関係と"
                    "ワールド配置を維持するため EMPTY で代替します。"
                )
            else:
                reason = (
                    f"{kind} は今回の復元対象外ですが、同じ階層にある MESH / EMPTY との"
                    "親子関係を維持するため EMPTY で代替します。"
                )
            plans[obj.object_id] = ObjectPlan(obj.object_id, SUBSTITUTE, kind, reason)
        else:
            plans[obj.object_id] = ObjectPlan(
                obj.object_id,
                SKIPPED,
                kind,
                f"{kind} は今回の復元対象外で、親子関係の維持にも不要なため生成しません。",
            )
    return plans


def parent_type_recorded(obj: ObjectData) -> bool:
    """IR に親子関係の形式が記録されているかどうか。"""
    payload = obj.unsupported.get("parent_type") if isinstance(obj.unsupported, dict) else None
    return isinstance(payload, dict) and bool(payload.get("parent_type"))


def parent_type_info(obj: ObjectData) -> tuple[str, str]:
    """IR に記録された親子関係の形式とボーン名。記録がなければ OBJECT。"""
    payload = obj.unsupported.get("parent_type") if isinstance(obj.unsupported, dict) else None
    if not isinstance(payload, dict):
        return "OBJECT", ""
    parent_type = str(payload.get("parent_type") or "OBJECT")
    parent_bone = str(payload.get("parent_bone") or "")
    return parent_type, parent_bone


def bone_parent_target(scene: SceneData, obj: ObjectData) -> tuple[str, float] | None:
    """ボーン親子付けを復元できる場合、(parent_bone_id, head_tail_factor) を返す。

    bone_parent が無い旧 IR では、記録されたボーン名から同じアーマチュア内の
    bone_id を引く。
    """
    if obj.parent_id is None:
        return None
    reference = obj.bone_parent
    parent_type, parent_bone = parent_type_info(obj)
    if reference is not None:
        parent_type = reference.parent_type
        parent_bone = reference.parent_bone_name
    if parent_type not in BONE_PARENT_TYPES:
        return None
    parent = next((item for item in scene.objects if item.object_id == obj.parent_id), None)
    if parent is None or parent.object_type != "ARMATURE":
        return None
    armature = next((item for item in scene.armatures if item.armature_id == parent.data_id), None)
    if armature is None or armature.armature_id not in restorable_armature_ids(scene):
        return None
    bone_id = reference.parent_bone_id if reference is not None else None
    if bone_id is None:
        bone_id = next((bone.bone_id for bone in armature.bones if bone.name == parent_bone), None)
    if bone_id is None or not any(bone.bone_id == bone_id for bone in armature.bones):
        return None
    if reference is not None:
        factor = float(reference.head_tail_factor)
    else:
        factor = 0.0 if parent_type == "BONE_RELATIVE" else 1.0
    return bone_id, factor


HIERARCHY_RUNTIME = '''
def _set_parent(objects, diagnostics, *, child_id, parent_id):
    child = objects.get(child_id)
    parent = objects.get(parent_id)
    if child is None or parent is None:
        _diagnose(
            diagnostics,
            'WARNING',
            'PARENT_NOT_RESTORED',
            f"親子関係 {child_id} -> {parent_id} を復元できません。生成済みオブジェクトが見つかりません。",
            object_id=child_id,
            parent_id=parent_id,
        )
        return False
    # Blender は parent を代入すると matrix_parent_inverse を単位行列へ戻す。
    # そのため matrix_parent_inverse は restore_transforms で後から設定する。
    child.parent = parent
    child.parent_type = 'OBJECT'
    if child.parent is not parent:
        _diagnose(
            diagnostics,
            'WARNING',
            'PARENT_NOT_RESTORED',
            f"親子関係 {child_id} -> {parent_id} を復元できません。",
            object_id=child_id,
            parent_id=parent_id,
        )
        return False
    return True
'''


class HierarchyCodeGenerator:
    """SceneData から restore_hierarchy のコードを生成する。"""

    def generate(self, scene: SceneData, plans: dict[str, ObjectPlan] | None = None) -> str:
        plans = plans or plan_objects(scene)
        pad = INDENT
        lines = [
            "def restore_hierarchy(objects, diagnostics):",
            f'{pad}"""object_id を使って親子関係を復元する。Transform より先に呼ぶ。"""',
        ]
        count = 0
        for obj in scene.objects:
            if obj.parent_id is None:
                continue
            child_plan = plans[obj.object_id]
            parent_plan = plans[obj.parent_id]
            if not child_plan.generated:
                continue
            if not parent_plan.generated:
                message = (
                    f"オブジェクト {obj.name!r} の親 {obj.parent_id} は生成されていないため、"
                    "親子関係を復元できません。"
                )
                lines.extend(
                    [
                        f"{pad}_diagnose(",
                        f"{pad}{INDENT}diagnostics,",
                        f"{pad}{INDENT}'WARNING',",
                        f"{pad}{INDENT}'PARENT_NOT_RESTORED',",
                        f"{pad}{INDENT}{py_str(message)},",
                        f"{pad}{INDENT}object_id={py_str(obj.object_id)},",
                        f"{pad}{INDENT}parent_id={py_str(obj.parent_id)},",
                        f"{pad})",
                    ]
                )
                count += 1
                continue
            bone_target = bone_parent_target(scene, obj) if parent_plan.action == ARMATURE else None
            if bone_target is not None:
                bone_id, factor = bone_target
                lines.extend(
                    [
                        f"{pad}# {comment_token(obj.object_id)} -> {comment_token(obj.parent_id)} / {comment_token(bone_id)}",
                        f"{pad}_set_bone_parent(",
                        f"{pad}{INDENT}objects,",
                        f"{pad}{INDENT}diagnostics,",
                        f"{pad}{INDENT}child_id={py_str(obj.object_id)},",
                        f"{pad}{INDENT}parent_id={py_str(obj.parent_id)},",
                        f"{pad}{INDENT}bone_id={py_str(bone_id)},",
                        f"{pad}{INDENT}head_tail_factor={py_float(factor)},",
                        f"{pad})",
                    ]
                )
                count += 1
                continue
            lines.extend(
                [
                    f"{pad}# {comment_token(obj.object_id)} -> {comment_token(obj.parent_id)}",
                    f"{pad}_set_parent(",
                    f"{pad}{INDENT}objects,",
                    f"{pad}{INDENT}diagnostics,",
                    f"{pad}{INDENT}child_id={py_str(obj.object_id)},",
                    f"{pad}{INDENT}parent_id={py_str(obj.parent_id)},",
                    f"{pad})",
                ]
            )
            count += 1
        if count == 0:
            lines.append(f"{pad}return None")
        return "\n".join(lines) + "\n"


def generate_hierarchy_code(scene: SceneData) -> str:
    """互換用の関数形式。"""
    return HierarchyCodeGenerator().generate(scene)
