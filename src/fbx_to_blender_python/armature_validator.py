"""アーマチュア IR の検証。IR は変更しない。"""

from __future__ import annotations

import math
from typing import Any

from fbx_to_blender_python.schema import (
    ARMATURE_DISPLAY_TYPES,
    ARMATURE_POSE_POSITIONS,
    BONE_DISPLAY_TYPES,
    BONE_INHERIT_SCALE_MODES,
    BONE_PARENT_TYPES,
    IDENTITY_MATRIX_4X4,
    ArmatureData,
    BoneData,
    SceneData,
)

# Blender は約 2e-6 未満のボーンを Edit Mode 終了時に延長する。
BLENDER_MIN_BONE_LENGTH = 2.0e-6
# これ以下はゼロ長として不正扱いする。
ZERO_BONE_LENGTH = 1.0e-9
_MATRIX_TOLERANCE = 1.0e-3
ROTATION_MODES = ("QUATERNION", "XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX", "AXIS_ANGLE")


def armature_restorable(armature: ArmatureData) -> bool:
    """ボーン詳細を復元できるアーマチュアか。旧 IR の未抽出スタブは対象外。"""
    if armature.extracted is True:
        return True
    if armature.extracted is False:
        return False
    payload = armature.unsupported.get("bones") if isinstance(armature.unsupported, dict) else None
    if isinstance(payload, dict) and payload.get("status") == "NOT_EXTRACTED":
        return False
    return bool(armature.bones)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _vector_ok(value: object, size: int) -> bool:
    if not isinstance(value, (tuple, list)) or len(value) != size:
        return False
    return True


def _finite_values(values: Any) -> bool:
    return all(_is_number(item) and math.isfinite(float(item)) for item in values)


def _matrix_shape_ok(matrix: object) -> bool:
    return (
        isinstance(matrix, (tuple, list))
        and len(matrix) == 4
        and all(isinstance(row, (tuple, list)) and len(row) == 4 for row in matrix)
    )


def _matrix_finite(matrix: Any) -> bool:
    return all(_finite_values(row) for row in matrix)


def _is_identity(matrix: Any, tolerance: float = 1e-9) -> bool:
    return all(
        abs(float(matrix[r][c]) - IDENTITY_MATRIX_4X4[r][c]) <= tolerance
        for r in range(4)
        for c in range(4)
    )


def bone_length(bone: BoneData) -> float:
    return math.dist(tuple(float(v) for v in bone.head), tuple(float(v) for v in bone.tail))


def rest_matrix_matches(bone: BoneData, tolerance: float = _MATRIX_TOLERANCE) -> bool:
    """matrix_local が head / tail と整合するレスト行列かどうか。"""
    matrix = bone.matrix_local
    if not _matrix_shape_ok(matrix) or not _matrix_finite(matrix):
        return False
    head = [float(v) for v in bone.head]
    tail = [float(v) for v in bone.tail]
    scale = max(1.0, max(abs(v) for v in head + tail))
    if any(abs(float(matrix[r][3]) - head[r]) > tolerance * scale for r in range(3)):
        return False
    direction = [tail[i] - head[i] for i in range(3)]
    length = math.sqrt(sum(v * v for v in direction))
    if length <= ZERO_BONE_LENGTH:
        return False
    axis = [v / length for v in direction]
    y_axis = [float(matrix[r][1]) for r in range(3)]
    return all(abs(axis[i] - y_axis[i]) <= tolerance for i in range(3))


def _rigid_matrix_problem(matrix: Any) -> str | None:
    if any(abs(float(matrix[3][c]) - (1.0 if c == 3 else 0.0)) > _MATRIX_TOLERANCE for c in range(4)):
        return "最終行が (0, 0, 0, 1) ではありません"
    columns = [[float(matrix[r][c]) for r in range(3)] for c in range(3)]
    for c in range(3):
        norm = math.sqrt(sum(v * v for v in columns[c]))
        if abs(norm - 1.0) > _MATRIX_TOLERANCE:
            return "回転部分が正規直交ではありません"
    for a in range(3):
        for b in range(a + 1, 3):
            dot = sum(columns[a][i] * columns[b][i] for i in range(3))
            if abs(dot) > _MATRIX_TOLERANCE:
                return "回転部分が正規直交ではありません"
    x, y, z = columns
    det = (
        x[0] * (y[1] * z[2] - y[2] * z[1])
        - x[1] * (y[0] * z[2] - y[2] * z[0])
        + x[2] * (y[0] * z[1] - y[1] * z[0])
    )
    if det < 0.0:
        return "回転部分の行列式が負です"
    return None


