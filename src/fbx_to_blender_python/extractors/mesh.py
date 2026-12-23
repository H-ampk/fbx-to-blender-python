"""メッシュ形状と表面情報の抽出。

評価済みメッシュではなく、データブロック上の元メッシュを読む。
UV、法線、カラー属性は専用の抽出処理で読む。マテリアルとシェイプキーは未抽出として記録する。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.color_attribute import ColorAttributeExtractor
from fbx_to_blender_python.extractors.helpers import deferred_payload, extracted_payload, vec3_from
from fbx_to_blender_python.extractors.normal import NormalExtractor
from fbx_to_blender_python.extractors.uv import UVExtractor
from fbx_to_blender_python.schema import Diagnostic, MeshData


class MeshExtractor:
    """Blender メッシュから MeshData を取り出す。"""

    def __init__(self) -> None:
        self.diagnostics: list[Diagnostic] = []

    def extract(self, mesh: Any, mesh_id: str) -> MeshData:
        self.diagnostics = []
        vertices = [vec3_from(vertex.co) for vertex in mesh.vertices]
        edges = [tuple(int(index) for index in edge.vertices) for edge in mesh.edges]
        faces = [list(int(index) for index in polygon.vertices) for polygon in mesh.polygons]
        smooth_flags = [bool(polygon.use_smooth) for polygon in mesh.polygons]
        material_indices = [int(getattr(polygon, "material_index", 0)) for polygon in mesh.polygons]

        uv_extractor = UVExtractor()
        uv_layers = uv_extractor.extract(mesh, mesh_id)
        seam_edges = uv_extractor.extract_seams(mesh)
        normal_extractor = NormalExtractor()
        normals = normal_extractor.extract(mesh, mesh_id)
        sharp_edges = normal_extractor.extract_sharp_edges(mesh)
        color_extractor = ColorAttributeExtractor()
        color_attributes = color_extractor.extract(mesh, mesh_id)
        self.diagnostics.extend(uv_extractor.diagnostics)
        self.diagnostics.extend(normal_extractor.diagnostics)
        self.diagnostics.extend(color_extractor.diagnostics)

        return MeshData(
            mesh_id=mesh_id,
            name=str(mesh.name),
            vertices=vertices,
            edges=[(edge[0], edge[1]) for edge in edges],
            faces=faces,
            material_indices=material_indices,
            smooth_flags=smooth_flags,
            uv_layers=uv_layers,
            normals=normals,
            color_attributes=color_attributes,
            shape_keys=[],
            unsupported=_mesh_unsupported(mesh, uv_layers, normals, color_attributes, self.diagnostics),
            sharp_edges=sharp_edges,
            seam_edges=seam_edges,
        )


def _layer_names(layers: Any) -> list[str]:
    if not layers:
        return []
    names: list[str] = []
    for layer in layers:
        names.append(str(getattr(layer, "name", "")))
    return names


def _mesh_unsupported(mesh: Any, uv_layers, normals, color_attributes, diagnostics) -> dict[str, Any]:
    uv_names = _layer_names(getattr(mesh, "uv_layers", None))
    color_names = _layer_names(getattr(mesh, "color_attributes", None))
    shape_keys = getattr(mesh, "shape_keys", None)
    shape_key_blocks = []
    if shape_keys is not None:
        shape_key_blocks = _layer_names(getattr(shape_keys, "key_blocks", None))
    materials = getattr(mesh, "materials", None)
    material_count = len(materials) if materials is not None else 0
    codes = {item.code for item in diagnostics}
    uv_payload = extracted_payload(present=bool(uv_names), count=len(uv_names), names=uv_names)
    if "UV_NOT_EXTRACTED" in codes:
        uv_payload = deferred_payload(present=bool(uv_names), count=len(uv_names), names=uv_names)
    color_payload = extracted_payload(present=bool(color_names), count=len(color_names), names=color_names)
    if "COLOR_ATTRIBUTE_NOT_EXTRACTED" in codes:
        color_payload = deferred_payload(present=bool(color_names), count=len(color_names), names=color_names)
    custom = bool(normals is not None and normals.custom)
    normal_payload = extracted_payload(present=custom)
    if normals is None:
        normal_payload = deferred_payload(present=bool(getattr(mesh, "has_custom_normals", False)))
    return {
        "uv_layers": uv_payload,
        "materials": deferred_payload(present=material_count > 0, count=material_count),
        "color_attributes": color_payload,
        "shape_keys": deferred_payload(
            present=bool(shape_key_blocks),
            count=len(shape_key_blocks),
            names=shape_key_blocks,
        ),
        "custom_normals": normal_payload,
        "evaluated_mesh": deferred_payload(
            present=False,
            reason="original_mesh_data",
        ),
    }


def extract_mesh(mesh: Any, mesh_id: str) -> MeshData:
    return MeshExtractor().extract(mesh, mesh_id)
