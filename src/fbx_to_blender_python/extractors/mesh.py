"""メッシュ形状の抽出。

評価済みメッシュではなく、データブロック上の元メッシュを読む。
UV、マテリアル、シェイプキー、カスタム法線は詳細抽出せず、未抽出として記録する。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.helpers import deferred_payload, vec3_from
from fbx_to_blender_python.schema import MeshData


class MeshExtractor:
    """Blender メッシュから MeshData を取り出す。"""

    def extract(self, mesh: Any, mesh_id: str) -> MeshData:
        vertices = [vec3_from(vertex.co) for vertex in mesh.vertices]
        edges = [tuple(int(index) for index in edge.vertices) for edge in mesh.edges]
        faces = [list(int(index) for index in polygon.vertices) for polygon in mesh.polygons]
        smooth_flags = [bool(polygon.use_smooth) for polygon in mesh.polygons]
        return MeshData(
            mesh_id=mesh_id,
            name=str(mesh.name),
            vertices=vertices,
            edges=[(edge[0], edge[1]) for edge in edges],
            faces=faces,
            material_indices=[],
            smooth_flags=smooth_flags,
            uv_layers=[],
            normals=None,
            color_attributes=[],
            shape_keys=[],
            unsupported=_mesh_unsupported(mesh),
        )


def _layer_names(layers: Any) -> list[str]:
    if not layers:
        return []
    names: list[str] = []
    for layer in layers:
        names.append(str(getattr(layer, "name", "")))
    return names


def _has_custom_normals(mesh: Any) -> bool:
    if bool(getattr(mesh, "has_custom_normals", False)):
        return True
    attributes = getattr(mesh, "attributes", None)
    if not attributes:
        return False
    for attribute in attributes:
        if str(getattr(attribute, "name", "")) in {"custom_normal", "sharp_face"}:
            return True
    return False


def _mesh_unsupported(mesh: Any) -> dict[str, Any]:
    uv_names = _layer_names(getattr(mesh, "uv_layers", None))
    color_names = _layer_names(getattr(mesh, "color_attributes", None))
    shape_keys = getattr(mesh, "shape_keys", None)
    shape_key_blocks = []
    if shape_keys is not None:
        shape_key_blocks = _layer_names(getattr(shape_keys, "key_blocks", None))
    materials = getattr(mesh, "materials", None)
    material_count = len(materials) if materials is not None else 0
    return {
        "uv_layers": deferred_payload(present=bool(uv_names), count=len(uv_names), names=uv_names),
        "materials": deferred_payload(present=material_count > 0, count=material_count),
        "color_attributes": deferred_payload(
            present=bool(color_names),
            count=len(color_names),
            names=color_names,
        ),
        "shape_keys": deferred_payload(
            present=bool(shape_key_blocks),
            count=len(shape_key_blocks),
            names=shape_key_blocks,
        ),
        "custom_normals": deferred_payload(present=_has_custom_normals(mesh)),
        "evaluated_mesh": deferred_payload(
            present=False,
            reason="original_mesh_data",
        ),
    }


def extract_mesh(mesh: Any, mesh_id: str) -> MeshData:
    return MeshExtractor().extract(mesh, mesh_id)
