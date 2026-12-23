"""シェーダーノードと接続の抽出。

対応ノードの設定は、Blender の RNA から実際に存在するプロパティだけを読む。
"""

from __future__ import annotations

import math
from typing import Any, Callable

from fbx_to_blender_python.extractors.helpers import datablock_key, diagnostic
from fbx_to_blender_python.schema import (
    SUPPORTED_SHADER_NODES,
    Diagnostic,
    ShaderLinkData,
    ShaderNodeData,
    ShaderSocketData,
)

# ノード種別ごとに保持する単純プロパティ。存在するプロパティだけを読む。
NODE_PROPERTIES: dict[str, tuple[str, ...]] = {
    "ShaderNodeBsdfPrincipled": ("distribution", "subsurface_method"),
    "ShaderNodeOutputMaterial": ("target", "is_active_output"),
    "ShaderNodeTexImage": ("interpolation", "extension", "projection", "projection_blend"),
    "ShaderNodeNormalMap": ("space", "uv_map", "convention", "base"),
    "ShaderNodeBump": ("invert",),
    "ShaderNodeUVMap": ("uv_map", "from_instancer"),
    "ShaderNodeTexCoord": ("from_instancer",),
    "ShaderNodeMapping": ("vector_type",),
    "ShaderNodeMath": ("operation", "use_clamp"),
    "ShaderNodeMix": ("data_type", "factor_mode", "blend_type", "clamp_factor", "clamp_result"),
    "ShaderNodeSeparateColor": ("mode",),
    "ShaderNodeCombineColor": ("mode",),
    "ShaderNodeAttribute": ("attribute_type", "attribute_name"),
    "ShaderNodeVertexColor": ("layer_name",),
    "ShaderNodeMixRGB": ("blend_type", "use_alpha", "use_clamp"),
    "ShaderNodeVectorMath": ("operation",),
    "ShaderNodeClamp": ("clamp_type",),
    "ShaderNodeMapRange": ("clamp", "interpolation_type", "data_type"),
    "ShaderNodeTangent": ("direction_type", "axis", "uv_map"),
    "ShaderNodeDisplacement": ("space",),
    "NodeReroute": ("socket_idname",),
}

# 出力ソケットの値を保持するノード。
OUTPUT_VALUE_NODES = {"ShaderNodeRGB", "ShaderNodeValue"}

TEXTURE_MAPPING_PROPERTIES = (
    "vector_type",
    "translation",
    "rotation",
    "scale",
    "min",
    "max",
    "use_min",
    "use_max",
    "mapping_x",
    "mapping_y",
    "mapping_z",
)
COLOR_MAPPING_PROPERTIES = (
    "use_color_ramp",
    "brightness",
    "contrast",
    "saturation",
    "blend_type",
    "blend_color",
    "blend_factor",
)


def plain_value(value: Any) -> Any:
    """Blender の値を JSON 互換の値へ変換する。変換できない場合は ValueError。"""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        number = float(value)
        if not math.isfinite(number):
            raise ValueError("non-finite")
        return number
    if isinstance(value, set):
        return sorted(str(item) for item in value)
    try:
        items = list(value)
    except TypeError as exc:
        raise ValueError(type(value).__name__) from exc
    return [plain_value(item) for item in items]


def _socket_identifier(socket: Any) -> str | None:
    identifier = getattr(socket, "identifier", None)
    if identifier is None:
        return None
    text = str(identifier)
    return text if text else None


def _read_socket(socket: Any, index: int, *, keep_value: bool) -> ShaderSocketData:
    data = ShaderSocketData(
        index=index,
        name=str(getattr(socket, "name", "")),
        identifier=_socket_identifier(socket),
        socket_type=str(getattr(socket, "type", "")),
        is_linked=bool(getattr(socket, "is_linked", False)),
        enabled=bool(getattr(socket, "enabled", True)),
        hide=bool(getattr(socket, "hide", False)),
    )
    if keep_value and hasattr(socket, "default_value"):
        try:
            value = plain_value(socket.default_value)
        except (ValueError, TypeError):
            return data
        if isinstance(value, (bool, int, float, str, list)):
            data.default_value = value
            data.has_value = True
    return data


def _ramp(ramp: Any) -> dict[str, Any]:
    return {
        "interpolation": str(ramp.interpolation),
        "color_mode": str(getattr(ramp, "color_mode", "RGB")),
        "hue_interpolation": str(getattr(ramp, "hue_interpolation", "NEAR")),
        "elements": [
            {"position": float(element.position), "color": plain_value(element.color)}
            for element in ramp.elements
        ],
    }