def _check_custom_properties(result: Any, props: Any, *, label: str, **context: object) -> None:
    if not isinstance(props, dict):
        result.add("ERROR", "INVALID_CUSTOM_PROPERTY", f"{label} のカスタムプロパティが辞書ではありません。", **context)
        return

    def ok(value: Any, depth: int) -> bool:
        if depth > 16:
            return False
        if value is None or isinstance(value, (bool, str)):
            return True
        if isinstance(value, int):
            return True
        if isinstance(value, float):
            return math.isfinite(value)
        if isinstance(value, (list, tuple)):
            return all(ok(item, depth + 1) for item in value)
        if isinstance(value, dict):
            return all(isinstance(key, str) and ok(item, depth + 1) for key, item in value.items())
        return False

    for key, value in props.items():
        if not isinstance(key, str) or not ok(value, 0):
            result.add(
                "ERROR",
                "INVALID_CUSTOM_PROPERTY",
                f"{label} のカスタムプロパティ {key!r} は安全に復元できない値です。",
                **context,
            )


def _validate_bone(result: Any, armature: ArmatureData, bone: BoneData) -> None:
    context = {"armature_id": armature.armature_id, "bone_id": bone.bone_id}
    label = f"ボーン {bone.name}"
    geometry_ok = True
    for field_name in ("head", "tail"):
        value = getattr(bone, field_name)
        if not _vector_ok(value, 3):
            geometry_ok = False
            result.add(
                "ERROR",
                "INVALID_BONE_VECTOR",
                f"{label} の {field_name} は 3 要素である必要があります。",
                field=field_name,
                **context,
            )
        elif not _finite_values(value):
            geometry_ok = False
            result.add(
                "ERROR",
                "NON_FINITE_BONE",
                f"{label} の {field_name} に非有限値があります。",
                field=field_name,
                **context,
            )
    scalars = {
        "roll": bone.roll,
        "length": bone.length,
        "head_radius": bone.head_radius,
        "tail_radius": bone.tail_radius,
        "envelope_distance": bone.envelope_distance,
        "envelope_weight": bone.envelope_weight,
    }
    for field_name, value in scalars.items():
        if value is None:
            continue
        if not _is_number(value) or not math.isfinite(float(value)):
            result.add(
                "ERROR",
                "NON_FINITE_BONE",
                f"{label} の {field_name} が有限の数値ではありません。",
                field=field_name,
                **context,
            )
    for field_name in ("head_radius", "tail_radius", "envelope_distance", "envelope_weight"):
        value = getattr(bone, field_name)
        if _is_number(value) and math.isfinite(float(value)) and float(value) < 0.0:
            result.add(
                "ERROR",
                "INVALID_BONE_ENVELOPE",
                f"{label} の {field_name} が負です。",
                field=field_name,
                **context,
            )
    if bone.inherit_scale is not None and bone.inherit_scale not in BONE_INHERIT_SCALE_MODES:
        result.add(
            "ERROR",
            "INVALID_BONE_INHERIT_SCALE",
            f"{label} の inherit_scale {bone.inherit_scale!r} は不正です。",
            **context,
        )
    settings = bone.settings if isinstance(bone.settings, dict) else {}
    display = settings.get("display_type")
    if display is not None and display not in BONE_DISPLAY_TYPES:
        result.add(
            "WARNING",
            "INVALID_BONE_DISPLAY_TYPE",
            f"{label} の表示形式 {display!r} は未対応です。",
            **context,
        )
    if bone.use_connect and bone.parent_id is None:
        result.add(
            "WARNING",
            "BONE_CONNECT_WITHOUT_PARENT",
            f"{label} は親がないため use_connect を復元できません。",
            **context,
        )

    if geometry_ok:
        length = bone_length(bone)
        if length <= ZERO_BONE_LENGTH:
            result.add(
                "ERROR",
                "ZERO_LENGTH_BONE",
                f"{label} の Head と Tail が一致しています。",
                length=length,
                **context,
            )
        elif length < BLENDER_MIN_BONE_LENGTH:
            result.add(
                "WARNING",
                "BONE_TOO_SHORT",
                f"{label} は非常に短く、Blender が最小長まで延長する可能性があります。",
                length=length,
                **context,
            )
        if _is_number(bone.length) and math.isfinite(float(bone.length)):
            if abs(float(bone.length) - length) > max(1e-4, 1e-3 * length):
                result.add(
                    "WARNING",
                    "BONE_LENGTH_MISMATCH",
                    f"{label} の length が Head と Tail の距離と一致しません。",
                    length=float(bone.length),
                    computed=length,
                    **context,
                )

    matrix = bone.matrix_local
    if not _matrix_shape_ok(matrix):
        result.add("ERROR", "INVALID_BONE_MATRIX", f"{label} の matrix_local は 4x4 行列である必要があります。", **context)
    elif not _matrix_finite(matrix):
        result.add("ERROR", "NON_FINITE_BONE", f"{label} の matrix_local に非有限値があります。", field="matrix_local", **context)
    else:
        problem = _rigid_matrix_problem(matrix)
        if problem is not None:
            result.add("ERROR", "INVALID_BONE_MATRIX", f"{label} の matrix_local が不正です: {problem}。", **context)
        elif geometry_ok and bone_length(bone) > ZERO_BONE_LENGTH and not rest_matrix_matches(bone):
            if _is_identity(matrix):
                result.add(
                    "WARNING",
                    "BONE_MATRIX_UNRECORDED",
                    f"{label} の matrix_local は単位行列で Head / Tail と一致しないため、roll から復元します。",
                    **context,
                )
            else:
                result.add(
                    "ERROR",
                    "INVALID_BONE_MATRIX",
                    f"{label} の matrix_local が Head / Tail と一致しません。",
                    **context,
                )
    _check_custom_properties(result, bone.custom_properties, label=label, **context)


