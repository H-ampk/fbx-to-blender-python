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
    BoneData,
    ColorAttributeData,
    Diagnostic,
    KeyframeData,
    MaterialData,
    MeshData,
    Metadata,
    ModifierData,
    NormalData,
    ObjectData,
    SceneData,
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
    known = {"name", "modifier_type", "properties", "unsupported"}
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return ModifierData(
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        modifier_type=_as_str(_require_key(mapping, "modifier_type", path), f"{path}.modifier_type"),
        properties=_as_dict(mapping.get("properties", {}), f"{path}.properties"),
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
    )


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
    )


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
    }
    node_tree = mapping.get("node_tree")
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
    }
    width = mapping.get("width")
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
    )


def bone_from_dict(data: Any, path: str) -> BoneData:
    mapping = _require_mapping(data, path)
    defaults = BoneData(bone_id="tmp", name="tmp")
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
    )


def armature_from_dict(data: Any, path: str) -> ArmatureData:
    mapping = _require_mapping(data, path)
    known = {"armature_id", "name", "bones", "unsupported"}
    unsupported = _as_dict(mapping.get("unsupported", {}), f"{path}.unsupported")
    return ArmatureData(
        armature_id=_as_str(_require_key(mapping, "armature_id", path), f"{path}.armature_id"),
        name=_as_str(_require_key(mapping, "name", path), f"{path}.name"),
        bones=[
            bone_from_dict(item, f"{path}.bones[{index}]")
            for index, item in enumerate(_require_list(mapping.get("bones", []), f"{path}.bones"))
        ],
        unsupported=_merge_unsupported(unsupported, _unknown_fields(mapping, known)),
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
    )


def scene_from_json(text: str, *, check_version: bool = True) -> SceneData:
    """JSON 文字列から SceneData を復元する。"""
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SerializationError(f"JSON を解析できません: {exc}", code="INVALID_JSON") from exc
    return scene_from_dict(payload, check_version=check_version)
