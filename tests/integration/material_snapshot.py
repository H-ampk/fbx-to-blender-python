"""マテリアル比較用のスナップショット。変換ツールには依存しない。"""

from __future__ import annotations

import array
import hashlib
import os


def _value(value):
    if isinstance(value, (bool, int, float, str)):
        return value
    try:
        return [float(item) for item in value]
    except TypeError:
        return repr(value)


def _socket(socket):
    data = {"identifier": socket.identifier, "name": socket.name, "type": socket.type}
    if hasattr(socket, "default_value"):
        data["value"] = _value(socket.default_value)
    return data


NODE_SETTINGS = (
    "distribution", "subsurface_method", "target", "is_active_output", "interpolation", "extension",
    "projection", "projection_blend", "space", "uv_map", "convention", "invert", "from_instancer",
    "vector_type", "operation", "use_clamp", "data_type", "factor_mode", "blend_type", "clamp_factor",
    "clamp_result", "mode", "attribute_type", "attribute_name", "layer_name",
)


def _node(node, image_groups):
    data = {
        "type": node.bl_idname,
        "name": node.name,
        "label": node.label,
        "location": [float(node.location[0]), float(node.location[1])],
        "mute": bool(node.mute),
        "parent": node.parent.name if node.parent is not None else None,
        "inputs": [_socket(socket) for socket in node.inputs],
        "outputs": [_socket(socket) for socket in node.outputs],
        "settings": {key: _value(getattr(node, key)) for key in NODE_SETTINGS if hasattr(node, key)},
    }
    image = getattr(node, "image", None)
    if image is not None:
        data["image"] = image_groups.setdefault(int(image.as_pointer()), len(image_groups))
    if node.bl_idname == "ShaderNodeValToRGB":
        ramp = node.color_ramp
        data["ramp"] = {
            "interpolation": ramp.interpolation,
            "color_mode": ramp.color_mode,
            "elements": [[float(e.position), [float(c) for c in e.color]] for e in ramp.elements],
        }
    return data


def _image(image):
    packed = image.packed_file
    pixels = []
    width, height = int(image.size[0]), int(image.size[1])
    if width and height and image.has_data and not os.environ.get("MATERIAL_SKIP_PIXELS"):
        buffer = array.array("f", bytes(16 * width * height))
        image.pixels.foreach_get(buffer)
        pixels = list(buffer)
    return {
        "name": image.name,
        "source": image.source,
        "size": [width, height],
        "colorspace": image.colorspace_settings.name,
        "alpha_mode": image.alpha_mode,
        "packed": packed is not None,
        "packed_sha256": hashlib.sha256(bytes(packed.data)).hexdigest() if packed is not None else None,
        "filepath": image.filepath,
        "pixels": pixels,
    }


def material_snapshot(objects) -> dict:
    material_groups: dict[int, int] = {}
    image_groups: dict[int, int] = {}
    materials: dict[str, dict] = {}
    images: dict[str, dict] = {}
    object_slots = {}
    mesh_info = {}

    def material_group(material):
        if material is None:
            return None
        key = int(material.as_pointer())
        if key not in material_groups:
            material_groups[key] = len(material_groups)
            tree = material.node_tree
            materials[str(material_groups[key])] = {
                "name": material.name,
                "diffuse_color": [float(c) for c in material.diffuse_color],
                "metallic": float(material.metallic),
                "roughness": float(material.roughness),
                "use_backface_culling": bool(material.use_backface_culling),
                "surface_render_method": str(material.surface_render_method),
                "nodes": [_node(node, image_groups) for node in tree.nodes] if tree is not None else [],
                "links": [
                    [link.from_node.name, link.from_socket.identifier, link.to_node.name, link.to_socket.identifier, bool(link.is_muted)]
                    for link in tree.links
                ] if tree is not None else [],
            }
            if tree is not None:
                for node in tree.nodes:
                    image = getattr(node, "image", None)
                    if image is not None:
                        group = str(image_groups[int(image.as_pointer())])
                        if group not in images:
                            images[group] = _image(image)
        return material_groups[key]

    for obj in objects:
        if obj.type != "MESH" or obj.data is None:
            continue
        mesh = obj.data
        object_slots[obj.name] = [[slot.link, material_group(slot.material)] for slot in obj.material_slots]
        mesh_info[obj.name] = {
            "slots": [material_group(material) for material in mesh.materials],
            "indices": [int(polygon.material_index) for polygon in mesh.polygons],
            "mesh_pointer": int(mesh.as_pointer()),
        }
    # メッシュ共有は相対的なグループへ置き換える。
    groups: dict[int, int] = {}
    for info in mesh_info.values():
        info["mesh_group"] = groups.setdefault(info.pop("mesh_pointer"), len(groups))
    return {"materials": materials, "images": images, "object_slots": object_slots, "meshes": mesh_info}
