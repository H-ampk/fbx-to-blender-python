"""マテリアルとマテリアルスロットの抽出。"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.helpers import datablock_key, diagnostic
from fbx_to_blender_python.extractors.shader_node import ShaderNodeExtractor, plain_value
from fbx_to_blender_python.extractors.texture import TextureExtractor
from fbx_to_blender_python.schema import (
    Diagnostic,
    ImagePayloadData,
    MaterialData,
    MaterialSlotData,
    TextureData,
    TextureReference,
    make_id,
)

# Blender 5.3.1 で利用できる描画設定。旧 EEVEE の blend_method などは使わない。
RENDER_SETTINGS = (
    "surface_render_method",
    "displacement_method",
    "alpha_threshold",
    "use_transparency_overlap",
    "show_transparent_back",
    "use_backface_culling_shadow",
    "use_backface_culling_lightprobe_volume",
    "use_transparent_shadow",
    "use_raytrace_refraction",
    "thickness_mode",
    "use_thickness_from_shadow",
    "volume_intersection_method",
    "max_vertex_displacement",
    "specular_color",
    "specular_intensity",
    "use_fake_user",
)
CYCLES_SETTINGS = (
    "emission_sampling",
    "use_bump_map_correction",
    "volume_sampling",
    "volume_interpolation",
    "volume_step_rate",
)

_ROLE_BY_INPUT = {
    "Base Color": "BASE_COLOR",
    "Metallic": "METALLIC",
    "Roughness": "ROUGHNESS",
    "Alpha": "ALPHA",
    "Emission Color": "EMISSION",
    "Normal": "NORMAL",
    "Color": "NORMAL",
}


def _vec(value: Any) -> tuple[float, ...]:
    return tuple(float(item) for item in value)


class MaterialExtractor:
    """シーン内のマテリアル、画像、スロットを抽出する。"""

    def __init__(self, *, source_format: str = "FBX") -> None:
        self.textures_extractor = TextureExtractor(source_format=source_format)
        self.diagnostics: list[Diagnostic] = []
        self.materials: list[MaterialData] = []
        self.textures: list[TextureData] = []
        self.material_id_by_key: dict[int, str] = {}
        self._texture_id_by_key: dict[int, str] = {}
        self._images: list[Any] = []
        self._object_id_by_key: dict[int, str] = {}

    @property
    def payloads(self) -> list[ImagePayloadData]:
        return self.textures_extractor.payloads

    def collect(self, meshes: list[Any], objects: list[Any], object_id_by_key: dict[int, str]) -> None:
        """メッシュとオブジェクトから参照されるマテリアルを抽出する。"""
        self._object_id_by_key = dict(object_id_by_key)
        found: dict[int, Any] = {}
        for mesh in meshes:
            for material in getattr(mesh, "materials", None) or []:
                if material is not None:
                    found.setdefault(datablock_key(material), material)
        for obj in objects:
            for slot in getattr(obj, "material_slots", None) or []:
                material = getattr(slot, "material", None)
                if material is not None:
                    found.setdefault(datablock_key(material), material)
        ordered = sorted(found.values(), key=lambda item: str(item.name))
        for index, material in enumerate(ordered):
            self.material_id_by_key[datablock_key(material)] = make_id("material", index)
        for material in ordered:
            self.materials.append(self._material(material, self.material_id_by_key[datablock_key(material)]))
        for index, image in enumerate(self._images):
            texture_id = make_id("texture", index)
            self.textures.append(self.textures_extractor.extract(image, texture_id))
        self.diagnostics.extend(self.textures_extractor.diagnostics)

    def material_id(self, material: Any) -> str | None:
        if material is None:
            return None
        return self.material_id_by_key.get(datablock_key(material))

    def mesh_slots(self, mesh: Any) -> list[MaterialSlotData]:
        return [MaterialSlotData(link="DATA", material_id=self.material_id(material)) for material in (getattr(mesh, "materials", None) or [])]

    def object_slots(self, obj: Any) -> list[MaterialSlotData]:
        slots: list[MaterialSlotData] = []
        for slot in getattr(obj, "material_slots", None) or []:
            link = str(getattr(slot, "link", "DATA") or "DATA")
            slots.append(MaterialSlotData(link=link, material_id=self.material_id(getattr(slot, "material", None))))
        return slots

    def _texture_id_for(self, image: Any) -> str:
        key = datablock_key(image)
        texture_id = self._texture_id_by_key.get(key)
        if texture_id is None:
            texture_id = make_id("texture", len(self._images))
            self._texture_id_by_key[key] = texture_id
            self._images.append(image)
        return texture_id

    def _object_id_for(self, obj: Any) -> str | None:
        return self._object_id_by_key.get(datablock_key(obj))

    def _material(self, material: Any, material_id: str) -> MaterialData:
        name = str(material.name)
        diffuse = _vec(getattr(material, "diffuse_color", (0.8, 0.8, 0.8, 1.0)))
        viewport_metallic = float(getattr(material, "metallic", 0.0))
        viewport_roughness = float(getattr(material, "roughness", 0.5))
        settings: dict[str, Any] = {}
        for key in RENDER_SETTINGS:
            if hasattr(material, key):
                try:
                    settings[key] = plain_value(getattr(material, key))
                except (ValueError, TypeError):
                    continue
        cycles = getattr(material, "cycles", None)
        if cycles is not None:
            cycle_values = {}
            for key in CYCLES_SETTINGS:
                if hasattr(cycles, key):
                    try:
                        cycle_values[key] = plain_value(getattr(cycles, key))
                    except (ValueError, TypeError):
                        continue
            if cycle_values:
                settings["cycles"] = cycle_values

        node_tree = getattr(material, "node_tree", None)
        data = MaterialData(
            material_id=material_id,
            name=name,
            base_color=(diffuse[0], diffuse[1], diffuse[2], diffuse[3]),
            metallic=viewport_metallic,
            roughness=viewport_roughness,
            alpha=diffuse[3],
            viewport_color=(diffuse[0], diffuse[1], diffuse[2], diffuse[3]),
            viewport_metallic=viewport_metallic,
            viewport_roughness=viewport_roughness,
            nodes_enabled=node_tree is not None,
            use_backface_culling=bool(getattr(material, "use_backface_culling", False)),
            render_settings=settings,
            nodes=[],
            links=[],
        )
        if getattr(material, "animation_data", None) is not None or (
            node_tree is not None and getattr(node_tree, "animation_data", None) is not None
        ):
            data.unsupported["animation"] = {"status": "NOT_EXTRACTED", "present": True}
            self.diagnostics.append(
                diagnostic(
                    "WARNING",
                    "MATERIAL_ANIMATION_NOT_EXTRACTED",
                    f"マテリアル {name} のアニメーションとドライバは未抽出です。",
                    material_id=material_id,
                )
            )
        if node_tree is None:
            return data

        extractor = ShaderNodeExtractor(texture_id_for=self._texture_id_for, object_id_for=self._object_id_for)
        nodes, links, active_output = extractor.extract(node_tree, material_id=material_id, material_name=name)
        self.diagnostics.extend(extractor.diagnostics)
        data.nodes = nodes
        data.links = links
        data.active_output_node_id = active_output
        _summarize_principled(data)
        data.texture_references = _texture_references(data)
        return data


def _principled(data: MaterialData):
    nodes = {node.node_id: node for node in data.nodes or []}
    if data.active_output_node_id is not None:
        for link in data.links or []:
            if link.to_node_id == data.active_output_node_id and link.to_socket_identifier == "Surface":
                source = nodes.get(link.from_node_id)
                if source is not None and source.node_type == "ShaderNodeBsdfPrincipled":
                    return source
    for node in data.nodes or []:
        if node.node_type == "ShaderNodeBsdfPrincipled":
            return node
    return None


def _input_value(node, identifier: str):
    for socket in node.inputs:
        if socket.identifier == identifier and socket.has_value:
            return socket.default_value
    return None


def _summarize_principled(data: MaterialData) -> None:
    node = _principled(data)
    if node is None:
        return
    base = _input_value(node, "Base Color")
    if isinstance(base, list) and len(base) == 4:
        data.base_color = (float(base[0]), float(base[1]), float(base[2]), float(base[3]))
    metallic = _input_value(node, "Metallic")
    if isinstance(metallic, (int, float)):
        data.metallic = float(metallic)
    roughness = _input_value(node, "Roughness")
    if isinstance(roughness, (int, float)):
        data.roughness = float(roughness)
    alpha = _input_value(node, "Alpha")
    if isinstance(alpha, (int, float)):
        data.alpha = float(alpha)
    emission = _input_value(node, "Emission Color")
    if isinstance(emission, list) and len(emission) >= 3:
        data.emission = (float(emission[0]), float(emission[1]), float(emission[2]))


def _texture_references(data: MaterialData) -> list[TextureReference]:
    """画像ノードから下流の入力をたどり、用途の要約を作る。"""
    nodes = {node.node_id: node for node in data.nodes or []}
    outgoing: dict[str, list] = {}
    for link in data.links or []:
        outgoing.setdefault(link.from_node_id, []).append(link)
    references: list[TextureReference] = []
    seen: set[tuple[str, str]] = set()
    for node in data.nodes or []:
        if node.texture_id is None:
            continue
        roles: set[str] = set()
        stack = [node.node_id]
        visited = {node.node_id}
        while stack:
            current = stack.pop()
            for link in outgoing.get(current, []):
                target = nodes.get(link.to_node_id)
                if target is None:
                    continue
                if target.node_type == "ShaderNodeBsdfPrincipled":
                    roles.add(_ROLE_BY_INPUT.get(link.to_socket_identifier or link.to_socket_name, "OTHER"))
                    continue
                if target.node_type in {"ShaderNodeNormalMap", "ShaderNodeBump"}:
                    roles.add("NORMAL")
                    continue
                if target.node_id not in visited:
                    visited.add(target.node_id)
                    stack.append(target.node_id)
        if not roles:
            roles.add("OTHER")
        for role in sorted(roles):
            key = (node.texture_id, role)
            if key not in seen:
                seen.add(key)
                references.append(TextureReference(texture_id=node.texture_id, role=role))
    return references


def check_attribute_references(materials: list[MaterialData], usages: dict[str, list[tuple[str, set[str], set[str]]]]) -> list[Diagnostic]:
    """UV Map / Normal Map / Vertex Color の参照名がメッシュに存在するか確認する。

    usages は material_id -> [(mesh_id, uv_names, color_names)]。
    """
    diagnostics: list[Diagnostic] = []
    for material in materials:
        users = usages.get(material.material_id, [])
        for node in material.nodes or []:
            if not node.supported:
                continue
            if node.node_type in {"ShaderNodeUVMap", "ShaderNodeNormalMap", "ShaderNodeTangent"}:
                reference = node.properties.get("uv_map") or ""
                kind, code = "UV レイヤー", "MATERIAL_UV_MAP_NOT_FOUND"
                position = 1
            elif node.node_type == "ShaderNodeVertexColor":
                reference = node.properties.get("layer_name") or ""
                kind, code = "カラー属性", "MATERIAL_COLOR_ATTRIBUTE_NOT_FOUND"
                position = 2
            else:
                continue
            if not reference:
                continue
            for usage in users:
                if reference not in usage[position]:
                    diagnostics.append(
                        diagnostic(
                            "WARNING",
                            code,
                            f"マテリアル {material.name} のノード {node.name} が参照する{kind} {reference!r} は"
                            f"メッシュ {usage[0]} にありません。",
                            material_id=material.material_id,
                            node_id=node.node_id,
                            mesh_id=usage[0],
                            reference=reference,
                        )
                    )
    return diagnostics


def extract_materials(*args: object, **kwargs: object) -> None:
    raise NotImplementedError("MaterialExtractor を使用してください。")
