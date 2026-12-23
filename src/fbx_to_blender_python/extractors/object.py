"""オブジェクト情報の抽出。

名前は Blender から取得した値をそのまま保持する。未対応オブジェクトは破棄しない。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fbx_to_blender_python.extractors.helpers import datablock_key, deferred_payload, diagnostic
from fbx_to_blender_python.extractors.transform import TransformExtractor
from fbx_to_blender_python.importer import classify_object_type
from fbx_to_blender_python.schema import Diagnostic, ModifierData, ObjectData


@dataclass
class ExtractContext:
    """1 回のシーン抽出で共有する参照表。ポインタは実行中のみ使う。"""

    object_id_by_key: dict[int, str] = field(default_factory=dict)
    mesh_id_by_key: dict[int, str] = field(default_factory=dict)
    armature_id_by_key: dict[int, str] = field(default_factory=dict)
    imported_keys: set[int] = field(default_factory=set)
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def add_diagnostic(self, item: Diagnostic) -> None:
        self.diagnostics.append(item)


class ObjectExtractor:
    """Blender オブジェクトから ObjectData を取り出す。"""

    def __init__(self, transform_extractor: TransformExtractor | None = None) -> None:
        self._transform_extractor = transform_extractor or TransformExtractor()

    def extract(self, obj: Any, context: ExtractContext) -> ObjectData:
        object_key = datablock_key(obj)
        object_id = context.object_id_by_key[object_key]
        original_type = str(obj.type)
        object_type = classify_object_type(original_type)
        parent_id = _parent_id(obj, context, object_id)
        data_id = _data_id(obj, object_type, context, object_id)
        modifiers = _extract_modifiers(obj, context, object_id)
        unsupported = _object_unsupported(obj, object_type)
        _record_object_diagnostics(obj, object_id, object_type, original_type, context)

        return ObjectData(
            object_id=object_id,
            name=str(obj.name),
            object_type=object_type,
            original_type=original_type,
            parent_id=parent_id,
            data_id=data_id,
            transform=self._transform_extractor.extract(obj),
            material_slots=[],
            vertex_groups=[],
            modifiers=modifiers,
            custom_properties={},
            unsupported=unsupported,
        )


def _parent_id(obj: Any, context: ExtractContext, object_id: str) -> str | None:
    parent = getattr(obj, "parent", None)
    if parent is None:
        return None
    parent_key = datablock_key(parent)
    parent_id = context.object_id_by_key.get(parent_key)
    if parent_id is None:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "PARENT_OUTSIDE_IMPORT",
                f"オブジェクト {obj.name} の親 {parent.name} は今回の抽出対象に含まれていません。",
                object_id=object_id,
                parent_name=str(parent.name),
            )
        )
        return None
    return parent_id


def _data_id(obj: Any, object_type: str, context: ExtractContext, object_id: str) -> str | None:
    data = getattr(obj, "data", None)
    if object_type == "MESH":
        if data is None:
            context.add_diagnostic(
                diagnostic(
                    "ERROR",
                    "MISSING_MESH_DATA",
                    f"メッシュオブジェクト {obj.name} にメッシュデータがありません。",
                    object_id=object_id,
                )
            )
            return None
        return context.mesh_id_by_key[datablock_key(data)]
    if object_type == "ARMATURE":
        if data is None:
            context.add_diagnostic(
                diagnostic(
                    "ERROR",
                    "MISSING_ARMATURE_DATA",
                    f"アーマチュアオブジェクト {obj.name} にアーマチュアデータがありません。",
                    object_id=object_id,
                )
            )
            return None
        return context.armature_id_by_key[datablock_key(data)]
    return None


def _extract_modifiers(obj: Any, context: ExtractContext, object_id: str) -> list[ModifierData]:
    modifiers = []
    for modifier in getattr(obj, "modifiers", []) or []:
        modifiers.append(
            ModifierData(
                name=str(modifier.name),
                modifier_type=str(modifier.type),
                properties={},
                unsupported=deferred_payload(present=True, applied=False),
            )
        )
    if modifiers:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "MODIFIERS_NOT_APPLIED",
                f"オブジェクト {obj.name} のモディファイアは適用せず、元メッシュを抽出します。",
                object_id=object_id,
                modifier_types=[item.modifier_type for item in modifiers],
            )
        )
    return modifiers


def _object_unsupported(obj: Any, object_type: str) -> dict[str, Any]:
    vertex_groups = getattr(obj, "vertex_groups", None)
    group_count = len(vertex_groups) if vertex_groups is not None else 0
    material_slots = getattr(obj, "material_slots", None)
    slot_count = len(material_slots) if material_slots is not None else 0
    animation_data = getattr(obj, "animation_data", None)
    custom_keys = _custom_property_keys(obj)
    constraints = getattr(obj, "constraints", None)
    constraint_count = len(constraints) if constraints is not None else 0
    return {
        "materials": deferred_payload(present=slot_count > 0, slot_count=slot_count),
        "weights": deferred_payload(present=group_count > 0, group_count=group_count),
        "animation": deferred_payload(present=animation_data is not None),
        "custom_properties": deferred_payload(present=bool(custom_keys), names=custom_keys),
        "camera_light_settings": deferred_payload(
            present=object_type in {"CAMERA", "LIGHT"},
        ),
        "constraints": deferred_payload(
            present=constraint_count > 0,
            count=constraint_count,
        ),
        "drivers": deferred_payload(
            present=_driver_count(animation_data) > 0,
            count=_driver_count(animation_data),
        ),
        "delta_transform": deferred_payload(present=_has_delta_transform(obj)),
        "parent_type": _parent_type_payload(obj),
        **_empty_display_payload(obj, object_type),
    }


def _driver_count(animation_data: Any) -> int:
    drivers = getattr(animation_data, "drivers", None) if animation_data is not None else None
    try:
        return len(drivers) if drivers is not None else 0
    except TypeError:
        return 0


def _close_values(values: Any, expected: float) -> bool:
    if values is None:
        return True
    return all(abs(float(value) - expected) <= 1e-9 for value in values)


def _has_delta_transform(obj: Any) -> bool:
    """delta_location / delta_rotation / delta_scale が初期値以外かどうか。"""
    if not _close_values(getattr(obj, "delta_location", None), 0.0):
        return True
    if not _close_values(getattr(obj, "delta_rotation_euler", None), 0.0):
        return True
    if not _close_values(getattr(obj, "delta_scale", None), 1.0):
        return True
    quaternion = getattr(obj, "delta_rotation_quaternion", None)
    if quaternion is not None:
        w, x, y, z = (float(value) for value in quaternion)
        if abs(abs(w) - 1.0) > 1e-9 or not _close_values((x, y, z), 0.0):
            return True
    return False


def _parent_type_payload(obj: Any) -> dict[str, Any]:
    """親子関係の形式。OBJECT 以外（BONE、VERTEX など）は未対応として記録する。"""
    parent = getattr(obj, "parent", None)
    parent_type = str(getattr(obj, "parent_type", "OBJECT") or "OBJECT")
    parent_bone = str(getattr(obj, "parent_bone", "") or "")
    unsupported = parent is not None and parent_type != "OBJECT"
    payload = deferred_payload(present=unsupported, parent_type=parent_type)
    if parent_bone:
        payload["parent_bone"] = parent_bone
    return payload


def _empty_display_payload(obj: Any, object_type: str) -> dict[str, Any]:
    if object_type != "EMPTY":
        return {}
    display_type = getattr(obj, "empty_display_type", None)
    display_size = getattr(obj, "empty_display_size", None)
    if display_type is None or display_size is None:
        return {}
    return {
        "empty_display": {
            "status": "EXTRACTED",
            "present": True,
            "display_type": str(display_type),
            "display_size": float(display_size),
        }
    }


def _custom_property_keys(obj: Any) -> list[str]:
    keys = getattr(obj, "keys", None)
    if not callable(keys):
        return []
    ignored = {"_RNA_UI", "cycles"}
    return [str(key) for key in keys() if str(key) not in ignored]


def _record_object_diagnostics(
    obj: Any,
    object_id: str,
    object_type: str,
    original_type: str,
    context: ExtractContext,
) -> None:
    if object_type == "OTHER":
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "UNSUPPORTED_OBJECT_KEPT",
                f"未対応タイプのオブジェクトを保持しています: {obj.name} ({original_type})",
                object_id=object_id,
                original_type=original_type,
            )
        )
    if object_type in {"CAMERA", "LIGHT"}:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "CAMERA_LIGHT_DETAILS_NOT_EXTRACTED",
                f"{object_type} オブジェクト {obj.name} の詳細設定は未抽出です。",
                object_id=object_id,
                object_type=object_type,
            )
        )
    if object_type == "ARMATURE":
        bone_count = 0
        data = getattr(obj, "data", None)
        bones = getattr(data, "bones", None) if data is not None else None
        if bones is not None:
            bone_count = len(bones)
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "ARMATURE_DETAILS_NOT_EXTRACTED",
                f"アーマチュア {obj.name} のボーン詳細は未抽出です。",
                object_id=object_id,
                bone_count=bone_count,
            )
        )
    vertex_groups = getattr(obj, "vertex_groups", None)
    group_count = len(vertex_groups) if vertex_groups is not None else 0
    if group_count:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "WEIGHTS_NOT_EXTRACTED",
                f"オブジェクト {obj.name} の頂点グループとウェイトは未抽出です。",
                object_id=object_id,
                group_count=group_count,
            )
        )
    if getattr(obj, "animation_data", None) is not None:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "ANIMATION_NOT_EXTRACTED",
                f"オブジェクト {obj.name} のアニメーションは未抽出です。",
                object_id=object_id,
            )
        )
    material_slots = getattr(obj, "material_slots", None)
    slot_count = len(material_slots) if material_slots is not None else 0
    if slot_count:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "MATERIALS_NOT_EXTRACTED",
                f"オブジェクト {obj.name} のマテリアルは未抽出です。",
                object_id=object_id,
                slot_count=slot_count,
            )
        )


def extract_object(obj: Any, context: ExtractContext) -> ObjectData:
    return ObjectExtractor().extract(obj, context)
