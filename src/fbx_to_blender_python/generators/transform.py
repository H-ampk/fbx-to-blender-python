"""Transform の復元コード生成。bpy には依存しない。

再構築の基準は location / rotation_mode に対応する回転 / scale と
matrix_parent_inverse。matrix_local と matrix_world は検証にだけ使う。
"""

from __future__ import annotations

from collections.abc import Sequence

from fbx_to_blender_python.generators.helpers import (
    INDENT,
    GenerationError,
    comment_token,
    py_float,
    py_str,
    tuple_literal,
)
from fbx_to_blender_python.generators.hierarchy import (
    SUBSTITUTE,
    SUPPORTED_PARENT_TYPES,
    ObjectPlan,
    parent_type_info,
    plan_objects,
)
from fbx_to_blender_python.schema import ObjectData, SceneData

EULER_MODES = ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX")
SUPPORTED_ROTATION_MODES = EULER_MODES + ("QUATERNION", "AXIS_ANGLE")
TRANSFORM_TOLERANCE = 1e-4


def vector_literal(values: Sequence[object], size: int, *, label: str) -> str:
    items = list(values)
    if len(items) != size:
        raise GenerationError(
            f"{label} は {size} 要素である必要があります: {len(items)}",
            code="INVALID_TRANSFORM",
        )
    return tuple_literal(py_float(item) for item in items)


def matrix_literal(matrix: Sequence[Sequence[object]], *, label: str, level: int) -> str:
    """行優先の 4x4 行列リテラル。mathutils.Matrix は行の並びとして解釈する。"""
    rows = [list(row) for row in matrix]
    if len(rows) != 4 or any(len(row) != 4 for row in rows):
        raise GenerationError(f"{label} は 4x4 行列である必要があります。", code="INVALID_TRANSFORM")
    pad = INDENT * level
    inner = INDENT * (level + 1)
    body = "\n".join(f"{inner}{vector_literal(row, 4, label=label)}," for row in rows)
    return "(\n" + body + f"\n{pad})"


def _payload(obj: ObjectData, key: str) -> dict:
    unsupported = obj.unsupported if isinstance(obj.unsupported, dict) else {}
    payload = unsupported.get(key)
    return payload if isinstance(payload, dict) else {}


def _present(obj: ObjectData, key: str) -> bool:
    unsupported = obj.unsupported if isinstance(obj.unsupported, dict) else {}
    payload = unsupported.get(key)
    if isinstance(payload, dict):
        return bool(payload.get("present"))
    return bool(payload)


def transform_causes(obj: ObjectData, plans: dict[str, ObjectPlan]) -> list[str]:
    """行列の差異を説明しうる、IR から分かる要因。"""
    causes: list[str] = []
    if obj.transform.rotation_mode not in SUPPORTED_ROTATION_MODES:
        causes.append(f"未対応の回転モード {obj.transform.rotation_mode}")
    if obj.parent_id is not None:
        parent_type, parent_bone = parent_type_info(obj)
        parent_plan_for_bone = plans.get(obj.parent_id)
        bone_parent_restored = (
            parent_type in {"BONE", "BONE_RELATIVE"}
            and parent_plan_for_bone is not None
            and parent_plan_for_bone.action == "ARMATURE"
        )
        if parent_type not in SUPPORTED_PARENT_TYPES and not bone_parent_restored:
            detail = f" {parent_bone}" if parent_bone else ""
            causes.append(f"未対応の親子関係形式 {parent_type}{detail}")
        parent_plan = plans.get(obj.parent_id)
        if parent_plan is not None and parent_plan.action == SUBSTITUTE:
            causes.append(f"親オブジェクトを EMPTY で代替 ({parent_plan.original_type})")
        elif parent_plan is not None and not parent_plan.generated:
            causes.append("親オブジェクトが未生成")
    if _present(obj, "delta_transform"):
        causes.append("delta_location / delta_rotation / delta_scale は未復元")
    if _present(obj, "constraints"):
        causes.append("コンストレイントは未復元")
    if _present(obj, "drivers"):
        causes.append("ドライバは未復元")
    if _present(obj, "animation"):
        causes.append("アニメーションは未復元")
    if _payload(obj, "parent_type") == {} and obj.parent_id is not None and obj.bone_parent is None:
        causes.append("親子関係の形式が IR に記録されていない")
    return causes