def _validate_collections(result: Any, armature: ArmatureData, bone_ids: set[str], seen_ids: set[str]) -> None:
    collections = armature.collections or []
    by_id = {}
    for item in collections:
        if item.collection_id in seen_ids:
            result.add(
                "ERROR",
                "DUPLICATE_ID",
                f"ボーンコレクション識別子が重複しています: {item.collection_id}",
                armature_id=armature.armature_id,
                collection_id=item.collection_id,
            )
        seen_ids.add(item.collection_id)
        by_id[item.collection_id] = item
    names: set[str] = set()
    for item in collections:
        context = {"armature_id": armature.armature_id, "collection_id": item.collection_id}
        if item.name in names:
            result.add(
                "ERROR",
                "DUPLICATE_BONE_COLLECTION_NAME",
                f"ボーンコレクション名 {item.name} が重複しています。",
                **context,
            )
        names.add(item.name)
        if item.parent_id is not None and item.parent_id not in by_id:
            result.add(
                "ERROR",
                "INVALID_BONE_COLLECTION_REFERENCE",
                f"ボーンコレクション {item.name} が存在しない親 {item.parent_id} を参照しています。",
                **context,
            )
        members: set[str] = set()
        for bone_id in item.bone_ids:
            if bone_id not in bone_ids:
                result.add(
                    "ERROR",
                    "INVALID_BONE_COLLECTION_REFERENCE",
                    f"ボーンコレクション {item.name} が存在しないボーン {bone_id} を参照しています。",
                    bone_id=bone_id,
                    **context,
                )
            elif bone_id in members:
                result.add(
                    "WARNING",
                    "DUPLICATE_BONE_COLLECTION_MEMBER",
                    f"ボーンコレクション {item.name} にボーン {bone_id} が重複しています。",
                    bone_id=bone_id,
                    **context,
                )
            members.add(bone_id)
    state: dict[str, int] = {}
    for item in collections:
        if state.get(item.collection_id) == 2:
            continue
        path: list[str] = []
        current: str | None = item.collection_id
        while current is not None and current in by_id:
            if state.get(current) == 2:
                break
            if state.get(current) == 1:
                cycle = path[path.index(current):] + [current]
                result.add(
                    "ERROR",
                    "BONE_COLLECTION_CYCLE",
                    f"ボーンコレクションの階層が循環しています: {' -> '.join(cycle)}",
                    armature_id=armature.armature_id,
                )
                break
            state[current] = 1
            path.append(current)
            current = by_id[current].parent_id
        for node in path:
            state[node] = 2
    if armature.active_collection_id is not None and armature.active_collection_id not in by_id:
        result.add(
            "ERROR",
            "INVALID_BONE_COLLECTION_REFERENCE",
            f"アーマチュア {armature.name} のアクティブなボーンコレクション {armature.active_collection_id} が存在しません。",
            armature_id=armature.armature_id,
        )


