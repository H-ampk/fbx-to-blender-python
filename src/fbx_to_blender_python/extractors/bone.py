"""ボーンのレスト状態と補助情報の抽出。

座標はアーマチュア空間のレスト状態（Bone.head_local / Bone.tail_local /
Bone.matrix_local）を使う。アーマチュアオブジェクトの Transform は適用しない。
"""

from __future__ import annotations

import math
from typing import Any

from fbx_to_blender_python.extractors.helpers import matrix_to_ir, vec3_from
from fbx_to_blender_python.schema import BoneData

IGNORED_CUSTOM_PROPERTIES = {"_RNA_UI", "cycles", "fbx_to_blender_object_id"}

BONE_SETTING_FIELDS = (
    "display_type",
    "show_wire",
    "use_envelope_multiply",
    "use_relative_parent",
    "use_cyclic_offset",
    "hide",
    "hide_select",
)
BBONE_SCALAR_FIELDS = (
    "bbone_segments",
    "bbone_mapping_mode",
    "bbone_x",
    "bbone_z",
    "bbone_handle_type_start",
    "bbone_handle_type_end",
    "bbone_handle_use_ease_start",
    "bbone_handle_use_ease_end",
    "bbone_rollin",
    "bbone_rollout",
    "use_endroll_as_inroll",
    "bbone_curveinx",
    "bbone_curveinz",
    "bbone_curveoutx",
    "bbone_curveoutz",
    "bbone_easein",
    "bbone_easeout",
    "use_scale_easing",
)
BBONE_VECTOR_FIELDS = (
    "bbone_handle_use_scale_start",
    "bbone_handle_use_scale_end",
    "bbone_scalein",
    "bbone_scaleout",
)


def plain_value(value: Any, depth: int = 0) -> tuple[bool, Any]:
    """ID プロパティを JSON 互換値へ変換する。評価はしない。"""
    if depth > 12:
        return False, None
    if value is None or isinstance(value, (bool, str)):
        return True, value
    if isinstance(value, int):
        return True, int(value)
    if isinstance(value, float):
        number = float(value)
        return (math.isfinite(number), number)
    type_name = type(value).__name__
    if type_name == "IDPropertyArray":
        items = value.to_list() if hasattr(value, "to_list") else list(value)
        converted = []
        for item in items:
            ok, plain = plain_value(item, depth + 1)
            if not ok:
                return False, None
            converted.append(plain)
        return True, converted
    if type_name == "IDPropertyGroup":
        converted_dict: dict[str, Any] = {}
        for key in value.keys():
            ok, plain = plain_value(value[key], depth + 1)
            if not ok:
                return False, None
            converted_dict[str(key)] = plain
        return True, converted_dict
    if isinstance(value, (list, tuple)):
        converted = []
        for item in value:
            ok, plain = plain_value(item, depth + 1)
            if not ok:
                return False, None
            converted.append(plain)
        return True, converted
    if isinstance(value, dict):
        converted_dict = {}
        for key, item in value.items():
            if not isinstance(key, str):
                return False, None
            ok, plain = plain_value(item, depth + 1)
            if not ok:
                return False, None
            converted_dict[key] = plain
        return True, converted_dict
    return False, None


def extract_custom_properties(owner: Any) -> tuple[dict[str, Any], list[str]]:
    """安全にシリアライズできるカスタムプロパティと、除外したキー。"""
    keys = getattr(owner, "keys", None)
    if not callable(keys):
        return {}, []
    try:
        names = [str(key) for key in keys()]
    except Exception:
        return {}, []
    result: dict[str, Any] = {}
    skipped: list[str] = []
    for name in names:
        if name in IGNORED_CUSTOM_PROPERTIES:
            continue
        try:
            value = owner[name]
        except Exception:
            skipped.append(name)
            continue
        ok, plain = plain_value(value)
        if ok:
            result[name] = plain
        else:
            skipped.append(name)
    return result, skipped


def extract_color(color: Any) -> dict[str, Any] | None:
    if color is None:
        return None
    palette = getattr(color, "palette", None)
    if palette is None:
        return None
    payload: dict[str, Any] = {"palette": str(palette)}
    if payload["palette"] == "CUSTOM":
        custom = getattr(color, "custom", None)
        if custom is not None:
            for key in ("normal", "select", "active"):
                value = getattr(custom, key, None)
                if value is not None:
                    payload[key] = [float(item) for item in value]
            if hasattr(custom, "show_colored_constraints"):
                payload["show_colored_constraints"] = bool(custom.show_colored_constraints)
    return payload


def _plain_attr(value: Any) -> Any:
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    return str(value)


