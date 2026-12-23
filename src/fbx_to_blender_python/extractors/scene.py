"""インポート結果から SceneData を組み立てる。

識別子は安定ソート後に make_id() で振る。共有メッシュは Blender データブロックの
同一性で判定し、ポインタ値は JSON に保存しない。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.helpers import (
    DEFERRED_FEATURES,
    armature_sort_key,
    assign_ids,
    datablock_key,
    deferred_payload,
    diagnostic,
    mesh_sort_key,
    object_sort_key,
)
from fbx_to_blender_python.extractors.armature import ArmatureExtractor
from fbx_to_blender_python.extractors.helpers import extracted_payload
from fbx_to_blender_python.extractors.material import MaterialExtractor, check_attribute_references
from fbx_to_blender_python.extractors.mesh import MeshExtractor
from fbx_to_blender_python.extractors.object import ExtractContext, ObjectExtractor
from fbx_to_blender_python.extractors.weight import WeightExtractor
from fbx_to_blender_python.importer import ImportResult, classify_object_type
from fbx_to_blender_python.schema import ArmatureData, MeshData, Metadata, ObjectData, SceneData


class SceneExtractionError(Exception):
    """抽出処理の失敗。"""

    def __init__(self, message: str, *, code: str) -> None:
        super().__init__(message)
        self.code = code


class SceneExtractor:
    """ImportResult から SceneData を作る。"""

    def __init__(
        self,
        *,
        object_extractor: ObjectExtractor | None = None,
        mesh_extractor: MeshExtractor | None = None,
    ) -> None:
        self._object_extractor = object_extractor or ObjectExtractor()
        self._mesh_extractor = mesh_extractor or MeshExtractor()

    def extract(self, import_result: ImportResult) -> SceneData:
        objects = list(import_result.blender_objects)
        if not objects:
            raise SceneExtractionError(
                "抽出対象の Blender オブジェクトがありません。",
                code="EMPTY_OBJECTS",
            )
        _update_view_layer()
        return self.extract_objects(
            objects,
            blender_version=_blender_version(),
            source_format="FBX",
        )

    def extract_objects(
        self,
        objects: list[Any],
        *,
        blender_version: str | None = None,
        source_format: str = "FBX",
    ) -> SceneData:
        """Blender 上で直接生成したオブジェクト列からも抽出できる入口。"""
        indexed = _index_objects(objects)
        sorted_objects = [item[1] for item in indexed]
        object_ids = assign_ids("object", len(sorted_objects))
        object_id_by_key = {
            datablock_key(obj): object_id
            for obj, object_id in zip(sorted_objects, object_ids)
        }

        mesh_entries = _collect_mesh_entries(indexed)
        mesh_ids = assign_ids("mesh", len(mesh_entries))
        mesh_id_by_key = {
            datablock_key(mesh): mesh_id
            for (_, mesh), mesh_id in zip(mesh_entries, mesh_ids)
        }

        armature_entries = _collect_armature_entries(indexed)
        armature_ids = assign_ids("armature", len(armature_entries))
        armature_id_by_key = {
            datablock_key(armature): armature_id
            for (_, armature), armature_id in zip(armature_entries, armature_ids)
        }

        context = ExtractContext(
            object_id_by_key=object_id_by_key,
            mesh_id_by_key=mesh_id_by_key,
            armature_id_by_key=armature_id_by_key,
            imported_keys=set(object_id_by_key),
        )
        context.add_diagnostic(
            diagnostic(
                "WARNING",
                "DEFERRED_FEATURES_NOT_EXTRACTED",
                "シェイプキー、"
                "アニメーション、カメラ・ライト詳細は今回の抽出対象外です。",
                features=list(DEFERRED_FEATURES),
            )
        )

        meshes = [
            self._extract_mesh(mesh, mesh_id, context)
            for (_, mesh), mesh_id in zip(mesh_entries, mesh_ids)
        ]
        users: dict[str, list[str]] = {armature_id: [] for armature_id in armature_ids}
        for obj in sorted_objects:
            if classify_object_type(str(obj.type)) != "ARMATURE" or getattr(obj, "data", None) is None:
                continue
            users[armature_id_by_key[datablock_key(obj.data)]].append(object_id_by_key[datablock_key(obj)])
        armature_extractor = ArmatureExtractor()
        armatures: list[ArmatureData] = []
        for (_, armature), armature_id in zip(armature_entries, armature_ids):
            armatures.append(armature_extractor.extract(armature, armature_id, users[armature_id]))
        for item in armature_extractor.diagnostics:
            context.add_diagnostic(item)
        context.bone_ids_by_armature = armature_extractor.bone_ids_by_armature
        context.extracted_armatures = {item.armature_id for item in armatures if item.extracted}
        extracted_objects = [
            self._object_extractor.extract(obj, context) for obj in sorted_objects
        ]
        mesh_data_by_id = {mesh.mesh_id: mesh for mesh in meshes}
        weight_extractor = WeightExtractor()
        for blender_obj, obj_data in zip(sorted_objects, extracted_objects):
            weight_extractor.extract(blender_obj, obj_data, mesh_data_by_id.get(obj_data.data_id or ""), context)
        material_extractor = MaterialExtractor(source_format=source_format)
        blender_meshes = [mesh for _, mesh in mesh_entries]
        material_extractor.collect(blender_meshes, sorted_objects, object_id_by_key)
        for item in material_extractor.diagnostics:
            context.add_diagnostic(item)
        usages: dict[str, list[tuple[str, set[str], set[str]]]] = {}
        for (_, blender_mesh), mesh_data in zip(mesh_entries, meshes):
            slots = material_extractor.mesh_slots(blender_mesh)
            mesh_data.material_slots = slots
            mesh_data.unsupported["materials"] = extracted_payload(present=bool(slots), count=len(slots))
            uv_names = {layer.name for layer in mesh_data.uv_layers}
            color_names = {attribute.name for attribute in mesh_data.color_attributes}
            for slot in slots:
                if slot.material_id is not None:
                    usages.setdefault(slot.material_id, []).append((mesh_data.mesh_id, uv_names, color_names))
        for blender_obj, obj_data in zip(sorted_objects, extracted_objects):
            if obj_data.object_type != "MESH" or obj_data.data_id is None:
                continue
            bindings = material_extractor.object_slots(blender_obj)
            obj_data.material_slot_bindings = bindings
            obj_data.unsupported["materials"] = extracted_payload(present=bool(bindings), slot_count=len(bindings))
            mesh_data = mesh_data_by_id.get(obj_data.data_id)
            if mesh_data is None:
                continue
            uv_names = {layer.name for layer in mesh_data.uv_layers}
            color_names = {attribute.name for attribute in mesh_data.color_attributes}
            for slot in bindings:
                if slot.link == "OBJECT" and slot.material_id is not None:
                    usages.setdefault(slot.material_id, []).append((mesh_data.mesh_id, uv_names, color_names))
        for item in check_attribute_references(material_extractor.materials, usages):
            context.add_diagnostic(item)
        return SceneData(
            metadata=Metadata(
                generator_version=_generator_version(),
                blender_version=blender_version,
                source_format=source_format,
            ),
            objects=extracted_objects,
            meshes=meshes,
            materials=material_extractor.materials,
            textures=material_extractor.textures,
            armatures=armatures,
            diagnostics=list(context.diagnostics),
            image_payloads=material_extractor.payloads,
            unsupported={
                "deferred_features": deferred_payload(
                    present=True,
                    features=list(DEFERRED_FEATURES),
                )
            },
        )

    def _extract_mesh(self, mesh: Any, mesh_id: str, context: ExtractContext) -> MeshData:
        mesh_data = self._mesh_extractor.extract(mesh, mesh_id)
        for item in getattr(self._mesh_extractor, "diagnostics", []):
            context.add_diagnostic(item)
        unsupported = mesh_data.unsupported
        for feature, code, message in (
            ("uv_layers", "UV_NOT_EXTRACTED", f"メッシュ {mesh_data.name} の UV は未抽出です。"),
            ("color_attributes", "COLOR_ATTRIBUTES_NOT_EXTRACTED", f"メッシュ {mesh_data.name} の頂点カラーは未抽出です。"),
            ("shape_keys", "SHAPE_KEYS_NOT_EXTRACTED", f"メッシュ {mesh_data.name} のシェイプキーは未抽出です。"),
            ("custom_normals", "CUSTOM_NORMALS_NOT_EXTRACTED", f"メッシュ {mesh_data.name} のカスタム法線は未抽出です。"),
        ):
            payload = unsupported.get(feature, {})
            if isinstance(payload, dict) and payload.get("present") and payload.get("status") != "EXTRACTED":
                context.add_diagnostic(
                    diagnostic(
                        "WARNING",
                        code,
                        message,
                        mesh_id=mesh_id,
                        mesh_name=mesh_data.name,
                    )
                )
        return mesh_data


def extract_scene(import_result: ImportResult) -> SceneData:
    return SceneExtractor().extract(import_result)


def _index_objects(objects: list[Any]) -> list[tuple[tuple[str, str, str, int], Any]]:
    occurrence_counts: dict[tuple[str, str, str], int] = {}
    indexed: list[tuple[tuple[str, str, str, int], Any]] = []
    for obj in objects:
        category = classify_object_type(str(obj.type))
        parent = getattr(obj, "parent", None)
        parent_name = str(parent.name) if parent is not None else ""
        group = (category, str(obj.name), parent_name)
        occurrence = occurrence_counts.get(group, 0)
        occurrence_counts[group] = occurrence + 1
        key = object_sort_key(
            category=category,
            name=str(obj.name),
            parent_name=parent_name,
            occurrence=occurrence,
        )
        indexed.append((key, obj))
    indexed.sort(key=lambda item: item[0])
    return indexed


def _collect_mesh_entries(
    indexed_objects: list[tuple[tuple[str, str, str, int], Any]],
) -> list[tuple[tuple[str, tuple[str, str, str, int], int], Any]]:
    first_user: dict[int, tuple[tuple[str, str, str, int], Any]] = {}
    occurrence_counts: dict[str, int] = {}
    for object_key, obj in indexed_objects:
        if classify_object_type(str(obj.type)) != "MESH":
            continue
        data = getattr(obj, "data", None)
        if data is None:
            continue
        key = datablock_key(data)
        if key not in first_user:
            first_user[key] = (object_key, data)

    entries: list[tuple[tuple[str, tuple[str, str, str, int], int], Any]] = []
    for object_key, mesh in first_user.values():
        name = str(mesh.name)
        occurrence = occurrence_counts.get(name, 0)
        occurrence_counts[name] = occurrence + 1
        entries.append(
            (
                mesh_sort_key(name=name, first_user_key=object_key, occurrence=occurrence),
                mesh,
            )
        )
    entries.sort(key=lambda item: item[0])
    return entries


def _collect_armature_entries(
    indexed_objects: list[tuple[tuple[str, str, str, int], Any]],
) -> list[tuple[tuple[str, tuple[str, str, str, int], int], Any]]:
    first_user: dict[int, tuple[tuple[str, str, str, int], Any]] = {}
    occurrence_counts: dict[str, int] = {}
    for object_key, obj in indexed_objects:
        if classify_object_type(str(obj.type)) != "ARMATURE":
            continue
        data = getattr(obj, "data", None)
        if data is None:
            continue
        key = datablock_key(data)
        if key not in first_user:
            first_user[key] = (object_key, data)

    entries: list[tuple[tuple[str, tuple[str, str, str, int], int], Any]] = []
    for object_key, armature in first_user.values():
        name = str(armature.name)
        occurrence = occurrence_counts.get(name, 0)
        occurrence_counts[name] = occurrence + 1
        entries.append(
            (
                armature_sort_key(name=name, first_user_key=object_key, occurrence=occurrence),
                armature,
            )
        )
    entries.sort(key=lambda item: item[0])
    return entries


def _update_view_layer() -> None:
    try:
        import bpy
    except ImportError:
        return
    bpy.context.view_layer.update()


def _blender_version() -> str | None:
    try:
        import bpy
    except ImportError:
        return None
    return str(bpy.app.version_string)


def _generator_version() -> str:
    from fbx_to_blender_python import __version__

    return __version__
