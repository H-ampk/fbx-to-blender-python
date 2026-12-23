"""ボーン復元用リテラルの生成。bpy には依存しない。"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.armature_validator import rest_matrix_matches
from fbx_to_blender_python.generators.helpers import GenerationError, py_bool, py_float, py_str, tuple_literal
from fbx_to_blender_python.schema import BoneData


_STRINGS: dict[str, str] = {}

# Blender 5.3.1 の初期値。生成コードでは省略する。
_BONE_DEFAULTS: dict[str, Any] = {
    "display_type": "ARMATURE_DEFINED",
    "show_wire": False,
    "use_envelope_multiply": False,
    "use_relative_parent": False,
    "use_cyclic_offset": True,
    "hide": False,
    "hide_select": False,
    "bbone_segments": 1,
    "bbone_mapping_mode": "STRAIGHT",
    "bbone_x": 0.10000000149011612,
    "bbone_z": 0.10000000149011612,
    "bbone_handle_type_start": "AUTO",
    "bbone_handle_type_end": "AUTO",
    "bbone_handle_use_ease_start": False,
    "bbone_handle_use_ease_end": False,
    "bbone_rollin": 0.0,
    "bbone_rollout": 0.0,
    "use_endroll_as_inroll": False,
    "bbone_curveinx": 0.0,
    "bbone_curveinz": 0.0,
    "bbone_curveoutx": 0.0,
    "bbone_curveoutz": 0.0,
    "bbone_easein": 1.0,
    "bbone_easeout": 1.0,
    "use_scale_easing": False,
    "bbone_handle_use_scale_start": [False, False, False],
    "bbone_handle_use_scale_end": [False, False, False],
    "bbone_scalein": [1.0, 1.0, 1.0],
    "bbone_scaleout": [1.0, 1.0, 1.0],
}


def without_defaults(values: dict[str, Any], defaults: dict[str, Any]) -> dict[str, Any]:
    result = {}
    for key, value in values.items():
        if key in defaults:
            default = defaults[key]
            if isinstance(default, float) and isinstance(value, (int, float)) and not isinstance(value, bool):
                if abs(float(value) - default) <= 1e-7:
                    continue
            elif value == default:
                continue
        result[key] = value
    return result


def literal(value: Any) -> str:
    """JSON 互換値を Python リテラルへ変換する。コードとしては評価しない。"""
    if value is None:
        return "None"
    if isinstance(value, bool):
        return py_bool(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return py_float(value)
    if isinstance(value, str):
        cached = _STRINGS.get(value)
        if cached is None:
            cached = py_str(value)
            if len(_STRINGS) < 4096:
                _STRINGS[value] = cached
        return cached
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(literal(item) for item in value) + "]"
    if isinstance(value, dict):
        items = []
        for key, item in value.items():
            if not isinstance(key, str):
                raise GenerationError("辞書キーは文字列である必要があります。", code="INVALID_STRING")
            items.append(f"{py_str(key)}: {literal(item)}")
        return "{" + ", ".join(items) + "}"
    raise GenerationError(f"リテラルにできない値です: {type(value).__name__}", code="INVALID_VALUE")


def vec(values: Any) -> str:
    return tuple_literal(py_float(item) for item in values)


def mat(matrix: Any) -> str:
    return tuple_literal(vec(row) for row in matrix)


def bone_extras(bone: BoneData) -> dict[str, Any]:
    extras: dict[str, Any] = {}
    for name in (
        "use_inherit_rotation",
        "inherit_scale",
        "use_local_location",
        "head_radius",
        "tail_radius",
        "envelope_distance",
        "envelope_weight",
    ):
        value = getattr(bone, name)
        if value is not None:
            extras[name] = value
    if bone.settings:
        settings = without_defaults(bone.settings, _BONE_DEFAULTS)
        if settings:
            extras["settings"] = settings
    if bone.bbone:
        bbone = without_defaults(bone.bbone, _BONE_DEFAULTS)
        if bbone:
            extras["bbone"] = bbone
    if bone.color and bone.color.get("palette", "DEFAULT") != "DEFAULT":
        extras["color"] = dict(bone.color)
    if bone.custom_properties:
        extras["custom_properties"] = dict(bone.custom_properties)
    return extras


def bone_record(bone: BoneData) -> str:
    """(bone_id, name, parent_id, head, tail, roll, matrix_local, use_connect, use_deform, extras)"""
    matrix = mat(bone.matrix_local) if rest_matrix_matches(bone) else "None"
    extras = bone_extras(bone)
    return (
        "("
        + ", ".join(
            [
                py_str(bone.bone_id),
                py_str(bone.name),
                "None" if bone.parent_id is None else py_str(bone.parent_id),
                vec(bone.head),
                vec(bone.tail),
                py_float(bone.roll),
                matrix,
                py_bool(bool(bone.use_connect)),
                py_bool(bool(bone.use_deform)),
                literal(extras),
            ]
        )
        + ")"
    )
