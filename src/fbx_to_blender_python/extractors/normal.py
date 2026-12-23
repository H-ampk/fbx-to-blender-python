"""法線とシャープエッジの抽出。

コーナー法線を LOOP 単位で保持する。カスタム法線かどうかは
mesh.has_custom_normals で判定し、計算法線と区別する。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.helpers import diagnostic, vec3_from
from fbx_to_blender_python.extractors.surface import corner_order, edge_pairs, read_flat, reorder
from fbx_to_blender_python.schema import Diagnostic, NormalData

CUSTOM_NORMAL_ATTRIBUTE = "custom_normal"


def has_custom_normals(mesh: Any) -> bool:
    """明示的なカスタム法線があるか。sharp_face は計算法線でも存在するため使わない。"""
    if hasattr(mesh, "has_custom_normals"):
        return bool(mesh.has_custom_normals)
    attributes = getattr(mesh, "attributes", None)
    getter = getattr(attributes, "get", None)
    if callable(getter):
        return getter(CUSTOM_NORMAL_ATTRIBUTE) is not None
    return False


def _attribute(mesh: Any, name: str) -> Any:
    attributes = getattr(mesh, "attributes", None)
    if attributes is None:
        return None
    getter = getattr(attributes, "get", None)
    if callable(getter):
        return getter(name)
    for attribute in attributes:
        if str(getattr(attribute, "name", "")) == name:
            return attribute
    return None


class NormalExtractor:
    """Blender メッシュから NormalData を取り出す。"""

    def __init__(self) -> None:
        self.diagnostics: list[Diagnostic] = []

    def extract(self, mesh: Any, mesh_id: str = "") -> NormalData | None:
        self.diagnostics = []
        corners = getattr(mesh, "corner_normals", None)
        if corners is None:
            loops = getattr(mesh, "loops", None)
            if loops is None:
                return None
            vectors = [vec3_from(loop.normal) for loop in loops]
        else:
            flat = read_flat(corners, "vector", 3)
            if flat is not None:
                vectors = [(float(flat[i]), float(flat[i + 1]), float(flat[i + 2])) for i in range(0, len(flat), 3)]
            else:
                vectors = [vec3_from(item.vector) for item in corners]
        order = corner_order(mesh)
        vectors = reorder(vectors, order)
        custom = has_custom_normals(mesh)
        encoded = None
        if custom:
            encoded = self._encoded(mesh, mesh_id)
            if encoded is not None:
                encoded = reorder(encoded, order)
        return NormalData(domain="LOOP", vectors=vectors, custom=custom, encoded_custom_normals=encoded)

    def _encoded(self, mesh: Any, mesh_id: str) -> list[tuple[int, int]] | None:
        attribute = _attribute(mesh, CUSTOM_NORMAL_ATTRIBUTE)
        if attribute is None:
            self.diagnostics.append(
                diagnostic(
                    "WARNING",
                    "CUSTOM_NORMAL_ENCODING_UNAVAILABLE",
                    "カスタム法線の内部表現を読み取れないため、復号したベクトルだけを保持します。"
                    "復元時に再符号化による誤差が生じる場合があります。",
                    mesh_id=mesh_id,
                )
            )
            return None
        if str(getattr(attribute, "data_type", "")) != "INT16_2D" or str(getattr(attribute, "domain", "")) != "CORNER":
            self.diagnostics.append(
                diagnostic(
                    "WARNING",
                    "CUSTOM_NORMAL_ENCODING_UNAVAILABLE",
                    "カスタム法線の内部表現が想定と異なるため、復号したベクトルだけを保持します。",
                    mesh_id=mesh_id,
                    data_type=str(getattr(attribute, "data_type", "")),
                    domain=str(getattr(attribute, "domain", "")),
                )
            )
            return None
        data = attribute.data
        flat = read_flat(data, "value", 2, "h")
        if flat is not None:
            return [(int(flat[i]), int(flat[i + 1])) for i in range(0, len(flat), 2)]
        return [(int(item.value[0]), int(item.value[1])) for item in data]

    def extract_sharp_edges(self, mesh: Any) -> list[tuple[int, int]]:
        return edge_pairs(mesh, "use_edge_sharp")


def extract_normals(mesh: Any, mesh_id: str = "") -> NormalData | None:
    return NormalExtractor().extract(mesh, mesh_id)