TRANSFORM_RUNTIME = '''
_TRANSFORM_TOLERANCE = 1e-4
_EULER_MODES = ('XYZ', 'XZY', 'YXZ', 'YZX', 'ZXY', 'ZYX')


def _restore_transform(
    objects,
    diagnostics,
    *,
    object_id,
    location,
    rotation_mode,
    rotation_euler,
    rotation_quaternion,
    rotation_axis_angle,
    scale,
    matrix_parent_inverse,
):
    obj = objects.get(object_id)
    if obj is None:
        _diagnose(
            diagnostics,
            'WARNING',
            'TRANSFORM_NOT_RESTORED',
            f"オブジェクト {object_id} が見つからないため Transform を復元できません。",
            object_id=object_id,
        )
        return False
    # 親子関係を設定した後に matrix_parent_inverse を設定する。
    # IR の行列は行優先で、mathutils.Matrix も行の並びとして受け取る。
    obj.matrix_parent_inverse = Matrix(matrix_parent_inverse)
    obj.location = location
    # 回転モードを先に設定する。モード変更時に Blender が回転値を変換するため、
    # 有効な回転値はモード設定後に代入する。
    obj.rotation_mode = rotation_mode
    if rotation_mode in _EULER_MODES:
        obj.rotation_quaternion = rotation_quaternion
        obj.rotation_axis_angle = rotation_axis_angle
        obj.rotation_euler = rotation_euler
    elif rotation_mode == 'QUATERNION':
        obj.rotation_euler = rotation_euler
        obj.rotation_axis_angle = rotation_axis_angle
        obj.rotation_quaternion = rotation_quaternion
    elif rotation_mode == 'AXIS_ANGLE':
        obj.rotation_euler = rotation_euler
        obj.rotation_quaternion = rotation_quaternion
        obj.rotation_axis_angle = rotation_axis_angle
    else:
        _diagnose(
            diagnostics,
            'WARNING',
            'TRANSFORM_NOT_RESTORED',
            f"回転モード {rotation_mode} は未対応のため、回転を復元していません。",
            object_id=object_id,
            rotation_mode=rotation_mode,
        )
    obj.scale = scale
    return True


def _matrix_error(actual, expected):
    error = 0.0
    for row in range(4):
        for col in range(4):
            error = max(error, abs(float(actual[row][col]) - float(expected[row][col])))
    return error


def _verify_transform(
    objects,
    diagnostics,
    *,
    object_id,
    matrix_local,
    matrix_world,
    matrix_parent_inverse,
    causes,
):
    obj = objects.get(object_id)
    if obj is None:
        return 0.0
    local_error = _matrix_error(obj.matrix_local, matrix_local)
    world_error = _matrix_error(obj.matrix_world, matrix_world)
    # 親がないオブジェクトでは matrix_parent_inverse が matrix_local / matrix_world に
    # 影響しないため、単独でも比較する。
    inverse_error = _matrix_error(obj.matrix_parent_inverse, matrix_parent_inverse)
    error = max(local_error, world_error, inverse_error)
    if error <= _TRANSFORM_TOLERANCE:
        return error
    reasons = list(causes)
    ancestor = obj.parent
    while ancestor is not None:
        ancestor_id = ancestor.get('fbx_to_blender_object_id')
        if ancestor_id in _MISMATCHED_TRANSFORMS:
            reasons.append(f"祖先 {ancestor_id} の行列にも差異がある")
            break
        ancestor = ancestor.parent
    if not reasons:
        reasons.append(
            "IR の matrix_local / matrix_world が TRS と matrix_parent_inverse から"
            "求まる値と一致しない。未記録の影響（コンストレイント、ドライバ、"
            "特殊な親子関係など）の可能性がある"
        )
    _MISMATCHED_TRANSFORMS.add(object_id)
    _diagnose(
        diagnostics,
        'WARNING',
        'TRANSFORM_MATRIX_MISMATCH',
        f"オブジェクト {object_id} の再構築後の行列が IR の行列と許容誤差を超えて異なります。"
        f"原因候補: {'; '.join(reasons)}",
        object_id=object_id,
        matrix_local_error=local_error,
        matrix_world_error=world_error,
        matrix_parent_inverse_error=inverse_error,
        tolerance=_TRANSFORM_TOLERANCE,
        causes=reasons,
    )
    return error
'''


