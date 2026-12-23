"""オブジェクト情報の抽出。

名前は Blender から取得した値をそのまま保持する。未対応オブジェクトは破棄しない。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from fbx_to_blender_python.extractors.bone import extract_custom_properties
from fbx_to_blender_python.extractors.helpers import datablock_key, deferred_payload, diagnostic, extracted_payload
from fbx_to_blender_python.extractors.pose_bone import extract_pose_bones
from fbx_to_blender_python.extractors.transform import TransformExtractor
from fbx_to_blender_python.importer import classify_object_type
from fbx_to_blender_python.schema import (
    ArmatureModifierData,
    BoneParentReference,
    Diagnostic,
    ModifierData,
    ObjectData,
    SkinningGroupReference,
    SkinningReference,
)


@dataclass
class ExtractContext:
    """1 回のシーン抽出で共有する参照表。ポインタは実行中のみ使う。"""

    object_id_by_key: dict[int, str] = field(default_factory=dict)
    mesh_id_by_key: dict[int, str] = field(default_factory=dict)
    armature_id_by_key: dict[int, str] = field(default_factory=dict)
    imported_keys: set[int] = field(default_factory=set)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    # armature_id -> ボーン名 -> bone_id
    bone_ids_by_armature: dict[str, dict[str, str]] = field(default_factory=dict)
    # 詳細を抽出済みのアーマチュア ID
    extracted_armatures: set[str] = field(default_factory=set)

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
        _record_object_diagnostics(obj, object_id, object_type, original_type, context, data_id)

        bone_parent = _bone_parent(obj, context, object_id, parent_id)
        if bone_parent is not None:
            payload = unsupported.get("parent_type", {})
            if bone_parent.parent_bone_id is not None:
                payload["status"] = "EXTRACTED"
                payload["parent_bone_id"] = bone_parent.parent_bone_id
            unsupported["parent_type"] = payload

        pose_bones = None
        armature_object = None
        custom_properties: dict[str, Any] = {}
        if object_type == "ARMATURE" and data_id in context.extracted_armatures:
            bone_ids = context.bone_ids_by_armature.get(data_id, {})
            pose_bones = extract_pose_bones(obj, bone_ids)
            armature_object = _armature_object_settings(obj)
            custom_properties, skipped = extract_custom_properties(obj)
            if skipped:
                unsupported["custom_properties"] = deferred_payload(present=True, names=skipped)
            else:
                unsupported["custom_properties"] = extracted_payload(
                    present=bool(custom_properties),
                    names=list(custom_properties),
                )
            _record_pose_diagnostics(obj, object_id, pose_bones or [], context)

        skinning = _skinning_references(obj, context, object_id, modifiers, bone_parent)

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
            custom_properties=custom_properties,
            unsupported=unsupported,
            bone_parent=bone_parent,
            pose_bones=pose_bones,
            armature_object=armature_object,
            skinning_references=skinning,
        )


def _armature_object_settings(obj: Any) -> dict[str, Any]:
    settings: dict[str, Any] = {}
    if hasattr(obj, "show_in_front"):
        settings["show_in_front"] = bool(obj.show_in_front)
    pose = getattr(obj, "pose", None)
    if pose is not None:
        for name in ("ik_solver", "use_mirror_x", "use_mirror_relative", "use_auto_ik"):
            if hasattr(pose, name):
                value = getattr(pose, name)
                settings[name] = bool(value) if isinstance(value, bool) else str(value)
    return settings


def _record_pose_diagnostics(obj: Any, object_id: str, pose_bones: list[Any], context: ExtractContext) -> None:
    constraints = [pose.bone_id for pose in pose_bones if "constraints" in pose.unsupported]
    drivers = [pose.bone_id for pose in pose_bones if "drivers" in pose.unsupported]
    shapes = [pose.bone_id for pose in pose_bones if "custom_shape" in pose.unsupported]
    props = [pose.bone_id for pose in pose_bones if "custom_properties" in pose.unsupported]
    if constraints:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "BONE_CONSTRAINT_UNSUPPORTED",
                f"アーマチュア {obj.name} の Pose Bone コンストレイントは未対応です。",
                object_id=object_id,
                bone_ids=constraints,
            )
        )
    if drivers:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "BONE_DRIVER_UNSUPPORTED",
                f"アーマチュア {obj.name} の Pose Bone ドライバは未対応です。式は評価しません。",
                object_id=object_id,
                bone_ids=drivers,
            )
        )
    if shapes:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "BONE_CUSTOM_SHAPE_UNSUPPORTED",
                f"アーマチュア {obj.name} の Pose Bone カスタムシェイプは未対応です。",
                object_id=object_id,
                bone_ids=shapes,
            )
        )
    if props:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "BONE_CUSTOM_PROPERTY_UNSUPPORTED",
                f"アーマチュア {obj.name} の Pose Bone に、安全にシリアライズできないカスタムプロパティがあります。",
                object_id=object_id,
                bone_ids=props,
            )
        )
    if constraints or drivers:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "POSE_BONE_PARTIAL_RECONSTRUCTION",
                f"アーマチュア {obj.name} の Pose Bone はローカルチャンネルだけを復元します。"
                "コンストレイントやドライバによる評価結果は焼き込みません。",
                object_id=object_id,
            )
        )


def _armature_of_object(obj: Any, context: ExtractContext) -> tuple[str | None, str | None]:
    """アーマチュアオブジェクトの (object_id, armature_id)。"""
    if obj is None or str(getattr(obj, "type", "")) != "ARMATURE":
        return None, None
    object_id = context.object_id_by_key.get(datablock_key(obj))
    data = getattr(obj, "data", None)
    armature_id = context.armature_id_by_key.get(datablock_key(data)) if data is not None else None
    return object_id, armature_id


def _bone_parent(obj: Any, context: ExtractContext, object_id: str, parent_id: str | None) -> BoneParentReference | None:
    parent = getattr(obj, "parent", None)
    parent_type = str(getattr(obj, "parent_type", "OBJECT") or "OBJECT")
    if parent is None or parent_id is None or parent_type not in {"BONE", "BONE_RELATIVE"}:
        return None
    _parent_object, armature_id = _armature_of_object(parent, context)
    parent_bone = str(getattr(obj, "parent_bone", "") or "")
    bone_id = None
    if armature_id is not None:
        bone_id = context.bone_ids_by_armature.get(armature_id, {}).get(parent_bone)
    factor = getattr(obj, "parent_bone_head_tail_factor", None)
    if factor is None:
        factor = 0.0 if parent_type == "BONE_RELATIVE" else 1.0
    if bone_id is None:
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "BONE_PARENTING_NOT_RESTORED",
                f"オブジェクト {obj.name} の親ボーン {parent_bone!r} を特定できません。",
                object_id=object_id,
                parent_bone=parent_bone,
            )
        )
    return BoneParentReference(
        parent_object_id=parent_id,
        parent_bone_id=bone_id,
        parent_type=parent_type,
        parent_bone_name=parent_bone,
        head_tail_factor=float(factor),
    )


def _skinning_references(
    obj: Any,
    context: ExtractContext,
    object_id: str,
    modifiers: list[ModifierData],
    bone_parent: BoneParentReference | None,
) -> list[SkinningReference] | None:
    """Issue #11 用に、頂点グループ名とボーンの対応だけを記録する。"""
    targets: list[tuple[str, str | None, str | None, str | None]] = []
    for modifier in modifiers:
        detail = modifier.armature
        if detail is not None and detail.armature_object_id is not None:
            targets.append(("MODIFIER", detail.armature_object_id, detail.armature_id, modifier.name))
    parent = getattr(obj, "parent", None)
    if parent is not None and str(getattr(parent, "type", "")) == "ARMATURE":
        parent_object_id, armature_id = _armature_of_object(parent, context)
        if parent_object_id is not None and all(item[1] != parent_object_id for item in targets):
            relation = "BONE_PARENT" if bone_parent is not None else "OBJECT_PARENT"
            targets.append((relation, parent_object_id, armature_id, None))
    groups = list(getattr(obj, "vertex_groups", None) or [])
    if not targets:
        return None
    result: list[SkinningReference] = []
    for relation, armature_object_id, armature_id, modifier_name in targets:
        bone_ids = context.bone_ids_by_armature.get(armature_id or "", {})
        references = []
        for index, group in enumerate(groups):
            name = str(getattr(group, "name", ""))
            bone_id = bone_ids.get(name)
            references.append(
                SkinningGroupReference(
                    index=int(getattr(group, "index", index)),
                    group_name=name,
                    bone_id=bone_id,
                    bone_name=name if bone_id is not None else None,
                    lock_weight=bool(getattr(group, "lock_weight", False)),
                )
            )
        result.append(
            SkinningReference(
                armature_object_id=armature_object_id,
                armature_id=armature_id,
                modifier_name=modifier_name,
                relation=relation,
                vertex_groups=references,
                weights_extracted=False,
            )
        )
    return result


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
    for index, modifier in enumerate(getattr(obj, "modifiers", []) or []):
        modifier_type = str(modifier.type)
        if modifier_type == "ARMATURE":
            modifiers.append(_armature_modifier(modifier, index, obj, context, object_id))
            continue
        modifiers.append(
            ModifierData(
                name=str(modifier.name),
                modifier_type=modifier_type,
                properties={"index": index},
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


def _armature_modifier(modifier: Any, index: int, obj: Any, context: ExtractContext, object_id: str) -> ModifierData:
    target = getattr(modifier, "object", None)
    armature_object_id, armature_id = _armature_of_object(target, context)
    unsupported = extracted_payload(present=True, applied=False)
    if target is not None and armature_object_id is None:
        unsupported["target_outside_import"] = str(getattr(target, "name", ""))
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "ARMATURE_MODIFIER_NOT_RESTORED",
                f"オブジェクト {obj.name} の Armature Modifier {modifier.name} の対象アーマチュアは抽出対象外です。",
                object_id=object_id,
                modifier_name=str(modifier.name),
            )
        )

    def flag(name: str, default: bool) -> bool:
        return bool(getattr(modifier, name, default))

    detail = ArmatureModifierData(
        index=index,
        armature_object_id=armature_object_id,
        armature_id=armature_id,
        vertex_group=str(getattr(modifier, "vertex_group", "") or ""),
        invert_vertex_group=flag("invert_vertex_group", False),
        use_vertex_groups=flag("use_vertex_groups", True),
        use_bone_envelopes=flag("use_bone_envelopes", False),
        use_deform_preserve_volume=flag("use_deform_preserve_volume", False),
        use_multi_modifier=flag("use_multi_modifier", False),
        show_viewport=flag("show_viewport", True),
        show_render=flag("show_render", True),
        show_in_editmode=flag("show_in_editmode", True),
        show_on_cage=flag("show_on_cage", False),
        show_expanded=flag("show_expanded", True),
        is_active=flag("is_active", False),
        use_pin_to_last=flag("use_pin_to_last", False),
        use_apply_on_spline=flag("use_apply_on_spline", False),
    )
    properties: dict[str, Any] = {"index": index}
    if armature_object_id is not None:
        properties["object_id"] = armature_object_id
    return ModifierData(
        name=str(modifier.name),
        modifier_type="ARMATURE",
        properties=properties,
        unsupported=unsupported,
        armature=detail,
    )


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
    data_id: str | None = None,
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
    if object_type == "ARMATURE" and data_id not in context.extracted_armatures:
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
    # メッシュのウェイトは WeightExtractor が抽出する。
    if group_count and object_type != "MESH":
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


def extract_object(obj: Any, context: ExtractContext) -> ObjectData:
    return ObjectExtractor().extract(obj, context)
