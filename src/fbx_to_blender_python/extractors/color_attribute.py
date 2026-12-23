"""カラー属性の抽出。

値は Blender の `color`（リニア色空間）から読む。`color_srgb` は使わない。
データ型とドメインは変換しない。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.helpers import diagnostic, vec4_from
from fbx_to_blender_python.extractors.surface import corner_order, read_flat, reorder
from fbx_to_blender_python.schema import ColorAttributeData, Diagnostic

SUPPORTED_COLOR_TYPES = ("FLOAT_COLOR", "BYTE_COLOR")
SUPPORTED_COLOR_DOMAINS = ("POINT", "CORNER")


class ColorAttributeExtractor:
    """mesh.color_attributes から ColorAttributeData の列を取り出す。"""

    def __init__(self) -> None:
        self.diagnostics: list[Diagnostic] = []

    def extract(self, mesh: Any, mesh_id: str = "") -> list[ColorAttributeData]:
        self.diagnostics = []
        attributes = getattr(mesh, "color_attributes", None)
        if not attributes:
            return []
        order = corner_order(mesh)
        active_index = getattr(attributes, "active_color_index", None)
        render_index = getattr(attributes, "render_color_index", None)
        result: list[ColorAttributeData] = []
        for index, attribute in enumerate(attributes):
            name = str(attribute.name)
            data_type = str(attribute.data_type)
            domain = str(attribute.domain)
            if data_type not in SUPPORTED_COLOR_TYPES:
                self.diagnostics.append(
                    diagnostic(
                        "WARNING",
                        "UNSUPPORTED_COLOR_TYPE",
                        f"カラー属性 {name} のデータ型 {data_type} は未対応です。",
                        mesh_id=mesh_id,
                        attribute=name,
                        data_type=data_type,
                    )
                )
            if domain not in SUPPORTED_COLOR_DOMAINS:
                self.diagnostics.append(
                    diagnostic(
                        "WARNING",
                        "UNSUPPORTED_COLOR_DOMAIN",
                        f"カラー属性 {name} のドメイン {domain} は未対応です。",
                        mesh_id=mesh_id,
                        attribute=name,
                        domain=domain,
                    )
                )
            colors = self._colors(attribute)
            if colors is None:
                self.diagnostics.append(
                    diagnostic(
                        "WARNING",
                        "COLOR_ATTRIBUTE_NOT_EXTRACTED",
                        f"カラー属性 {name} の値を読み取れません。",
                        mesh_id=mesh_id,
                        attribute=name,
                    )
                )
                colors = []
            elif domain == "CORNER":
                colors = reorder(colors, order)
            result.append(
                ColorAttributeData(
                    name=name,
                    domain=domain,
                    data_type=data_type,
                    colors=colors,
                    active=isinstance(active_index, int) and index == active_index,
                    active_render=isinstance(render_index, int) and index == render_index,
                )
            )
        return result

    def _colors(self, attribute: Any) -> list[tuple[float, float, float, float]] | None:
        data = getattr(attribute, "data", None)
        if data is None:
            return None
        if len(data) and not hasattr(data[0], "color"):
            return None
        flat = read_flat(data, "color", 4)
        if flat is not None:
            return [
                (float(flat[i]), float(flat[i + 1]), float(flat[i + 2]), float(flat[i + 3]))
                for i in range(0, len(flat), 4)
            ]
        return [vec4_from(item.color) for item in data]


def extract_color_attributes(mesh: Any, mesh_id: str = "") -> list[ColorAttributeData]:
    return ColorAttributeExtractor().extract(mesh, mesh_id)
