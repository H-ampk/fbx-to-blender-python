"""アーマチュアデータブロックの抽出。

データブロック単位で 1 回だけ抽出し、共有するオブジェクトは object_ids に並べる。
Pose Bone はオブジェクト単位のため pose_bone.py で抽出する。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.bone import extract_bone, extract_custom_properties
from fbx_to_blender_python.extractors.helpers import deferred_payload, diagnostic, extracted_payload
from fbx_to_blender_python.schema import ArmatureData, BoneCollectionData, BoneData, Diagnostic, make_id

ARMATURE_SETTING_FIELDS = (
    "show_axes",
    "axes_position",
    "relation_line_position",
    "use_mirror_x",
    "show_bone_custom_shapes",
    "show_bone_colors",
    "use_fake_user",
)


def _setting(value: Any) -> Any:
    if isinstance(value, bool):
        return bool(value)
    if isinstance(value, (int, float)):
        return float(value)
    return str(value)


class ArmatureExtractor:
    """Blender の Armature データブロックから ArmatureData を取り出す。"""

    def __init__(self) -> None:
        self.diagnostics: list[Diagnostic] = []
        self._next_bone = 0
        self._next_collection = 0
        self.bone_ids_by_armature: dict[str, dict[str, str]] = {}

    def extract(self, armature: Any, armature_id: str, object_ids: list[str]) -> ArmatureData:
        bones_source = getattr(armature, "bones", None)
        if getattr(armature, "is_editmode", False):
            self.diagnostics.append(
                diagnostic(
                    "WARNING",
                    "ARMATURE_IN_EDIT_MODE",
                    f"アーマチュア {armature.name} は Edit Mode のため、EditBone からレスト状態を抽出します。",
                    armature_id=armature_id,
                )
            )
            bones_source = getattr(armature, "edit_bones", bones_source)
        source_bones = list(bones_source) if bones_source is not None else []
        if source_bones and not hasattr(source_bones[0], "matrix_local") and not hasattr(source_bones[0], "matrix"):
            # 詳細を持たない代替データ。従来どおり未抽出として残す。
            return ArmatureData(
                armature_id=armature_id,
                name=str(armature.name),
                bones=[],
                unsupported={
                    "bones": deferred_payload(
                        present=True,
                        bone_count=len(source_bones),
                        names=[str(bone.name) for bone in source_bones],
                    )
                },
                extracted=False,
                object_ids=list(object_ids),
            )

        bone_ids_by_name: dict[str, str] = {}
        for bone in source_bones:
            bone_ids_by_name[str(bone.name)] = make_id("bone", self._next_bone)
            self._next_bone += 1
        self.bone_ids_by_armature[armature_id] = bone_ids_by_name

        bones: list[BoneData] = []
        skipped_props: dict[str, list[str]] = {}
        for bone in source_bones:
            name = str(bone.name)
            parent = getattr(bone, "parent", None)
            parent_id = bone_ids_by_name.get(str(parent.name)) if parent is not None else None
            if not hasattr(bone, "matrix_local"):
                bone = _EditBoneView(bone)
            data, skipped = extract_bone(bone, bone_ids_by_name[name], parent_id, bone_ids_by_name)
            bones.append(data)
            if skipped:
                skipped_props[data.bone_id] = skipped
        if skipped_props:
            self.diagnostics.append(
                diagnostic(
                    "WARNING",
                    "BONE_CUSTOM_PROPERTY_UNSUPPORTED",
                    f"アーマチュア {armature.name} のボーンに、安全にシリアライズできないカスタムプロパティがあります。",
                    armature_id=armature_id,
                    bones=skipped_props,
                )
            )

        collections, active_id = self._collections(armature, bone_ids_by_name)
        custom, skipped = extract_custom_properties(armature)
        unsupported: dict[str, Any] = {
            "bones": extracted_payload(present=bool(bones), bone_count=len(bones)),
        }
        if skipped:
            unsupported["custom_properties"] = {"status": "UNSUPPORTED", "present": True, "names": skipped}
            self.diagnostics.append(
                diagnostic(
                    "WARNING",
                    "BONE_CUSTOM_PROPERTY_UNSUPPORTED",
                    f"アーマチュア {armature.name} に、安全にシリアライズできないカスタムプロパティがあります。",
                    armature_id=armature_id,
                    names=skipped,
                )
            )
        animation = getattr(armature, "animation_data", None)
        if animation is not None:
            unsupported["animation"] = deferred_payload(present=True)
            self.diagnostics.append(
                diagnostic(
                    "WARNING",
                    "ANIMATION_NOT_EXTRACTED",
                    f"アーマチュアデータ {armature.name} のアニメーションは未抽出です。",
                    armature_id=armature_id,
                )
            )
        settings = {
            name: _setting(getattr(armature, name))
            for name in ARMATURE_SETTING_FIELDS
            if hasattr(armature, name)
        }
        return ArmatureData(
            armature_id=armature_id,
            name=str(armature.name),
            bones=bones,
            unsupported=unsupported,
            extracted=True,
            object_ids=list(object_ids),
            display_type=str(armature.display_type) if hasattr(armature, "display_type") else None,
            show_names=bool(armature.show_names) if hasattr(armature, "show_names") else None,
            pose_position=str(armature.pose_position) if hasattr(armature, "pose_position") else None,
            settings=settings,
            collections=collections,
            active_collection_id=active_id,
            custom_properties=custom,
        )

    def _collections(
        self,
        armature: Any,
        bone_ids_by_name: dict[str, str],
    ) -> tuple[list[BoneCollectionData] | None, str | None]:
        source = getattr(armature, "collections_all", None)
        if source is None:
            source = getattr(armature, "collections", None)
        if source is None:
            return None, None
        items = list(source)
        ids_by_name: dict[str, str] = {}
        for item in items:
            ids_by_name[str(item.name)] = make_id("bcol", self._next_collection)
            self._next_collection += 1
        result: list[BoneCollectionData] = []
        for position, item in enumerate(items):
            parent = getattr(item, "parent", None)
            members = [
                bone_ids_by_name[str(bone.name)]
                for bone in (getattr(item, "bones", None) or [])
                if str(bone.name) in bone_ids_by_name
            ]
            result.append(
                BoneCollectionData(
                    collection_id=ids_by_name[str(item.name)],
                    name=str(item.name),
                    parent_id=ids_by_name.get(str(parent.name)) if parent is not None else None,
                    index=int(getattr(item, "index", position)),
                    child_number=int(getattr(item, "child_number", position)),
                    bone_ids=members,
                    is_visible=bool(getattr(item, "is_visible", True)),
                    is_solo=bool(getattr(item, "is_solo", False)),
                    is_expanded=bool(getattr(item, "is_expanded", True)),
                )
            )
        roots = getattr(armature, "collections", None)
        active = getattr(roots, "active", None) if roots is not None else None
        active_id = ids_by_name.get(str(active.name)) if active is not None else None
        return result, active_id


class _EditBoneView:
    """EditBone を Bone と同じ名前で読めるようにする。"""

    def __init__(self, edit_bone: Any) -> None:
        self._bone = edit_bone
        self.head_local = edit_bone.head
        self.tail_local = edit_bone.tail
        self.matrix_local = edit_bone.matrix

    def __getattr__(self, name: str) -> Any:
        return getattr(self._bone, name)

    def __getitem__(self, key: str) -> Any:
        return self._bone[key]


def extract_armature(armature: Any, armature_id: str, object_ids: list[str] | None = None) -> ArmatureData:
    """互換用の関数形式。"""
    return ArmatureExtractor().extract(armature, armature_id, list(object_ids or []))