def _struct_properties(struct: Any, names: tuple[str, ...]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name in names:
        if not hasattr(struct, name):
            continue
        try:
            result[name] = plain_value(getattr(struct, name))
        except (ValueError, TypeError):
            continue
    return result


class ShaderNodeExtractor:
    """1 つのマテリアルノードツリーを抽出する。"""

    def __init__(
        self,
        *,
        texture_id_for: Callable[[Any], str],
        object_id_for: Callable[[Any], str | None],
    ) -> None:
        self._texture_id_for = texture_id_for
        self._object_id_for = object_id_for
        self.diagnostics: list[Diagnostic] = []

    def extract(
        self,
        node_tree: Any,
        *,
        material_id: str,
        material_name: str,
    ) -> tuple[list[ShaderNodeData], list[ShaderLinkData], str | None]:
        blender_nodes = list(node_tree.nodes)
        node_ids: dict[int, str] = {}
        for index, node in enumerate(blender_nodes):
            node_ids[datablock_key(node)] = f"node-{index:04d}"

        nodes: list[ShaderNodeData] = []
        active_output: str | None = None
        for node in blender_nodes:
            node_id = node_ids[datablock_key(node)]
            data = self._node(node, node_id, node_ids, material_id, material_name)
            nodes.append(data)
            if data.node_type == "ShaderNodeOutputMaterial" and data.properties.get("is_active_output"):
                if active_output is None or data.properties.get("target", "ALL") == "ALL":
                    active_output = node_id

        links: list[ShaderLinkData] = []
        for link in node_tree.links:
            from_node = getattr(link, "from_node", None)
            to_node = getattr(link, "to_node", None)
            if from_node is None or to_node is None:
                continue
            from_socket = link.from_socket
            to_socket = link.to_socket
            links.append(
                ShaderLinkData(
                    from_node_id=node_ids[datablock_key(from_node)],
                    to_node_id=node_ids[datablock_key(to_node)],
                    from_socket_identifier=_socket_identifier(from_socket),
                    to_socket_identifier=_socket_identifier(to_socket),
                    from_socket_name=str(getattr(from_socket, "name", "")),
                    to_socket_name=str(getattr(to_socket, "name", "")),
                    from_socket_index=_socket_index(from_node.outputs, from_socket),
                    to_socket_index=_socket_index(to_node.inputs, to_socket),
                    from_socket_type=str(getattr(from_socket, "type", "")),
                    to_socket_type=str(getattr(to_socket, "type", "")),
                    is_muted=bool(getattr(link, "is_muted", False)),
                    is_valid=bool(getattr(link, "is_valid", True)),
                )
            )
        return nodes, links, active_output

    def _node(self, node: Any, node_id: str, node_ids: dict[int, str], material_id: str, material_name: str) -> ShaderNodeData:
        node_type = str(getattr(node, "bl_idname", "") or getattr(node, "type", ""))
        supported = node_type in SUPPORTED_SHADER_NODES
        location = getattr(node, "location", (0.0, 0.0))
        parent = getattr(node, "parent", None)
        width = getattr(node, "width", None)
        data = ShaderNodeData(
            node_id=node_id,
            node_type=node_type,
            name=str(node.name),
            label=str(getattr(node, "label", "")),
            location=(float(location[0]), float(location[1])),
            supported=supported,
            parent_node_id=node_ids.get(datablock_key(parent)) if parent is not None else None,
            width=float(width) if width is not None else None,
            hide=bool(getattr(node, "hide", False)),
            mute=bool(getattr(node, "mute", False)),
        )
        if not supported:
            data.inputs = [_read_socket(socket, index, keep_value=False) for index, socket in enumerate(node.inputs)]
            data.outputs = [_read_socket(socket, index, keep_value=False) for index, socket in enumerate(node.outputs)]
            self.diagnostics.append(
                diagnostic(
                    "WARNING",
                    "MATERIAL_NODE_UNSUPPORTED",
                    f"マテリアル {material_name} のノード {data.name} ({node_type}) は未対応のため復元しません。",
                    material_id=material_id,
                    node_id=node_id,
                    node_type=node_type,
                )
            )
            return data

        data.inputs = [_read_socket(socket, index, keep_value=True) for index, socket in enumerate(node.inputs)]
        keep_output = node_type in OUTPUT_VALUE_NODES
        data.outputs = [_read_socket(socket, index, keep_value=keep_output) for index, socket in enumerate(node.outputs)]
        data.properties = _struct_properties(node, NODE_PROPERTIES.get(node_type, ()))

        if node_type == "ShaderNodeValToRGB":
            data.properties["color_ramp"] = _ramp(node.color_ramp)
        if node_type == "ShaderNodeTexImage":
            image = getattr(node, "image", None)
            if image is not None:
                data.texture_id = self._texture_id_for(image)
            mapping = getattr(node, "texture_mapping", None)
            if mapping is not None:
                data.properties["texture_mapping"] = _struct_properties(mapping, TEXTURE_MAPPING_PROPERTIES)
            color_mapping = getattr(node, "color_mapping", None)
            if color_mapping is not None:
                values = _struct_properties(color_mapping, COLOR_MAPPING_PROPERTIES)
                ramp = getattr(color_mapping, "color_ramp", None)
                if ramp is not None and values.get("use_color_ramp"):
                    values["color_ramp"] = _ramp(ramp)
                data.properties["color_mapping"] = values
        if node_type == "ShaderNodeTexCoord":
            target = getattr(node, "object", None)
            if target is not None:
                object_id = self._object_id_for(target)
                if object_id is None:
                    data.unsupported["object"] = {"status": "NOT_EXTRACTED", "present": True}
                    self.diagnostics.append(
                        diagnostic(
                            "WARNING",
                            "MATERIAL_OBJECT_REFERENCE_OUTSIDE",
                            f"マテリアル {material_name} の Texture Coordinate ノード {data.name} が参照する"
                            "オブジェクトは抽出対象外です。",
                            material_id=material_id,
                            node_id=node_id,
                        )
                    )
                else:
                    data.properties["object_id"] = object_id
        return data


def _socket_index(sockets: Any, target: Any) -> int | None:
    key = datablock_key(target)
    for index, socket in enumerate(sockets):
        if datablock_key(socket) == key:
            return index
    return None