class TransformCodeGenerator:
    """SceneData から restore_transforms と verify_transforms のコードを生成する。"""

    def generate(self, scene: SceneData, plans: dict[str, ObjectPlan] | None = None) -> str:
        plans = plans or plan_objects(scene)
        pad = INDENT
        arg = INDENT * 2
        lines = [
            "def restore_transforms(objects, diagnostics):",
            f'{pad}"""matrix_parent_inverse とローカル Transform を復元する。頂点座標は変更しない。"""',
        ]
        count = 0
        for obj in scene.objects:
            if not plans[obj.object_id].generated:
                continue
            transform = obj.transform
            mode = transform.rotation_mode
            if mode not in SUPPORTED_ROTATION_MODES:
                message = (
                    f"オブジェクト {obj.name!r} の回転モード {mode!r} は未対応です。"
                    "位置、スケール、matrix_parent_inverse だけを復元します。"
                )
                lines.extend(
                    [
                        f"{pad}_diagnose(",
                        f"{arg}diagnostics,",
                        f"{arg}'WARNING',",
                        f"{arg}'TRANSFORM_NOT_RESTORED',",
                        f"{arg}{py_str(message)},",
                        f"{arg}object_id={py_str(obj.object_id)},",
                        f"{pad})",
                    ]
                )
                mode = "XYZ"
            label = f"オブジェクト {obj.object_id}"
            lines.extend(
                [
                    f"{pad}# transform: {comment_token(obj.object_id)}",
                    f"{pad}_restore_transform(",
                    f"{arg}objects,",
                    f"{arg}diagnostics,",
                    f"{arg}object_id={py_str(obj.object_id)},",
                    f"{arg}location={vector_literal(transform.location, 3, label=label + ' location')},",
                    f"{arg}rotation_mode={py_str(mode)},",
                    f"{arg}rotation_euler={vector_literal(transform.rotation_euler, 3, label=label + ' rotation_euler')},",
                    f"{arg}rotation_quaternion={vector_literal(transform.rotation_quaternion, 4, label=label + ' rotation_quaternion')},",
                    f"{arg}rotation_axis_angle={vector_literal(transform.rotation_axis_angle, 4, label=label + ' rotation_axis_angle')},",
                    f"{arg}scale={vector_literal(transform.scale, 3, label=label + ' scale')},",
                    f"{arg}matrix_parent_inverse={matrix_literal(transform.matrix_parent_inverse, label=label + ' matrix_parent_inverse', level=2)},",
                    f"{pad})",
                ]
            )
            count += 1
        if count == 0:
            lines.append(f"{pad}return None")
        return "\n".join(lines) + "\n"

    def generate_verification(self, scene: SceneData, plans: dict[str, ObjectPlan] | None = None) -> str:
        plans = plans or plan_objects(scene)
        pad = INDENT
        arg = INDENT * 2
        lines = [
            "_MISMATCHED_TRANSFORMS = set()",
            "",
            "",
            "def verify_transforms(objects, diagnostics):",
            f'{pad}"""再構築後の行列を IR の行列と比較する。行列は上書きしない。"""',
            f"{pad}_MISMATCHED_TRANSFORMS.clear()",
            f"{pad}max_error = 0.0",
        ]
        by_id = {obj.object_id: obj for obj in scene.objects}
        # 祖先から検証し、祖先の差異を子孫の原因候補として使えるようにする。
        for obj in _ancestors_first(scene, by_id):
            if not plans[obj.object_id].generated:
                continue
            transform = obj.transform
            label = f"オブジェクト {obj.object_id}"
            causes = transform_causes(obj, plans)
            causes_literal = "[" + ", ".join(py_str(cause) for cause in causes) + "]"
            lines.extend(
                [
                    f"{pad}max_error = max(max_error, _verify_transform(",
                    f"{arg}objects,",
                    f"{arg}diagnostics,",
                    f"{arg}object_id={py_str(obj.object_id)},",
                    f"{arg}matrix_local={matrix_literal(transform.matrix_local, label=label + ' matrix_local', level=2)},",
                    f"{arg}matrix_world={matrix_literal(transform.matrix_world, label=label + ' matrix_world', level=2)},",
                    f"{arg}matrix_parent_inverse={matrix_literal(transform.matrix_parent_inverse, label=label + ' matrix_parent_inverse', level=2)},",
                    f"{arg}causes={causes_literal},",
                    f"{pad}))",
                ]
            )
        lines.extend(
            [
                f"{pad}if _MISMATCHED_TRANSFORMS and not any(",
                f"{arg}item.get('code') == 'PARTIAL_SCENE_RECONSTRUCTION' for item in diagnostics",
                f"{pad}):",
                f"{pad}{INDENT}_diagnose(",
                f"{arg}{INDENT}diagnostics,",
                f"{arg}{INDENT}'WARNING',",
                f"{arg}{INDENT}'PARTIAL_SCENE_RECONSTRUCTION',",
                f"{arg}{INDENT}'Transform の復元誤差が許容範囲を超えたため、この結果は完全なシーン再現ではありません。',",
                f"{pad}{INDENT})",
                f"{pad}return max_error",
            ]
        )
        return "\n".join(lines) + "\n"


def _ancestors_first(scene: SceneData, by_id: dict[str, ObjectData]) -> list[ObjectData]:
    depth: dict[str, int] = {}

    def depth_of(object_id: str) -> int:
        chain: list[str] = []
        current: str | None = object_id
        while current is not None and current not in depth:
            chain.append(current)
            current = by_id[current].parent_id
        base = depth[current] + 1 if current is not None else 0
        for offset, node in enumerate(reversed(chain)):
            depth[node] = base + offset
        return depth[object_id]

    indexed = list(enumerate(scene.objects))
    indexed.sort(key=lambda item: (depth_of(item[1].object_id), item[0]))
    return [obj for _, obj in indexed]


def generate_transform_code(scene: SceneData) -> str:
    """互換用の関数形式。"""
    return TransformCodeGenerator().generate(scene)