def _validate_pose_bones(result: Any, obj: Any, armature: ArmatureData) -> None:
    bone_ids = {bone.bone_id for bone in armature.bones}
    seen: set[str] = set()
    for pose in obj.pose_bones or []:
        context = {"object_id": obj.object_id, "bone_id": pose.bone_id}
        if pose.bone_id not in bone_ids:
            result.add(
                "ERROR",
                "MISSING_POSE_BONE",
                f"オブジェクト {obj.name} の Pose Bone が存在しないボーン {pose.bone_id} を参照しています。",
                **context,
            )
        if pose.bone_id in seen:
            result.add(
                "ERROR",
                "DUPLICATE_POSE_BONE",
                f"オブジェクト {obj.name} の Pose Bone {pose.bone_id} が重複しています。",
                **context,
            )
        seen.add(pose.bone_id)
        if pose.rotation_mode not in ROTATION_MODES:
            result.add(
                "WARNING",
                "INVALID_POSE_ROTATION_MODE",
                f"Pose Bone {pose.bone_id} の回転モード {pose.rotation_mode!r} は未対応です。",
                **context,
            )
        vectors = (
            ("location", pose.location, 3),
            ("rotation_euler", pose.rotation_euler, 3),
            ("rotation_quaternion", pose.rotation_quaternion, 4),
            ("rotation_axis_angle", pose.rotation_axis_angle, 4),
            ("scale", pose.scale, 3),
        )
        for name, value, size in vectors:
            if not _vector_ok(value, size) or not _finite_values(value):
                result.add(
                    "ERROR",
                    "INVALID_POSE_BONE",
                    f"Pose Bone {pose.bone_id} の {name} が不正です。",
                    field=name,
                    **context,
                )
        for name in ("matrix_basis", "matrix"):
            matrix = getattr(pose, name)
            if not _matrix_shape_ok(matrix) or not _matrix_finite(matrix):
                result.add(
                    "ERROR",
                    "INVALID_POSE_BONE",
                    f"Pose Bone {pose.bone_id} の {name} が不正です。",
                    field=name,
                    **context,
                )
        _check_custom_properties(result, pose.custom_properties, label=f"Pose Bone {pose.bone_id}", **context)


