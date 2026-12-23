"""UV レイヤーと明示的な UV シームの抽出。

UV は面コーナー（loop）単位で保持する。頂点単位へ変換しない。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.helpers import diagnostic, vec2_from
from fbx_to_blender_python.extractors.surface import corner_order, edge_pairs, read_flat, reorder
from fbx_to_blender_python.schema import Diagnostic, UVLayerData


class UVExtractor:
    """Blender メッシュから UVLayerData の列を取り出す。"""

    def __init__(self) -> None:
        self.diagnostics: list[Diagnostic] = []

    def extract(self, mesh: Any, mesh_id: str = "") -> list[UVLayerData]:
        self.diagnostics = []
        layers = getattr(mesh, "uv_layers", None)
        if not layers:
            return []
        order = corner_order(mesh)
        active_index = getattr(layers, "active_index", None)
        render_index = getattr(layers, "active_render_index", None)
        result: list[UVLayerData] = []
        pinned = False
        for index, layer in enumerate(layers):
            data = getattr(layer, "data", None)
            if data is None:
                self.diagnostics.append(
                    diagnostic(
                        "WARNING",
                        "UV_NOT_EXTRACTED",
                        f"UV レイヤー {getattr(layer, 'name', '')} の座標を読み取れません。",
                        mesh_id=mesh_id,
                        uv_layer=str(getattr(layer, "name", "")),
                    )
                )
                continue
            flat = read_flat(data, "uv", 2)
            if flat is not None:
                coordinates = [(float(flat[i]), float(flat[i + 1])) for i in range(0, len(flat), 2)]
            else:
                coordinates = [vec2_from(item.uv) for item in data]
            coordinates = reorder(coordinates, order)
            if isinstance(active_index, int):
                active = index == active_index
            else:
                active = bool(getattr(layer, "active", False))
            if isinstance(render_index, int):
                active_render = index == render_index
            else:
                active_render = bool(getattr(layer, "active_render", False))
            if not pinned and any(bool(getattr(item, "pin_uv", False)) for item in data):
                pinned = True
            result.append(
                UVLayerData(
                    name=str(layer.name),
                    coordinates=coordinates,
                    active=active,
                    active_render=active_render,
                )
            )
        if pinned:
            self.diagnostics.append(
                diagnostic(
                    "WARNING",
                    "UV_PIN_NOT_EXTRACTED",
                    "UV のピン留め（pin_uv）は IR に保持しません。UV 座標自体は保持します。",
                    mesh_id=mesh_id,
                )
            )
        return result

    def extract_seams(self, mesh: Any) -> list[tuple[int, int]]:
        """辺に設定された明示的なシームフラグ。"""
        return edge_pairs(mesh, "use_seam")


def extract_uv_layers(mesh: Any, mesh_id: str = "") -> list[UVLayerData]:
    return UVExtractor().extract(mesh, mesh_id)
