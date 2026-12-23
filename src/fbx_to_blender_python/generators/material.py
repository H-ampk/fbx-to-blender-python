"""マテリアル、画像、マテリアルスロットの再構築コード生成。bpy には依存しない。"""

from __future__ import annotations

import base64
import hashlib
import math
from dataclasses import asdict, is_dataclass
from typing import Any

from fbx_to_blender_python.generators.helpers import INDENT, GenerationError, py_bool, py_float, py_str
from fbx_to_blender_python.generators.shader_node import SHADER_NODE_RUNTIME
from fbx_to_blender_python.generators.texture import TEXTURE_RUNTIME
from fbx_to_blender_python.schema import SUPPORTED_SHADER_NODES, SceneData

MATERIAL_IMPORTS = "import array\nimport base64\nimport hashlib\nimport sys\nimport tempfile\nfrom pathlib import Path\n"

MATERIAL_RUNTIME = '''
def _restore_material_settings(material, data, diagnostics):
    material_id = data['material_id']
    if data.get('viewport_color') is not None:
        material.diffuse_color = tuple(data['viewport_color'])
    if data.get('viewport_metallic') is not None:
        material.metallic = data['viewport_metallic']
    if data.get('viewport_roughness') is not None:
        material.roughness = data['viewport_roughness']
    if data.get('use_backface_culling') is not None:
        material.use_backface_culling = bool(data['use_backface_culling'])
    settings = data.get('render_settings') or {}
    for key, value in settings.items():
        if key == 'cycles':
            cycles = getattr(material, 'cycles', None)
            if cycles is None:
                continue
            for sub_key, sub_value in value.items():
                _set_property(cycles, sub_key, sub_value, diagnostics, material_id, 'cycles')
            continue
        _set_property(material, key, value, diagnostics, material_id, 'material')


def create_materials(images, objects, diagnostics):
    """マテリアルを作成し、ノードグラフを復元する。"""
    materials = {}
    for data in MATERIALS:
        material = bpy.data.materials.new(data['name'])
        if material.name != data['name']:
            _diagnose(
                diagnostics,
                'INFO',
                'MATERIAL_RENAMED',
                f"同名マテリアルが既に存在するため、{data['name']!r} は {material.name!r} として生成しました。",
                material_id=data['material_id'],
            )
        material['fbx_to_blender_material_id'] = data['material_id']
        _restore_material_settings(material, data, diagnostics)
        if data.get('nodes_enabled') is False:
            if material.node_tree is not None:
                material.node_tree.nodes.clear()
        else:
            nodes = restore_material_nodes(material, data, images, objects, diagnostics)
            restore_material_links(material, data, nodes, diagnostics)
        materials[data['material_id']] = material
    return materials


def _slot_material(materials, material_id, diagnostics, owner):
    if material_id is None:
        return None
    material = materials.get(material_id)
    if material is None:
        _diagnose(
            diagnostics,
            'WARNING',
            'MATERIAL_SLOT_NOT_RESTORED',
            f"{owner} のスロットが参照するマテリアル {material_id} がありません。",
            material_id=material_id,
        )
    return material


def _check_material_references(mesh, mesh_id, material_ids, diagnostics):
    uv_names = {layer.name for layer in mesh.uv_layers}
    color_names = {attribute.name for attribute in mesh.color_attributes}
    for material_id in material_ids:
        for reference in MATERIAL_REFERENCES.get(material_id, ()):
            kind = reference['kind']
            name = reference['name']
            names = uv_names if kind == 'UV' else color_names
            if name in names:
                continue
            code = 'MATERIAL_UV_MAP_NOT_FOUND' if kind == 'UV' else 'MATERIAL_COLOR_ATTRIBUTE_NOT_FOUND'
            label = 'UV レイヤー' if kind == 'UV' else 'カラー属性'
            _diagnose(
                diagnostics,
                'WARNING',
                code,
                f"マテリアル {material_id} が参照する{label} {name!r} はメッシュ {mesh_id} にありません。",
                material_id=material_id,
                mesh_id=mesh_id,
            )


def restore_material_slots(meshes, objects, materials, diagnostics):
    """メッシュのスロット、面ごとの material_index、オブジェクトの OBJECT リンクを復元する。"""
    for mesh_id, entry in MESH_MATERIAL_SLOTS.items():
        mesh = meshes.get(mesh_id)
        if mesh is None:
            continue
        for slot in entry['slots']:
            mesh.materials.append(_slot_material(materials, slot['material_id'], diagnostics, f"メッシュ {mesh_id}"))
        indices = entry['indices']
        if indices:
            if len(indices) != len(mesh.polygons):
                _diagnose(
                    diagnostics,
                    'WARNING',
                    'MATERIAL_SLOT_NOT_RESTORED',
                    f"メッシュ {mesh_id} の material_index 数が面数と一致しません。",
                    mesh_id=mesh_id,
                )
            else:
                mesh.polygons.foreach_set('material_index', indices)
        _check_material_references(
            mesh,
            mesh_id,
            [slot['material_id'] for slot in entry['slots'] if slot['material_id'] is not None],
            diagnostics,
        )
    for object_id, bindings in OBJECT_MATERIAL_SLOTS.items():
        obj = objects.get(object_id)
        if obj is None:
            continue
        slots = obj.material_slots
        if len(slots) != len(bindings):
            _diagnose(
                diagnostics,
                'WARNING',
                'MATERIAL_SLOT_NOT_RESTORED',
                f"オブジェクト {object_id} のスロット数が一致しません。",
                object_id=object_id,
            )
            continue
        overrides = []
        for index, binding in enumerate(bindings):
            slot = slots[index]
            if binding['link'] == 'OBJECT':
                slot.link = 'OBJECT'
                slot.material = _slot_material(materials, binding['material_id'], diagnostics, f"オブジェクト {object_id}")
                if binding['material_id'] is not None:
                    overrides.append(binding['material_id'])
            elif slot.link != 'DATA':
                slot.link = 'DATA'
        if overrides and obj.data is not None:
            _check_material_references(obj.data, obj.data.get('fbx_to_blender_mesh_id'), overrides, diagnostics)


def restore_materials(meshes, objects, diagnostics):
    """画像、マテリアル、マテリアルスロットを依存順に復元する。"""
    images = create_images(diagnostics)
    materials = create_materials(images, objects, diagnostics)
    restore_material_slots(meshes, objects, materials, diagnostics)
    return {'images': images, 'materials': materials}
'''


