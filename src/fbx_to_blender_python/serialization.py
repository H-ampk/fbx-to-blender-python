"""中間データの辞書 / JSON 変換。bpy には依存しない。"""

from __future__ import annotations

import json
import math
from dataclasses import fields, is_dataclass
from typing import Any, TypeVar

from fbx_to_blender_python.schema import (
    SCHEMA_VERSION,
    AnimationCurveData,
    ArmatureData,
    ArmatureModifierData,
    BoneCollectionData,
    BoneData,
    BoneParentReference,
    PoseBoneData,
    SkinningGroupReference,
    SkinningReference,
    ColorAttributeData,
    Diagnostic,
    ImagePayloadData,
    KeyframeData,
    MaterialData,
    MaterialSlotData,
    MeshData,
    Metadata,
    ModifierData,
    NormalData,
    ObjectData,
    SceneData,
    ShaderLinkData,
    ShaderNodeData,
    ShaderSocketData,
    ShapeKeyData,
    TextureData,
    TextureReference,
    TransformData,
    UVLayerData,
    VertexGroupData,
    WeightData,
)

T = TypeVar("T")


class SerializationError(ValueError):
    """シリアライズまたはデシリアライズに失敗したときに送出する。"""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code


def _ensure_finite(value: float, path: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise SerializationError(
            f"JSON で安全に表現できない数値です: {path}={value!r}",
            code="NON_FINITE_NUMBER",
        )
    return number


def _to_plain(value: Any, path: str) -> Any:
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float):
        return _ensure_finite(value, path)
    if isinstance(value, tuple):
        return [_to_plain(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, list):
        return [_to_plain(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        converted: dict[str, Any] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise SerializationError(
                    f"辞書キーは文字列である必要があります: {path}",
                    code="UNSUPPORTED_TYPE",
                )
            converted[key] = _to_plain(item, f"{path}.{key}")
        return converted
    if is_dataclass(value) and not isinstance(value, type):
        result: dict[str, Any] = {}
        for item in fields(value):
            result[item.name] = _to_plain(getattr(value, item.name), f"{path}.{item.name}")
        return result
    raise SerializationError(
        f"JSON で安全に表現できない型です: {path} ({type(value).__name__})",
        code="UNSUPPORTED_TYPE",
    )


def scene_to_dict(scene: SceneData) -> dict[str, Any]:
    """SceneData を JSON 互換の辞書へ変換する。"""
    if not isinstance(scene, SceneData):
        raise SerializationError("SceneData 以外は変換できません。", code="INVALID_ROOT")
    payload = _to_plain(scene, "scene")
    if not isinstance(payload, dict):
        raise SerializationError("シーンの辞書化に失敗しました。", code="INVALID_ROOT")
    return payload


def scene_to_json(scene: SceneData, *, indent: int | None = 2) -> str:
    """SceneData を JSON 文字列へ変換する。NaN / Infinity は拒否する。"""
    payload = scene_to_dict(scene)
    try:
        return json.dumps(payload, ensure_ascii=False, allow_nan=False, indent=indent)
    except ValueError as exc:
        raise SerializationError(str(exc), code="NON_FINITE_NUMBER") from exc


def _require_mapping(data: Any, path: str) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise SerializationError(f"{path} はオブジェクトである必要があります。", code="INVALID_STRUCTURE")
    return data


def _require_list(data: Any, path: str) -> list[Any]:
    if not isinstance(data, list):
        raise SerializationError(f"{path} は配列である必要があります。", code="INVALID_STRUCTURE")
    return data


def _require_key(data: dict[str, Any], key: str, path: str) -> Any:
    if key not in data:
        raise SerializationError(f"必須フィールドがありません: {path}.{key}", code="MISSING_FIELD")
    return data[key]


def _as_str(value: Any, path: str) -> str:
    if not isinstance(value, str):
        raise SerializationError(f"{path} は文字列である必要があります。", code="INVALID_TYPE")
    return value


def _as_optional_str(value: Any, path: str) -> str | None:
    if value is None:
        return None
    return _as_str(value, path)


def _as_bool(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        raise SerializationError(f"{path} は真偽値である必要があります。", code="INVALID_TYPE")
    return value


def _as_int(value: Any, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise SerializationError(f"{path} は整数である必要があります。", code="INVALID_TYPE")
    return value


def _as_float(value: Any, path: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise SerializationError(f"{path} は数値である必要があります。", code="INVALID_TYPE")
    return _ensure_finite(float(value), path)


def _as_vec(value: Any, size: int, path: str) -> tuple[float, ...]:
    items = _require_list(value, path)
    if len(items) != size:
        raise SerializationError(
            f"{path} の要素数は {size} である必要があります。",
            code="INVALID_STRUCTURE",
        )
    return tuple(_as_float(item, f"{path}[{index}]") for index, item in enumerate(items))


def _as_vec2(value: Any, path: str) -> tuple[float, float]:
    vector = _as_vec(value, 2, path)
    return (vector[0], vector[1])


def _as_vec3(value: Any, path: str) -> tuple[float, float, float]:
    vector = _as_vec(value, 3, path)
    return (vector[0], vector[1], vector[2])


def _as_vec4(value: Any, path: str) -> tuple[float, float, float, float]:
    vector = _as_vec(value, 4, path)
    return (vector[0], vector[1], vector[2], vector[3])


def _as_mat4(
    value: Any, path: str
) -> tuple[
    tuple[float, float, float, float],
    tuple[float, float, float, float],
    tuple[float, float, float, float],
    tuple[float, float, float, float],
]:
    rows = _require_list(value, path)
    if len(rows) != 4:
        raise SerializationError(f"{path} は 4x4 行列である必要があります。", code="INVALID_STRUCTURE")
    return (
        _as_vec4(rows[0], f"{path}[0]"),
        _as_vec4(rows[1], f"{path}[1]"),
        _as_vec4(rows[2], f"{path}[2]"),
        _as_vec4(rows[3], f"{path}[3]"),
    )


def _as_dict(value: Any, path: str) -> dict[str, Any]:
    mapping = _require_mapping(value, path)
    converted: dict[str, Any] = {}
    for key, item in mapping.items():
        if not isinstance(key, str):
            raise SerializationError(f"{path} のキーは文字列である必要があります。", code="INVALID_TYPE")
        converted[key] = _restore_plain(item, f"{path}.{key}")
    return converted


def _restore_plain(value: Any, path: str) -> Any:
    if value is None or isinstance(value, (str, bool)):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    if isinstance(value, float):
        return _ensure_finite(value, path)
    if isinstance(value, list):
        return [_restore_plain(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if isinstance(value, dict):
        return _as_dict(value, path)
    raise SerializationError(
        f"JSON から復元できない型です: {path} ({type(value).__name__})",
        code="UNSUPPORTED_TYPE",
    )


def _unknown_fields(data: dict[str, Any], known: set[str]) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    for key, value in data.items():
        if key not in known:
            extra[key] = _restore_plain(value, key)
    return extra


def _merge_unsupported(existing: dict[str, Any], unknown: dict[str, Any]) -> dict[str, Any]:
    merged = dict(existing)
    merged.update(unknown)
    return merged


def metadata_from_dict(data: Any) -> Metadata:
    mapping = _require_mapping(data, "metadata")
    known = {
        "schema_version",
        "generator_version",
        "blender_version",
        "source_format",
        "coordinate_system",
        "unit_system",
        "extra",
    }
    extra = _as_dict(mapping.get("extra", {}), "metadata.extra")
    extra.update(_unknown_fields(mapping, known))
    schema_version = _as_str(
        mapping.get("schema_version", SCHEMA_VERSION),
        "metadata.schema_version",
    )
    return Metadata(
        schema_version=schema_version,
        generator_version=_as_str(mapping.get("generator_version", ""), "metadata.generator_version"),
        blender_version=_as_optional_str(mapping.get("blender_version"), "metadata.blender_version"),
        source_format=_as_str(mapping.get("source_format", "FBX"), "metadata.source_format"),
        coordinate_system=_as_str(
            mapping.get("coordinate_system", "RIGHT_HANDED_Z_UP"),
            "metadata.coordinate_system",
        ),
        unit_system=_as_str(mapping.get("unit_system", "METERS"), "metadata.unit_system"),
        extra=extra,
    )


def diagnostic_from_dict(data: Any, path: str) -> Diagnostic:
    mapping = _require_mapping(data, path)
    return Diagnostic(
        severity=_as_str(_require_key(mapping, "severity", path), f"{path}.severity"),
        code=_as_str(_require_key(mapping, "code", path), f"{path}.code"),
        message=_as_str(_require_key(mapping, "message", path), f"{path}.message"),
        context=_as_dict(mapping.get("context", {}), f"{path}.context"),
    )


def transform_from_dict(data: Any, path: str) -> TransformData:
    mapping = _require_mapping(data, path)
    defaults = TransformData()
    return TransformData(
        location=_as_vec3(mapping.get("location", list(defaults.location)), f"{path}.location"),
        rotation_mode=_as_str(mapping.get("rotation_mode", defaults.rotation_mode), f"{path}.rotation_mode"),
        rotation_euler=_as_vec3(
            mapping.get("rotation_euler", list(defaults.rotation_euler)),
            f"{path}.rotation_euler",
        ),
        rotation_quaternion=_as_vec4(
            mapping.get("rotation_quaternion", list(defaults.rotation_quaternion)),
            f"{path}.rotation_quaternion",
        ),
        rotation_axis_angle=_as_vec4(
            mapping.get("rotation_axis_angle", list(defaults.rotation_axis_angle)),
            f"{path}.rotation_axis_angle",
        ),
        scale=_as_vec3(mapping.get("scale", list(defaults.scale)), f"{path}.scale"),
        matrix_local=_as_mat4(
            mapping.get("matrix_local", [list(row) for row in defaults.matrix_local]),
            f"{path}.matrix_local",
        ),
        matrix_world=_as_mat4(
            mapping.get("matrix_world", [list(row) for row in defaults.matrix_world]),
            f"{path}.matrix_world",
        ),
        matrix_parent_inverse=_as_mat4(
            mapping.get("matrix_parent_inverse", [list(row) for row in defaults.matrix_parent_inverse]),
            f"{path}.matrix_parent_inverse",
        ),
    )


def modifier_from_dict(data: Any, path: str) -> ModifierData:
    mapping = _require_mapping(data, path)
    known = {"name", "modifier_type", "properties", "unsupported", "armature"}
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    armature = mapping.get("armature")
    return ModifierData(
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        modifier_type=_as_str(_require_key(mapping, "modifier_type", path), f"{path}.modifier_type"),
        properties=_as_dict(mapping.get("properties", {}), f"{path}.properties"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
        armature=None if armature is None else armature_modifier_from_dict(armature, f"{path}.armature"),
    )


def armature_modifier_from_dict(data: Any, path: str) -> ArmatureModifierData:
    mapping = _require_mapping(data, path)
    defaults = ArmatureModifierData()
    values: dict[str, Any] = {}
    for item in fields(ArmatureModifierData):
        name = item.name
        raw = mapping.get(name, getattr(defaults, name))
        item_path = f"{path}.{name}"
        if name == "index":
            values[name] = _as_int(raw, item_path)
        elif name in {"armature_object_id", "armature_id", "vertex_group_id"}:
            values[name] = _as_optional_str(raw, item_path)
        elif name == "vertex_group":
            values[name] = _as_str(raw, item_path)
        else:
            values[name] = _as_bool(raw, item_path)
    return ArmatureModifierData(**values)


def bone_parent_from_dict(data: Any, path: str) -> BoneParentReference:
    mapping = _require_mapping(data, path)
    return BoneParentReference(
        parent_object_id=_as_str(_require_key(mapping, "parent_object_id", path), f"{path}.parent_object_id"),
        parent_bone_id=_as_optional_str(mapping.get("parent_bone_id"), f"{path}.parent_bone_id"),
        parent_type=_as_str(mapping.get("parent_type", "BONE"), f"{path}.parent_type"),
        parent_bone_name=_as_str(mapping.get("parent_bone_name", ""), f"{path}.parent_bone_name"),
        head_tail_factor=_as_float(mapping.get("head_tail_factor", 1.0), f"{path}.head_tail_factor"),
    )


def skinning_reference_from_dict(data: Any, path: str) -> SkinningReference:
    mapping = _require_mapping(data, path)
    groups: list[SkinningGroupReference] = []
    for index, item in enumerate(_require_list(mapping.get("vertex_groups", []), f"{path}.vertex_groups")):
        group_path = f"{path}.vertex_groups[{index}]"
        group = _require_mapping(item, group_path)
        groups.append(
            SkinningGroupReference(
                index=_as_int(group.get("index", index), f"{group_path}.index"),
                group_name=_as_str(_require_key(group, "group_name", group_path), f"{group_path}.group_name"),
                bone_id=_as_optional_str(group.get("bone_id"), f"{group_path}.bone_id"),
                bone_name=_as_optional_str(group.get("bone_name"), f"{group_path}.bone_name"),
                lock_weight=_as_bool(group.get("lock_weight", False), f"{group_path}.lock_weight"),
                group_id=_as_optional_str(group.get("group_id"), f"{group_path}.group_id"),
            )
        )
    return SkinningReference(
        armature_object_id=_as_optional_str(mapping.get("armature_object_id"), f"{path}.armature_object_id"),
        armature_id=_as_optional_str(mapping.get("armature_id"), f"{path}.armature_id"),
        modifier_name=_as_optional_str(mapping.get("modifier_name"), f"{path}.modifier_name"),
        relation=_as_str(mapping.get("relation", "MODIFIER"), f"{path}.relation"),
        vertex_groups=groups,
        weights_extracted=_as_bool(mapping.get("weights_extracted", False), f"{path}.weights_extracted"),
    )


def _as_bool3(value: Any, path: str) -> tuple[bool, bool, bool]:
    items = _require_list(value, path)
    if len(items) != 3:
        raise SerializationError(f"{path} の要素数は 3 である必要があります。", code="INVALID_STRUCTURE")
    return (
        _as_bool(items[0], f"{path}[0]"),
        _as_bool(items[1], f"{path}[1]"),
        _as_bool(items[2], f"{path}[2]"),
    )


def _optional_float(value: Any, path: str) -> float | None:
    if value is None:
        return None
    return _as_float(value, path)


def _optional_dict(value: Any, path: str) -> dict[str, Any] | None:
    if value is None:
        return None
    return _as_dict(value, path)


def pose_bone_from_dict(data: Any, path: str) -> PoseBoneData:
    mapping = _require_mapping(data, path)
    known = {item.name for item in fields(PoseBoneData)}
    defaults = PoseBoneData(bone_id="tmp")
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return PoseBoneData(
        bone_id=_as_str(_require_key(mapping, "bone_id", path), f"{path}.bone_id"),
        location=_as_vec3(mapping.get("location", list(defaults.location)), f"{path}.location"),
        rotation_mode=_as_str(mapping.get("rotation_mode", defaults.rotation_mode), f"{path}.rotation_mode"),
        rotation_euler=_as_vec3(mapping.get("rotation_euler", list(defaults.rotation_euler)), f"{path}.rotation_euler"),
        rotation_quaternion=_as_vec4(
            mapping.get("rotation_quaternion", list(defaults.rotation_quaternion)),
            f"{path}.rotation_quaternion",
        ),
        rotation_axis_angle=_as_vec4(
            mapping.get("rotation_axis_angle", list(defaults.rotation_axis_angle)),
            f"{path}.rotation_axis_angle",
        ),
        scale=_as_vec3(mapping.get("scale", list(defaults.scale)), f"{path}.scale"),
        matrix_basis=_as_mat4(
            mapping.get("matrix_basis", [list(row) for row in defaults.matrix_basis]),
            f"{path}.matrix_basis",
        ),
        matrix=_as_mat4(mapping.get("matrix", [list(row) for row in defaults.matrix]), f"{path}.matrix"),
        lock_location=_as_bool3(mapping.get("lock_location", [False, False, False]), f"{path}.lock_location"),
        lock_rotation=_as_bool3(mapping.get("lock_rotation", [False, False, False]), f"{path}.lock_rotation"),
        lock_rotation_w=_as_bool(mapping.get("lock_rotation_w", False), f"{path}.lock_rotation_w"),
        lock_rotations_4d=_as_bool(mapping.get("lock_rotations_4d", False), f"{path}.lock_rotations_4d"),
        lock_scale=_as_bool3(mapping.get("lock_scale", [False, False, False]), f"{path}.lock_scale"),
        ik=_as_dict(mapping.get("ik", {}), f"{path}.ik"),
        bbone=_as_dict(mapping.get("bbone", {}), f"{path}.bbone"),
        color=_optional_dict(mapping.get("color"), f"{path}.color"),
        hide=_as_bool(mapping.get("hide", False), f"{path}.hide"),
        custom_properties=_as_dict(mapping.get("custom_properties", {}), f"{path}.custom_properties"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
    )


def weight_from_dict(data: Any, path: str) -> WeightData:
    mapping = _require_mapping(data, path)
    return WeightData(
        vertex_index=_as_int(_require_key(mapping, "vertex_index", path), f"{path}.vertex_index"),
        weight=_as_float(_require_key(mapping, "weight", path), f"{path}.weight"),
    )


def vertex_group_from_dict(data: Any, path: str) -> VertexGroupData:
    mapping = _require_mapping(data, path)
    weights = [
        weight_from_dict(item, f"{path}.weights[{index}]")
        for index, item in enumerate(_require_list(mapping.get("weights", []), f"{path}.weights"))
    ]
    return VertexGroupData(
        group_id=_as_str(_require_key(mapping, "group_id", path), f"{path}.group_id"),
        group_name=_as_str(_require_key(mapping, "group_name", path), f"{path}.group_name"),
        bone_name=_as_optional_str(mapping.get("bone_name"), f"{path}.bone_name"),
        weights=weights,
        index=None if mapping.get("index") is None else _as_int(mapping.get("index"), f"{path}.index"),
        lock_weight=None
        if mapping.get("lock_weight") is None
        else _as_bool(mapping.get("lock_weight"), f"{path}.lock_weight"),
    )


def object_from_dict(data: Any, path: str) -> ObjectData:
    mapping = _require_mapping(data, path)
    known = {
        "object_id",
        "name",
        "object_type",
        "original_type",
        "parent_id",
        "data_id",
        "transform",
        "material_slots",
        "vertex_groups",
        "modifiers",
        "custom_properties",
        "unsupported",
        "material_slot_bindings",
        "bone_parent",
        "pose_bones",
        "armature_object",
        "skinning_references",
        "active_vertex_group",
    }
    object_type = _as_str(_require_key(mapping, "object_type", path), f"{path}.object_type")
    original_type = _as_str(mapping.get("original_type", object_type), f"{path}.original_type")
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return ObjectData(
        object_id=_as_str(_require_key(mapping, "object_id", path), f"{path}.object_id"),
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        object_type=object_type,
        original_type=original_type,
        parent_id=_as_optional_str(mapping.get("parent_id"), f"{path}.parent_id"),
        data_id=_as_optional_str(mapping.get("data_id"), f"{path}.data_id"),
        transform=transform_from_dict(mapping.get("transform", {}), f"{path}.transform"),
        material_slots=[
            _as_str(item, f"{path}.material_slots[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("material_slots", []), f"{path}.material_slots")
            )
        ],
        vertex_groups=[
            vertex_group_from_dict(item, f"{path}.vertex_groups[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("vertex_groups", []), f"{path}.vertex_groups")
            )
        ],
        modifiers=[
            modifier_from_dict(item, f"{path}.modifiers[{index}]")
            for index, item in enumerate(_require_list(mapping.get("modifiers", []), f"{path}.modifiers"))
        ],
        custom_properties=_as_dict(mapping.get("custom_properties", {}), f"{path}.custom_properties"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
        material_slot_bindings=_optional_slots(mapping.get("material_slot_bindings"), f"{path}.material_slot_bindings"),
        bone_parent=None
        if mapping.get("bone_parent") is None
        else bone_parent_from_dict(mapping.get("bone_parent"), f"{path}.bone_parent"),
        pose_bones=None
        if mapping.get("pose_bones") is None
        else [
            pose_bone_from_dict(item, f"{path}.pose_bones[{index}]")
            for index, item in enumerate(_require_list(mapping.get("pose_bones"), f"{path}.pose_bones"))
        ],
        armature_object=_optional_dict(mapping.get("armature_object"), f"{path}.armature_object"),
        skinning_references=None
        if mapping.get("skinning_references") is None
        else [
            skinning_reference_from_dict(item, f"{path}.skinning_references[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("skinning_references"), f"{path}.skinning_references")
            )
        ],
        active_vertex_group=None
        if mapping.get("active_vertex_group") is None
        else _as_int(mapping.get("active_vertex_group"), f"{path}.active_vertex_group"),
    )


def _optional_slots(value: Any, path: str) -> list[MaterialSlotData] | None:
    if value is None:
        return None
    slots: list[MaterialSlotData] = []
    for index, item in enumerate(_require_list(value, path)):
        item_path = f"{path}[{index}]"
        mapping = _require_mapping(item, item_path)
        slots.append(
            MaterialSlotData(
                link=_as_str(mapping.get("link", "DATA"), f"{item_path}.link"),
                material_id=_as_optional_str(mapping.get("material_id"), f"{item_path}.material_id"),
            )
        )
    return slots


def uv_layer_from_dict(data: Any, path: str) -> UVLayerData:
    mapping = _require_mapping(data, path)
    return UVLayerData(
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        coordinates=[
            _as_vec2(item, f"{path}.coordinates[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("coordinates", []), f"{path}.coordinates")
            )
        ],
        active=_as_bool(mapping.get("active", False), f"{path}.active"),
        active_render=_as_bool(mapping.get("active_render", False), f"{path}.active_render"),
    )


def _as_optional_bool(value: Any, path: str) -> bool | None:
    if value is None:
        return None
    return _as_bool(value, path)


def _as_index_pair(value: Any, path: str) -> tuple[int, int]:
    items = _require_list(value, path)
    if len(items) != 2:
        raise SerializationError(f"{path} は 2 要素である必要があります。", code="INVALID_STRUCTURE")
    return (_as_int(items[0], f"{path}[0]"), _as_int(items[1], f"{path}[1]"))


def _as_optional_pairs(value: Any, path: str) -> list[tuple[int, int]] | None:
    if value is None:
        return None
    return [_as_index_pair(item, f"{path}[{index}]") for index, item in enumerate(_require_list(value, path))]


def normal_from_dict(data: Any, path: str) -> NormalData:
    mapping = _require_mapping(data, path)
    return NormalData(
        domain=_as_str(_require_key(mapping, "domain", path), f"{path}.domain"),
        vectors=[
            _as_vec3(item, f"{path}.vectors[{index}]")
            for index, item in enumerate(_require_list(mapping.get("vectors", []), f"{path}.vectors"))
        ],
        custom=_as_optional_bool(mapping.get("custom"), f"{path}.custom"),
        encoded_custom_normals=_as_optional_pairs(
            mapping.get("encoded_custom_normals"),
            f"{path}.encoded_custom_normals",
        ),
    )


def color_attribute_from_dict(data: Any, path: str) -> ColorAttributeData:
    mapping = _require_mapping(data, path)
    return ColorAttributeData(
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        domain=_as_str(mapping.get("domain", "POINT"), f"{path}.domain"),
        data_type=_as_str(mapping.get("data_type", "FLOAT_COLOR"), f"{path}.data_type"),
        colors=[
            _as_vec4(item, f"{path}.colors[{index}]")
                for index, item in enumerate(_require_list(mapping.get("colors", []), f"{path}.colors"))
        ],
        active=_as_bool(mapping.get("active", False), f"{path}.active"),
        active_render=_as_bool(mapping.get("active_render", False), f"{path}.active_render"),
    )


def shape_key_from_dict(data: Any, path: str) -> ShapeKeyData:
    mapping = _require_mapping(data, path)
    known = {
        "shape_key_id",
        "name",
        "relative_key_id",
        "coordinates",
        "value",
        "slider_min",
        "slider_max",
        "vertex_group",
        "relative",
        "interpolation",
        "unsupported",
    }
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return ShapeKeyData(
        shape_key_id=_as_str(_require_key(mapping, "shape_key_id", path), f"{path}.shape_key_id"),
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        relative_key_id=_as_optional_str(mapping.get("relative_key_id"), f"{path}.relative_key_id"),
        coordinates=[
            _as_vec3(item, f"{path}.coordinates[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("coordinates", []), f"{path}.coordinates")
            )
        ],
        value=_as_float(mapping.get("value", 0.0), f"{path}.value"),
        slider_min=_as_float(mapping.get("slider_min", 0.0), f"{path}.slider_min"),
        slider_max=_as_float(mapping.get("slider_max", 1.0), f"{path}.slider_max"),
        vertex_group=_as_optional_str(mapping.get("vertex_group"), f"{path}.vertex_group"),
        relative=_as_bool(mapping.get("relative", True), f"{path}.relative"),
        interpolation=_as_str(mapping.get("interpolation", "KEY_LINEAR"), f"{path}.interpolation"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
    )


def mesh_from_dict(data: Any, path: str) -> MeshData:
    mapping = _require_mapping(data, path)
    known = {
        "mesh_id",
        "name",
        "vertices",
        "edges",
        "faces",
        "material_indices",
        "smooth_flags",
        "uv_layers",
        "normals",
        "color_attributes",
        "shape_keys",
        "unsupported",
        "sharp_edges",
        "seam_edges",
        "material_slots",
        "weight_membership_order",
    }
    faces: list[list[int]] = []
    for face_index, face in enumerate(_require_list(mapping.get("faces", []), f"{path}.faces")):
        faces.append(
            [
                _as_int(vertex, f"{path}.faces[{face_index}][{corner}]")
                for corner, vertex in enumerate(_require_list(face, f"{path}.faces[{face_index}]"))
            ]
        )
    edges: list[tuple[int, int]] = []
    for edge_index, edge in enumerate(_require_list(mapping.get("edges", []), f"{path}.edges")):
        items = _require_list(edge, f"{path}.edges[{edge_index}]")
        if len(items) != 2:
            raise SerializationError(
                f"{path}.edges[{edge_index}] は 2 要素である必要があります。",
                code="INVALID_STRUCTURE",
            )
        edges.append(
            (
                _as_int(items[0], f"{path}.edges[{edge_index}][0]"),
                _as_int(items[1], f"{path}.edges[{edge_index}][1]"),
            )
        )
    normals_data = mapping.get("normals")
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return MeshData(
        mesh_id=_as_str(_require_key(mapping, "mesh_id", path), f"{path}.mesh_id"),
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        vertices=[
            _as_vec3(item, f"{path}.vertices[{index}]")
            for index, item in enumerate(_require_list(mapping.get("vertices", []), f"{path}.vertices"))
        ],
        edges=edges,
        faces=faces,
        material_indices=[
            _as_int(item, f"{path}.material_indices[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("material_indices", []), f"{path}.material_indices")
            )
        ],
        smooth_flags=[
            _as_bool(item, f"{path}.smooth_flags[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("smooth_flags", []), f"{path}.smooth_flags")
            )
        ],
        uv_layers=[
            uv_layer_from_dict(item, f"{path}.uv_layers[{index}]")
            for index, item in enumerate(_require_list(mapping.get("uv_layers", []), f"{path}.uv_layers"))
        ],
        normals=None if normals_data is None else normal_from_dict(normals_data, f"{path}.normals"),
        color_attributes=[
            color_attribute_from_dict(item, f"{path}.color_attributes[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("color_attributes", []), f"{path}.color_attributes")
            )
        ],
        shape_keys=[
            shape_key_from_dict(item, f"{path}.shape_keys[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("shape_keys", []), f"{path}.shape_keys")
            )
        ],
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
        sharp_edges=_as_optional_pairs(mapping.get("sharp_edges"), f"{path}.sharp_edges"),
        seam_edges=_as_optional_pairs(mapping.get("seam_edges"), f"{path}.seam_edges"),
        material_slots=_optional_slots(mapping.get("material_slots"), f"{path}.material_slots"),
        weight_membership_order=_optional_membership_order(
            mapping.get("weight_membership_order"), f"{path}.weight_membership_order"
        ),
    )


def _optional_membership_order(value: Any, path: str) -> list[list[int]] | None:
    if value is None:
        return None
    result: list[list[int]] = []
    for index, item in enumerate(_require_list(value, path)):
        item_path = f"{path}[{index}]"
        result.append([_as_int(entry, f"{item_path}[{slot}]") for slot, entry in enumerate(_require_list(item, item_path))])
    return result


def texture_reference_from_dict(data: Any, path: str) -> TextureReference:
    mapping = _require_mapping(data, path)
    return TextureReference(
        texture_id=_as_str(_require_key(mapping, "texture_id", path), f"{path}.texture_id"),
        role=_as_str(mapping.get("role", "BASE_COLOR"), f"{path}.role"),
    )


def material_from_dict(data: Any, path: str) -> MaterialData:
    mapping = _require_mapping(data, path)
    known = {
        "material_id",
        "name",
        "base_color",
        "metallic",
        "roughness",
        "alpha",
        "emission",
        "texture_references",
        "node_tree",
        "unsupported",
        "viewport_color",
        "viewport_metallic",
        "viewport_roughness",
        "nodes_enabled",
        "use_backface_culling",
        "render_settings",
        "nodes",
        "links",
        "active_output_node_id",
    }
    node_tree = mapping.get("node_tree")
    viewport_color = mapping.get("viewport_color")
    render_settings = mapping.get("render_settings")
    nodes = mapping.get("nodes")
    links = mapping.get("links")
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    defaults = MaterialData(material_id="tmp", name="tmp")
    return MaterialData(
        material_id=_as_str(_require_key(mapping, "material_id", path), f"{path}.material_id"),
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        base_color=_as_vec4(mapping.get("base_color", list(defaults.base_color)), f"{path}.base_color"),
        metallic=_as_float(mapping.get("metallic", defaults.metallic), f"{path}.metallic"),
        roughness=_as_float(mapping.get("roughness", defaults.roughness), f"{path}.roughness"),
        alpha=_as_float(mapping.get("alpha", defaults.alpha), f"{path}.alpha"),
        emission=_as_vec3(mapping.get("emission", list(defaults.emission)), f"{path}.emission"),
        texture_references=[
            texture_reference_from_dict(item, f"{path}.texture_references[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("texture_references", []), f"{path}.texture_references")
            )
        ],
        node_tree=None if node_tree is None else _as_dict(node_tree, f"{path}.node_tree"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
        viewport_color=None if viewport_color is None else _as_vec4(viewport_color, f"{path}.viewport_color"),
        viewport_metallic=_optional_float(mapping.get("viewport_metallic"), f"{path}.viewport_metallic"),
        viewport_roughness=_optional_float(mapping.get("viewport_roughness"), f"{path}.viewport_roughness"),
        nodes_enabled=_as_optional_bool(mapping.get("nodes_enabled"), f"{path}.nodes_enabled"),
        use_backface_culling=_as_optional_bool(mapping.get("use_backface_culling"), f"{path}.use_backface_culling"),
        render_settings=None if render_settings is None else _as_dict(render_settings, f"{path}.render_settings"),
        nodes=None
        if nodes is None
        else [
            shader_node_from_dict(item, f"{path}.nodes[{index}]")
            for index, item in enumerate(_require_list(nodes, f"{path}.nodes"))
        ],
        links=None
        if links is None
        else [
            shader_link_from_dict(item, f"{path}.links[{index}]")
            for index, item in enumerate(_require_list(links, f"{path}.links"))
        ],
        active_output_node_id=_as_optional_str(mapping.get("active_output_node_id"), f"{path}.active_output_node_id"),
    )


def _optional_float(value: Any, path: str) -> float | None:
    if value is None:
        return None
    return _as_float(value, path)


def _optional_int(value: Any, path: str) -> int | None:
    if value is None:
        return None
    return _as_int(value, path)


def shader_socket_from_dict(data: Any, path: str) -> ShaderSocketData:
    mapping = _require_mapping(data, path)
    return ShaderSocketData(
        index=_as_int(_require_key(mapping, "index", path), f"{path}.index"),
        name=_as_str(mapping.get("name", ""), f"{path}.name"),
        identifier=_as_optional_str(mapping.get("identifier"), f"{path}.identifier"),
        socket_type=_as_str(mapping.get("socket_type", ""), f"{path}.socket_type"),
        default_value=_restore_plain(mapping.get("default_value"), f"{path}.default_value"),
        has_value=_as_bool(mapping.get("has_value", False), f"{path}.has_value"),
        is_linked=_as_bool(mapping.get("is_linked", False), f"{path}.is_linked"),
        enabled=_as_bool(mapping.get("enabled", True), f"{path}.enabled"),
        hide=_as_bool(mapping.get("hide", False), f"{path}.hide"),
    )


def shader_node_from_dict(data: Any, path: str) -> ShaderNodeData:
    mapping = _require_mapping(data, path)
    known = {
        "node_id",
        "node_type",
        "name",
        "label",
        "location",
        "supported",
        "inputs",
        "outputs",
        "properties",
        "texture_id",
        "parent_node_id",
        "width",
        "hide",
        "mute",
        "unsupported",
    }
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return ShaderNodeData(
        node_id=_as_str(_require_key(mapping, "node_id", path), f"{path}.node_id"),
        node_type=_as_str(_require_key(mapping, "node_type", path), f"{path}.node_type"),
        name=_as_str(mapping.get("name", ""), f"{path}.name"),
        label=_as_str(mapping.get("label", ""), f"{path}.label"),
        location=_as_vec2(mapping.get("location", [0.0, 0.0]), f"{path}.location"),
        supported=_as_bool(mapping.get("supported", True), f"{path}.supported"),
        inputs=[
            shader_socket_from_dict(item, f"{path}.inputs[{index}]")
            for index, item in enumerate(_require_list(mapping.get("inputs", []), f"{path}.inputs"))
        ],
        outputs=[
            shader_socket_from_dict(item, f"{path}.outputs[{index}]")
            for index, item in enumerate(_require_list(mapping.get("outputs", []), f"{path}.outputs"))
        ],
        properties=_as_dict(mapping.get("properties", {}), f"{path}.properties"),
        texture_id=_as_optional_str(mapping.get("texture_id"), f"{path}.texture_id"),
        parent_node_id=_as_optional_str(mapping.get("parent_node_id"), f"{path}.parent_node_id"),
        width=_optional_float(mapping.get("width"), f"{path}.width"),
        hide=_as_bool(mapping.get("hide", False), f"{path}.hide"),
        mute=_as_bool(mapping.get("mute", False), f"{path}.mute"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
    )


def shader_link_from_dict(data: Any, path: str) -> ShaderLinkData:
    mapping = _require_mapping(data, path)
    return ShaderLinkData(
        from_node_id=_as_str(_require_key(mapping, "from_node_id", path), f"{path}.from_node_id"),
        to_node_id=_as_str(_require_key(mapping, "to_node_id", path), f"{path}.to_node_id"),
        from_socket_identifier=_as_optional_str(mapping.get("from_socket_identifier"), f"{path}.from_socket_identifier"),
        to_socket_identifier=_as_optional_str(mapping.get("to_socket_identifier"), f"{path}.to_socket_identifier"),
        from_socket_name=_as_str(mapping.get("from_socket_name", ""), f"{path}.from_socket_name"),
        to_socket_name=_as_str(mapping.get("to_socket_name", ""), f"{path}.to_socket_name"),
        from_socket_index=_optional_int(mapping.get("from_socket_index"), f"{path}.from_socket_index"),
        to_socket_index=_optional_int(mapping.get("to_socket_index"), f"{path}.to_socket_index"),
        from_socket_type=_as_str(mapping.get("from_socket_type", ""), f"{path}.from_socket_type"),
        to_socket_type=_as_str(mapping.get("to_socket_type", ""), f"{path}.to_socket_type"),
        is_muted=_as_bool(mapping.get("is_muted", False), f"{path}.is_muted"),
        is_valid=_as_bool(mapping.get("is_valid", True), f"{path}.is_valid"),
    )


def image_payload_from_dict(data: Any, path: str) -> ImagePayloadData:
    mapping = _require_mapping(data, path)
    return ImagePayloadData(
        payload_id=_as_str(_require_key(mapping, "payload_id", path), f"{path}.payload_id"),
        sha256=_as_str(_require_key(mapping, "sha256", path), f"{path}.sha256"),
        data=_as_str(_require_key(mapping, "data", path), f"{path}.data"),
        size_bytes=_as_int(_require_key(mapping, "size_bytes", path), f"{path}.size_bytes"),
        encoding=_as_str(mapping.get("encoding", "ORIGINAL_BYTES"), f"{path}.encoding"),
        file_format=_as_optional_str(mapping.get("file_format"), f"{path}.file_format"),
    )


def texture_from_dict(data: Any, path: str) -> TextureData:
    mapping = _require_mapping(data, path)
    known = {
        "texture_id",
        "name",
        "file_format",
        "color_space",
        "width",
        "height",
        "source_type",
        "embedded_data",
        "relative_path",
        "unsupported",
        "alpha_mode",
        "channels",
        "bit_depth",
        "is_float",
        "payload_id",
        "status",
        "color_space_interop",
        "generated",
        "use_fake_user",
    }
    width = mapping.get("width")
    generated = mapping.get("generated")
    height = mapping.get("height")
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return TextureData(
        texture_id=_as_str(_require_key(mapping, "texture_id", path), f"{path}.texture_id"),
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        file_format=_as_optional_str(mapping.get("file_format"), f"{path}.file_format"),
        color_space=_as_optional_str(mapping.get("color_space"), f"{path}.color_space"),
        width=None if width is None else _as_int(width, f"{path}.width"),
        height=None if height is None else _as_int(height, f"{path}.height"),
        source_type=_as_str(mapping.get("source_type", "UNKNOWN"), f"{path}.source_type"),
        embedded_data=_as_optional_str(mapping.get("embedded_data"), f"{path}.embedded_data"),
        relative_path=_as_optional_str(mapping.get("relative_path"), f"{path}.relative_path"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
        alpha_mode=_as_optional_str(mapping.get("alpha_mode"), f"{path}.alpha_mode"),
        channels=_optional_int(mapping.get("channels"), f"{path}.channels"),
        bit_depth=_optional_int(mapping.get("bit_depth"), f"{path}.bit_depth"),
        is_float=_as_optional_bool(mapping.get("is_float"), f"{path}.is_float"),
        payload_id=_as_optional_str(mapping.get("payload_id"), f"{path}.payload_id"),
        status=_as_optional_str(mapping.get("status"), f"{path}.status"),
        color_space_interop=_as_optional_str(mapping.get("color_space_interop"), f"{path}.color_space_interop"),
        generated=None if generated is None else _as_dict(generated, f"{path}.generated"),
        use_fake_user=_as_optional_bool(mapping.get("use_fake_user"), f"{path}.use_fake_user"),
    )


def bone_from_dict(data: Any, path: str) -> BoneData:
    mapping = _require_mapping(data, path)
    known = {item.name for item in fields(BoneData)}
    defaults = BoneData(bone_id="tmp", name="tmp")
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return BoneData(
        bone_id=_as_str(_require_key(mapping, "bone_id", path), f"{path}.bone_id"),
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        parent_id=_as_optional_str(mapping.get("parent_id"), f"{path}.parent_id"),
        head=_as_vec3(mapping.get("head", list(defaults.head)), f"{path}.head"),
        tail=_as_vec3(mapping.get("tail", list(defaults.tail)), f"{path}.tail"),
        roll=_as_float(mapping.get("roll", defaults.roll), f"{path}.roll"),
        matrix_local=_as_mat4(
            mapping.get("matrix_local", [list(row) for row in defaults.matrix_local]),
            f"{path}.matrix_local",
        ),
        use_connect=_as_bool(mapping.get("use_connect", False), f"{path}.use_connect"),
        use_deform=_as_bool(mapping.get("use_deform", True), f"{path}.use_deform"),
        length=_optional_float(mapping.get("length"), f"{path}.length"),
        use_inherit_rotation=_as_optional_bool(mapping.get("use_inherit_rotation"), f"{path}.use_inherit_rotation"),
        inherit_scale=_as_optional_str(mapping.get("inherit_scale"), f"{path}.inherit_scale"),
        use_local_location=_as_optional_bool(mapping.get("use_local_location"), f"{path}.use_local_location"),
        head_radius=_optional_float(mapping.get("head_radius"), f"{path}.head_radius"),
        tail_radius=_optional_float(mapping.get("tail_radius"), f"{path}.tail_radius"),
        envelope_distance=_optional_float(mapping.get("envelope_distance"), f"{path}.envelope_distance"),
        envelope_weight=_optional_float(mapping.get("envelope_weight"), f"{path}.envelope_weight"),
        settings=_optional_dict(mapping.get("settings"), f"{path}.settings"),
        bbone=_optional_dict(mapping.get("bbone"), f"{path}.bbone"),
        color=_optional_dict(mapping.get("color"), f"{path}.color"),
        custom_properties=_as_dict(mapping.get("custom_properties", {}), f"{path}.custom_properties"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
    )


def bone_collection_from_dict(data: Any, path: str) -> BoneCollectionData:
    mapping = _require_mapping(data, path)
    return BoneCollectionData(
        collection_id=_as_str(_require_key(mapping, "collection_id", path), f"{path}.collection_id"),
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        parent_id=_as_optional_str(mapping.get("parent_id"), f"{path}.parent_id"),
        index=_as_int(mapping.get("index", 0), f"{path}.index"),
        child_number=_as_int(mapping.get("child_number", 0), f"{path}.child_number"),
        bone_ids=[
            _as_str(item, f"{path}.bone_ids[{index}]")
            for index, item in enumerate(_require_list(mapping.get("bone_ids", []), f"{path}.bone_ids"))
        ],
        is_visible=_as_bool(mapping.get("is_visible", True), f"{path}.is_visible"),
        is_solo=_as_bool(mapping.get("is_solo", False), f"{path}.is_solo"),
        is_expanded=_as_bool(mapping.get("is_expanded", True), f"{path}.is_expanded"),
    )


def armature_from_dict(data: Any, path: str) -> ArmatureData:
    mapping = _require_mapping(data, path)
    known = {item.name for item in fields(ArmatureData)}
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    collections = mapping.get("collections")
    return ArmatureData(
        armature_id=_as_str(_require_key(mapping, "armature_id", path), f"{path}.armature_id"),
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        bones=[
            bone_from_dict(item, f"{path}.bones[{index}]")
            for index, item in enumerate(_require_list(mapping.get("bones", []), f"{path}.bones"))
        ],
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
        extracted=_as_optional_bool(mapping.get("extracted"), f"{path}.extracted"),
        object_ids=[
            _as_str(item, f"{path}.object_ids[{index}]")
            for index, item in enumerate(_require_list(mapping.get("object_ids", []), f"{path}.object_ids"))
        ],
        display_type=_as_optional_str(mapping.get("display_type"), f"{path}.display_type"),
        show_names=_as_optional_bool(mapping.get("show_names"), f"{path}.show_names"),
        pose_position=_as_optional_str(mapping.get("pose_position"), f"{path}.pose_position"),
        settings=_optional_dict(mapping.get("settings"), f"{path}.settings"),
        collections=None
        if collections is None
        else [
            bone_collection_from_dict(item, f"{path}.collections[{index}]")
            for index, item in enumerate(_require_list(collections, f"{path}.collections"))
        ],
        active_collection_id=_as_optional_str(mapping.get("active_collection_id"), f"{path}.active_collection_id"),
        custom_properties=_as_dict(mapping.get("custom_properties", {}), f"{path}.custom_properties"),
    )


def keyframe_from_dict(data: Any, path: str) -> KeyframeData:
    mapping = _require_mapping(data, path)
    known = {"frame", "value", "interpolation", "unsupported"}
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    interpolation = mapping.get("interpolation")
    return KeyframeData(
        frame=_as_float(_require_key(mapping, "frame", path), f"{path}.frame"),
        value=_as_float(_require_key(mapping, "value", path), f"{path}.value"),
        interpolation=None if interpolation is None else _as_str(interpolation, f"{path}.interpolation"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
    )


def animation_from_dict(data: Any, path: str) -> AnimationCurveData:
    mapping = _require_mapping(data, path)
    known = {
        "action_id",
        "target_id",
        "data_path",
        "array_index",
        "keyframes",
        "interpolation",
        "unsupported",
    }
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return AnimationCurveData(
        action_id=_as_str(_require_key(mapping, "action_id", path), f"{path}.action_id"),
        target_id=_as_str(_require_key(mapping, "target_id", path), f"{path}.target_id"),
        data_path=_as_str(_require_key(mapping, "data_path", path), f"{path}.data_path"),
        array_index=_as_int(mapping.get("array_index", 0), f"{path}.array_index"),
        keyframes=[
            keyframe_from_dict(item, f"{path}.keyframes[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("keyframes", []), f"{path}.keyframes")
            )
        ],
        interpolation=_as_str(mapping.get("interpolation", "BEZIER"), f"{path}.interpolation"),
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
    )


def _check_schema_version(version: str) -> None:
    if version != SCHEMA_VERSION:
        raise SerializationError(
            f"未対応のスキーマバージョンです: {version}",
            code="UNSUPPORTED_SCHEMA_VERSION",
        )


def scene_from_dict(data: Any, *, check_version: bool = True) -> SceneData:
    """辞書から SceneData を復元する。未知キーは unsupported に残す。"""
    mapping = _require_mapping(data, "scene")
    metadata = metadata_from_dict(mapping.get("metadata", {}))
    if check_version:
        _check_schema_version(metadata.schema_version)
    known = {
        "metadata",
        "objects",
        "meshes",
        "materials",
        "textures",
        "armatures",
        "animations",
        "diagnostics",
        "unsupported",
        "image_payloads",
    }
    unsupported = _as_dict(mapping.get("unsupported", {}), "scene.unsupported")
    return SceneData(
        metadata=metadata,
        objects=[
            object_from_dict(item, f"objects[{index}]")
            for index, item in enumerate(_require_list(mapping.get("objects", []), "objects"))
        ],
        meshes=[
            mesh_from_dict(item, f"meshes[{index}]")
            for index, item in enumerate(_require_list(mapping.get("meshes", []), "meshes"))
        ],
        materials=[
            material_from_dict(item, f"materials[{index}]")
            for index, item in enumerate(_require_list(mapping.get("materials", []), "materials"))
        ],
        textures=[
            texture_from_dict(item, f"textures[{index}]")
            for index, item in enumerate(_require_list(mapping.get("textures", []), "textures"))
        ],
        armatures=[
            armature_from_dict(item, f"armatures[{index}]")
            for index, item in enumerate(_require_list(mapping.get("armatures", []), "armatures"))
        ],
        animations=[
            animation_from_dict(item, f"animations[{index}]")
            for index, item in enumerate(_require_list(mapping.get("animations", []), "animations"))
        ],
        diagnostics=[
            diagnostic_from_dict(item, f"diagnostics[{index}]")
            for index, item in enumerate(
                _require_list(mapping.get("diagnostics", []), "diagnostics")
            )
        ],
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
        image_payloads=[
            image_payload_from_dict(item, f"image_payloads[{index}]")
            for index, item in enumerate(_require_list(mapping.get("image_payloads", []), "image_payloads"))
        ],
    )


def scene_from_json(text: str, *, check_version: bool = True) -> SceneData:
    """JSON 文字列から SceneData を復元する。"""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SerializationError(f"JSON を解析できません: {exc}", code="INVALID_JSON") from exc
    return scene_from_dict(payload, check_version=check_version)