def validate_armatures(result: Any, scene: SceneData) -> None:
    """アーマチュア、ボーン、コレクション、Modifier、ボーン親子付けを検証する。"""
    armatures_by_id = {armature.armature_id: armature for armature in scene.armatures}
    objects_by_id = {obj.object_id: obj for obj in scene.objects}
    bone_owner: dict[str, str] = {}
    for armature in scene.armatures:
        for bone in armature.bones:
            bone_owner.setdefault(bone.bone_id, armature.armature_id)

    collection_ids: set[str] = set()
    for armature in scene.armatures:
        bone_ids = {bone.bone_id for bone in armature.bones}
        names: set[str] = set()
        for bone in armature.bones:
            if bone.name in names:
                result.add(
                    "ERROR",
                    "DUPLICATE_BONE_NAME",
                    f"アーマチュア {armature.name} のボーン名 {bone.name} が重複しています。",
                    armature_id=armature.armature_id,
                    bone_id=bone.bone_id,
                )
            names.add(bone.name)
            if bone.parent_id is not None and bone.parent_id not in bone_ids:
                owner = bone_owner.get(bone.parent_id)
                if owner is not None and owner != armature.armature_id:
                    result.add(
                        "ERROR",
                        "CROSS_ARMATURE_BONE_REFERENCE",
                        f"ボーン {bone.name} が別アーマチュア {owner} のボーン {bone.parent_id} を親にしています。",
                        armature_id=armature.armature_id,
                        bone_id=bone.bone_id,
                        parent_id=bone.parent_id,
                    )
            _validate_bone(result, armature, bone)
        if armature.display_type is not None and armature.display_type not in ARMATURE_DISPLAY_TYPES:
            result.add(
                "WARNING",
                "INVALID_ARMATURE_DISPLAY_TYPE",
                f"アーマチュア {armature.name} の表示形式 {armature.display_type!r} は未対応です。",
                armature_id=armature.armature_id,
            )
        if armature.pose_position is not None and armature.pose_position not in ARMATURE_POSE_POSITIONS:
            result.add(
                "ERROR",
                "INVALID_ARMATURE_POSE_POSITION",
                f"アーマチュア {armature.name} の pose_position {armature.pose_position!r} は不正です。",
                armature_id=armature.armature_id,
            )
        for object_id in armature.object_ids:
            obj = objects_by_id.get(object_id)
            if obj is None or obj.object_type != "ARMATURE" or obj.data_id != armature.armature_id:
                result.add(
                    "ERROR",
                    "INVALID_ARMATURE_OBJECT_REFERENCE",
                    f"アーマチュア {armature.name} の object_ids に不正な参照 {object_id} があります。",
                    armature_id=armature.armature_id,
                    object_id=object_id,
                )
        _validate_collections(result, armature, bone_ids, collection_ids)
        _check_custom_properties(
            result,
            armature.custom_properties,
            label=f"アーマチュア {armature.name}",
            armature_id=armature.armature_id,
        )

    for obj in scene.objects:
        if obj.object_type == "ARMATURE" and obj.data_id in armatures_by_id:
            _validate_pose_bones(result, obj, armatures_by_id[obj.data_id])
        elif obj.pose_bones:
            result.add(
                "ERROR",
                "MISSING_POSE_BONE",
                f"アーマチュアではないオブジェクト {obj.name} に Pose Bone があります。",
                object_id=obj.object_id,
            )

        for modifier in obj.modifiers:
            detail = modifier.armature
            if detail is None:
                continue
            context = {"object_id": obj.object_id, "modifier_name": modifier.name}
            if modifier.modifier_type != "ARMATURE":
                result.add(
                    "ERROR",
                    "INVALID_ARMATURE_MODIFIER",
                    f"モディファイア {modifier.name} は ARMATURE ではありません。",
                    **context,
                )
            if detail.index < 0:
                result.add("ERROR", "INVALID_ARMATURE_MODIFIER", f"モディファイア {modifier.name} の順序が不正です。", **context)
            target = None
            if detail.armature_object_id is not None:
                target = objects_by_id.get(detail.armature_object_id)
                if target is None or target.object_type != "ARMATURE":
                    result.add(
                        "ERROR",
                        "MISSING_MODIFIER_ARMATURE",
                        f"モディファイア {modifier.name} が存在しないアーマチュアオブジェクト {detail.armature_object_id} を参照しています。",
                        **context,
                    )
            if detail.armature_id is not None:
                if detail.armature_id not in armatures_by_id:
                    result.add(
                        "ERROR",
                        "MISSING_MODIFIER_ARMATURE",
                        f"モディファイア {modifier.name} が存在しないアーマチュア {detail.armature_id} を参照しています。",
                        **context,
                    )
                elif target is not None and target.data_id != detail.armature_id:
                    result.add(
                        "ERROR",
                        "INVALID_ARMATURE_MODIFIER",
                        f"モディファイア {modifier.name} のアーマチュアオブジェクトとデータブロックが一致しません。",
                        **context,
                    )

        reference = obj.bone_parent
        if reference is not None:
            context = {"object_id": obj.object_id, "parent_object_id": reference.parent_object_id}
            parent = objects_by_id.get(reference.parent_object_id)
            if reference.parent_type not in BONE_PARENT_TYPES:
                result.add(
                    "ERROR",
                    "INVALID_BONE_PARENT",
                    f"オブジェクト {obj.name} のボーン親子付け形式 {reference.parent_type!r} は不正です。",
                    **context,
                )
            if obj.parent_id != reference.parent_object_id:
                result.add(
                    "ERROR",
                    "INVALID_BONE_PARENT",
                    f"オブジェクト {obj.name} の bone_parent が parent_id と一致しません。",
                    **context,
                )
            if not _is_number(reference.head_tail_factor) or not math.isfinite(float(reference.head_tail_factor)):
                result.add(
                    "ERROR",
                    "INVALID_BONE_PARENT",
                    f"オブジェクト {obj.name} の head_tail_factor が不正です。",
                    **context,
                )
            if parent is None or parent.object_type != "ARMATURE" or parent.data_id not in armatures_by_id:
                result.add(
                    "ERROR",
                    "MISSING_BONE_PARENT",
                    f"オブジェクト {obj.name} のボーン親子付け先アーマチュア {reference.parent_object_id} が存在しません。",
                    **context,
                )
            else:
                armature = armatures_by_id[parent.data_id]
                bone_ids = {bone.bone_id for bone in armature.bones}
                if reference.parent_bone_id is not None:
                    if reference.parent_bone_id not in bone_ids:
                        owner = bone_owner.get(reference.parent_bone_id)
                        code = "CROSS_ARMATURE_BONE_REFERENCE" if owner is not None else "MISSING_BONE_PARENT"
                        result.add(
                            "ERROR",
                            code,
                            f"オブジェクト {obj.name} の親ボーン {reference.parent_bone_id} はアーマチュア {armature.name} に存在しません。",
                            parent_bone_id=reference.parent_bone_id,
                            **context,
                        )
                elif armature_restorable(armature):
                    names = {bone.name for bone in armature.bones}
                    if reference.parent_bone_name not in names:
                        result.add(
                            "ERROR",
                            "MISSING_BONE_PARENT",
                            f"オブジェクト {obj.name} の親ボーン {reference.parent_bone_name!r} はアーマチュア {armature.name} に存在しません。",
                            **context,
                        )

        for skin in obj.skinning_references or []:
            context = {"object_id": obj.object_id}
            if skin.armature_object_id is not None:
                target = objects_by_id.get(skin.armature_object_id)
                if target is None or target.object_type != "ARMATURE":
                    result.add(
                        "ERROR",
                        "MISSING_SKINNING_ARMATURE",
                        f"オブジェクト {obj.name} のスキニング参照先 {skin.armature_object_id} が存在しません。",
                        **context,
                    )
                    continue
                armature = armatures_by_id.get(target.data_id or "")
                bone_ids = {bone.bone_id for bone in armature.bones} if armature is not None else set()
                for group in skin.vertex_groups:
                    if group.bone_id is not None and group.bone_id not in bone_ids:
                        result.add(
                            "ERROR",
                            "INVALID_SKINNING_REFERENCE",
                            f"頂点グループ {group.group_name} が存在しないボーン {group.bone_id} を参照しています。",
                            bone_id=group.bone_id,
                            **context,
                        )
            if skin.armature_id is not None and skin.armature_id not in armatures_by_id:
                result.add(
                    "ERROR",
                    "MISSING_SKINNING_ARMATURE",
                    f"オブジェクト {obj.name} のスキニング参照先アーマチュア {skin.armature_id} が存在しません。",
                    **context,
                )