def materials_restorable(scene: SceneData) -> bool:
    """抽出済みのマテリアル情報があるか。旧 IR では False。"""
    if any(material.nodes is not None for material in scene.materials):
        return True
    if any(mesh.material_slots for mesh in scene.meshes):
        return True
    return any(obj.material_slot_bindings for obj in scene.objects)


def literal(value: Any, level: int = 0) -> str:
    """JSON 互換の値を安全な Python リテラルへ変換する。"""
    if value is None:
        return "None"
    if isinstance(value, bool):
        return py_bool(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value):
            raise GenerationError("非有限値はコードへ埋め込めません。", code="NON_FINITE_NUMBER")
        return py_float(value)
    if isinstance(value, str):
        return py_str(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(literal(item, level) for item in value) + "]"
    if isinstance(value, dict):
        items = []
        for key, item in value.items():
            if not isinstance(key, str):
                raise GenerationError("辞書キーは文字列である必要があります。", code="INVALID_STRING")
            items.append(f"{py_str(key)}: {literal(item, level)}")
        return "{" + ", ".join(items) + "}"
    raise GenerationError(f"コードへ埋め込めない値です: {type(value).__name__}", code="UNSUPPORTED_TYPE")


def _payload_literal(text: str, level: int) -> str:
    pad = INDENT * (level + 1)
    chunks = [text[index : index + 96] for index in range(0, len(text), 96)]
    if not chunks:
        return "''"
    body = "\n".join(f"{pad}{py_str(chunk)}" for chunk in chunks)
    return "(\n" + body + "\n" + INDENT * level + ")"


def _plain(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {key: _plain(item) for key, item in asdict(value).items()}
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _references(material) -> list[dict[str, str]]:
    refs: list[dict[str, str]] = []
    for node in material.nodes or []:
        if not node.supported:
            continue
        if node.node_type in {"ShaderNodeUVMap", "ShaderNodeNormalMap", "ShaderNodeTangent"}:
            name = node.properties.get("uv_map")
            if name:
                refs.append({"kind": "UV", "name": str(name)})
        elif node.node_type == "ShaderNodeVertexColor":
            name = node.properties.get("layer_name")
            if name:
                refs.append({"kind": "COLOR", "name": str(name)})
    return refs


class MaterialCodeGenerator:
    """マテリアル復元用のデータと関数を生成する。"""

    def generate(self, scene: SceneData) -> str:
        parts: list[str] = []
        payload_lines = ["IMAGE_PAYLOADS = {"]
        for payload in scene.image_payloads:
            payload_lines.append(f"{INDENT}{py_str(payload.payload_id)}: {{")
            payload_lines.append(f"{INDENT * 2}'sha256': {py_str(payload.sha256.lower())},")
            payload_lines.append(f"{INDENT * 2}'encoding': {py_str(payload.encoding)},")
            payload_lines.append(f"{INDENT * 2}'data': {_payload_literal(payload.data, 2)},")
            payload_lines.append(f"{INDENT}}},")
        payload_lines.append("}")
        parts.append("\n".join(payload_lines))

        textures = []
        extra_payloads: list[str] = []
        for texture in scene.textures:
            if texture.status is None and texture.payload_id is None and texture.embedded_data is None:
                continue
            item = _plain(texture)
            item.pop("unsupported", None)
            embedded = item.pop("embedded_data", None)
            if item.get("payload_id") is None and embedded is not None:
                legacy_id = f"legacy-{texture.texture_id}"
                extra_payloads.append(legacy_id)
                item["payload_id"] = legacy_id
            textures.append(item)
        if extra_payloads:
            # 旧形式の embedded_data は生成時にペイロードへ移す。
            legacy_lines = []
            by_id = {texture.texture_id: texture for texture in scene.textures}
            for legacy_id in extra_payloads:
                texture = by_id[legacy_id[len("legacy-") :]]
                raw = base64.b64decode(texture.embedded_data.encode("ascii"), validate=True)
                legacy_lines.append(f"{INDENT}{py_str(legacy_id)}: {{")
                legacy_lines.append(f"{INDENT * 2}'sha256': {py_str(hashlib.sha256(raw).hexdigest())},")
                legacy_lines.append(f"{INDENT * 2}'encoding': 'ORIGINAL_BYTES',")
                legacy_lines.append(f"{INDENT * 2}'data': {_payload_literal(texture.embedded_data, 2)},")
                legacy_lines.append(f"{INDENT}}},")
            payload_lines[-1:-1] = legacy_lines
            parts[0] = "\n".join(payload_lines)

        parts.append(_list_block("TEXTURES", textures))

        materials = []
        references: dict[str, list] = {}
        for material in scene.materials:
            if material.nodes is None:
                continue
            item = _plain(material)
            for key in ("unsupported", "node_tree", "texture_references"):
                item.pop(key, None)
            for node in item["nodes"]:
                node.pop("unsupported", None)
            materials.append(item)
            refs = _references(material)
            if refs:
                references[material.material_id] = refs
        parts.append(_list_block("MATERIALS", materials))
        parts.append(f"MATERIAL_REFERENCES = {literal(references)}")
        parts.append(f"SUPPORTED_SHADER_NODES = frozenset({literal(list(SUPPORTED_SHADER_NODES))})")

        mesh_slots: dict[str, Any] = {}
        for mesh in scene.meshes:
            if mesh.material_slots is None:
                continue
            mesh_slots[mesh.mesh_id] = {
                "slots": [_plain(slot) for slot in mesh.material_slots],
                "indices": [int(index) for index in mesh.material_indices],
            }
        parts.append(f"MESH_MATERIAL_SLOTS = {literal(mesh_slots)}")
        object_slots: dict[str, Any] = {}
        for obj in scene.objects:
            if obj.material_slot_bindings is None:
                continue
            object_slots[obj.object_id] = [_plain(slot) for slot in obj.material_slot_bindings]
        parts.append(f"OBJECT_MATERIAL_SLOTS = {literal(object_slots)}")

        parts.append(TEXTURE_RUNTIME.strip("\n"))
        parts.append(SHADER_NODE_RUNTIME.strip("\n"))
        parts.append(MATERIAL_RUNTIME.strip("\n"))
        return "\n\n\n".join(parts) + "\n"


def _list_block(name: str, items: list[Any]) -> str:
    if not items:
        return f"{name} = []"
    lines = [f"{name} = ["]
    lines.extend(f"{INDENT}{literal(item)}," for item in items)
    lines.append("]")
    return "\n".join(lines)


def generate_material_code(scene: SceneData) -> str:
    return MaterialCodeGenerator().generate(scene)