def _zero_roll_frame(axis: tuple[float, float, float]) -> tuple[list[float], list[float]]:
    """Blender の roll=0 における X / Z 軸。axis は正規化したボーン方向。"""
    nx, ny, nz = axis
    # Blender の vec_roll_to_mat3_normalized と同じ規約。
    if nx * nx + nz * nz > 1.0e-12:
        theta = 1.0 + ny
        if abs(theta) < 1.0e-12:
            # -Y 方向。
            return [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]
        x_axis = [1.0 - nx * nx / theta, -nx, -nz * nx / theta]
        z_axis = [-nz * nx / theta, -nz, 1.0 - nz * nz / theta]
        return x_axis, z_axis
    if ny > 0.0:
        return [1.0, 0.0, 0.0], [0.0, 0.0, 1.0]
    return [-1.0, 0.0, 0.0], [0.0, 0.0, 1.0]


def roll_from_matrix(matrix: Any) -> float:
    """レスト行列から roll を求める。Blender API が無い場合の代替。"""
    y_axis = [float(matrix[r][1]) for r in range(3)]
    z_axis = [float(matrix[r][2]) for r in range(3)]
    norm = math.sqrt(sum(v * v for v in y_axis)) or 1.0
    axis = (y_axis[0] / norm, y_axis[1] / norm, y_axis[2] / norm)
    x0, z0 = _zero_roll_frame(axis)
    cos_roll = sum(z0[i] * z_axis[i] for i in range(3))
    sin_roll = sum(x0[i] * z_axis[i] for i in range(3))
    return math.atan2(sin_roll, cos_roll)


def extract_roll(bone: Any, matrix: Any) -> float:
    converter = getattr(bone, "AxisRollFromMatrix", None)
    to_3x3 = getattr(matrix, "to_3x3", None)
    if callable(converter) and callable(to_3x3):
        try:
            _axis, roll = converter(to_3x3())
            return float(roll)
        except Exception:
            pass
    return roll_from_matrix(matrix)


def _bbone(bone: Any, bone_ids_by_name: dict[str, str]) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for name in BBONE_SCALAR_FIELDS:
        if hasattr(bone, name):
            payload[name] = _plain_attr(getattr(bone, name))
    for name in BBONE_VECTOR_FIELDS:
        if hasattr(bone, name):
            value = getattr(bone, name)
            if name.startswith("bbone_handle_use_scale"):
                payload[name] = [bool(item) for item in value]
            else:
                payload[name] = [float(item) for item in value]
    for name in ("bbone_custom_handle_start", "bbone_custom_handle_end"):
        handle = getattr(bone, name, None)
        if handle is not None:
            payload[name] = bone_ids_by_name.get(str(handle.name))
    return payload


def extract_bone(
    bone: Any,
    bone_id: str,
    parent_id: str | None,
    bone_ids_by_name: dict[str, str],
) -> tuple[BoneData, list[str]]:
    """Bone 1 本を BoneData へ変換する。戻り値は除外したカスタムプロパティ名。"""
    head = getattr(bone, "head_local", getattr(bone, "head", (0.0, 0.0, 0.0)))
    tail = getattr(bone, "tail_local", getattr(bone, "tail", (0.0, 1.0, 0.0)))
    matrix = bone.matrix_local
    settings = {name: _plain_attr(getattr(bone, name)) for name in BONE_SETTING_FIELDS if hasattr(bone, name)}
    custom, skipped = extract_custom_properties(bone)
    data = BoneData(
        bone_id=bone_id,
        name=str(bone.name),
        parent_id=parent_id,
        head=vec3_from(head),
        tail=vec3_from(tail),
        roll=extract_roll(bone, matrix),
        matrix_local=matrix_to_ir(matrix),
        use_connect=bool(getattr(bone, "use_connect", False)),
        use_deform=bool(getattr(bone, "use_deform", True)),
        length=float(bone.length) if hasattr(bone, "length") else None,
        use_inherit_rotation=bool(bone.use_inherit_rotation) if hasattr(bone, "use_inherit_rotation") else None,
        inherit_scale=str(bone.inherit_scale) if hasattr(bone, "inherit_scale") else None,
        use_local_location=bool(bone.use_local_location) if hasattr(bone, "use_local_location") else None,
        head_radius=float(bone.head_radius) if hasattr(bone, "head_radius") else None,
        tail_radius=float(bone.tail_radius) if hasattr(bone, "tail_radius") else None,
        envelope_distance=float(bone.envelope_distance) if hasattr(bone, "envelope_distance") else None,
        envelope_weight=float(bone.envelope_weight) if hasattr(bone, "envelope_weight") else None,
        settings=settings,
        bbone=_bbone(bone, bone_ids_by_name),
        color=extract_color(getattr(bone, "color", None)),
        custom_properties=custom,
    )
    if skipped:
        data.unsupported["custom_properties"] = {"status": "UNSUPPORTED", "present": True, "names": skipped}
    return data, skipped
