"""マテリアル・テクスチャ検証用の独自生成モデル。Blender 内で実行する。"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import bpy


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def png_bytes(width: int, height: int, seed: int = 0, *, alpha: bool = True) -> bytes:
    """独自の PNG を作る。"""
    rows = []
    for y in range(height):
        row = bytearray(b"\x00")
        for x in range(width):
            r = (x * 37 + y * 11 + seed * 53) % 256
            g = (x * 5 + y * 29 + seed * 17) % 256
            b = (x * 13 + y * 3 + seed * 91) % 256
            if alpha:
                a = (x * 19 + y * 7 + 40) % 256
                row.extend((r, g, b, a))
            else:
                row.extend((r, g, b))
        rows.append(bytes(row))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    color_type = 6 if alpha else 2
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(b"".join(rows), 6))
        + chunk(b"IEND", b"")
    )


def write_png(folder: Path, name: str, width: int, height: int, seed: int = 0, *, alpha: bool = True) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_bytes(png_bytes(width, height, seed, alpha=alpha))
    return path


def grid_mesh(name: str, *, uv_names=("UVMap",), color: str | None = None):
    mesh = bpy.data.meshes.new(name)
    verts = []
    for y in range(3):
        for x in range(3):
            verts.append((x - 1.0, y - 1.0, 0.1 * x * y))
    faces = [(0, 1, 4, 3), (1, 2, 5, 4), (3, 4, 7, 6), (4, 5, 8, 7)]
    mesh.from_pydata(verts, [], faces)
    for layer_index, uv_name in enumerate(uv_names):
        layer = mesh.uv_layers.new(name=uv_name)
        for loop in mesh.loops:
            co = mesh.vertices[loop.vertex_index].co
            layer.data[loop.index].uv = ((co.x + 1.0) / 2.0 + 0.1 * layer_index, (co.y + 1.0) / 2.0)
    if color:
        attribute = mesh.color_attributes.new(name=color, type="FLOAT_COLOR", domain="CORNER")
        for index, item in enumerate(attribute.data):
            item.color = ((index % 4) / 3.0, 0.5, 1.0 - (index % 4) / 3.0, 1.0)
    return mesh


def add_object(name: str, mesh, location=(0.0, 0.0, 0.0)):
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    bpy.context.scene.collection.objects.link(obj)
    return obj


def principled(material):
    for node in material.node_tree.nodes:
        if node.bl_idname == "ShaderNodeBsdfPrincipled":
            return node
    raise RuntimeError("Principled BSDF がありません")


def new_material(name: str):
    return bpy.data.materials.new(name)


def image_node(material, image, location=(-400.0, 0.0)):
    node = material.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = image
    node.location = location
    return node


def load_image(path: Path, *, colorspace: str = "sRGB", alpha_mode: str = "STRAIGHT", pack: bool = False):
    image = bpy.data.images.load(str(path), check_existing=False)
    image.colorspace_settings.name = colorspace
    image.alpha_mode = alpha_mode
    if pack:
        image.pack()
    return image


def _sock(sockets, identifier):
    return next(socket for socket in sockets if socket.identifier == identifier)


def link(material, source, target):
    return material.node_tree.links.new(source, target)


def build_solid(folder: Path) -> None:
    mesh = grid_mesh("SolidMesh")
    obj = add_object("Solid", mesh)
    mat = new_material("SolidMat")
    bsdf = principled(mat)
    bsdf.inputs["Base Color"].default_value = (0.2, 0.4, 0.8, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.3
    bsdf.inputs["Roughness"].default_value = 0.25
    bsdf.inputs["IOR"].default_value = 1.45
    bsdf.inputs["Transmission Weight"].default_value = 0.1
    bsdf.inputs["Coat Weight"].default_value = 0.2
    bsdf.inputs["Subsurface Weight"].default_value = 0.05
    bsdf.inputs["Specular IOR Level"].default_value = 0.6
    bsdf.inputs["Anisotropic"].default_value = 0.3
    bsdf.inputs["Sheen Weight"].default_value = 0.15
    bsdf.inputs["Thin Wall"].default_value = True
    bsdf.distribution = "MULTI_GGX"
    bsdf.label = "本体"
    mat.diffuse_color = (0.1, 0.2, 0.3, 0.9)
    mat.metallic = 0.7
    mat.roughness = 0.35
    mat.use_backface_culling = True
    mat.surface_render_method = "BLENDED"
    mesh.materials.append(mat)
    obj.location = (0.0, 0.0, 0.0)


def build_slots(folder: Path) -> None:
    mesh = grid_mesh("SlotMesh")
    first = add_object("SlotA", mesh)
    second = add_object("SlotB", mesh, (3.0, 0.0, 0.0))
    red = new_material("Red")
    principled(red).inputs["Base Color"].default_value = (1.0, 0.0, 0.0, 1.0)
    green = new_material("Green")
    principled(green).inputs["Base Color"].default_value = (0.0, 1.0, 0.0, 1.0)
    blue = new_material("Blue")
    principled(blue).inputs["Base Color"].default_value = (0.0, 0.0, 1.0, 1.0)
    mesh.materials.append(red)
    mesh.materials.append(None)
    mesh.materials.append(green)
    mesh.materials.append(red)
    for index, polygon in enumerate(mesh.polygons):
        polygon.material_index = index
    second.material_slots[1].link = "OBJECT"
    second.material_slots[1].material = blue
    second.material_slots[2].link = "OBJECT"
    second.material_slots[2].material = None
    other = grid_mesh("OtherMesh")
    third = add_object("SlotC", other, (6.0, 0.0, 0.0))
    other.materials.append(green)
    other.materials.append(blue)
    first.name = "SlotA"
    third.name = "SlotC"


def build_textures(folder: Path) -> None:
    base = load_image(write_png(folder, "base.png", 8, 6, 1))
    normal = load_image(write_png(folder, "normal.png", 8, 6, 2), colorspace="Non-Color")
    metal = load_image(write_png(folder, "metal.png", 4, 4, 3, alpha=False), colorspace="Non-Color")
    rough = load_image(write_png(folder, "rough.png", 4, 4, 4, alpha=False), colorspace="Linear Rec.709")
    emission = load_image(write_png(folder, "emit.png", 5, 3, 5))
    alpha = load_image(write_png(folder, "alpha.png", 5, 3, 6), colorspace="Non-Color", alpha_mode="CHANNEL_PACKED")

    mesh = grid_mesh("TexMesh", uv_names=("UVMap", "Detail"))
    add_object("Textured", mesh)
    mat = new_material("TexturedMat")
    tree = mat.node_tree
    bsdf = principled(mat)

    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.uv_map = "Detail"
    uv.location = (-900.0, 100.0)
    mapping = tree.nodes.new("ShaderNodeMapping")
    mapping.location = (-650.0, 100.0)
    mapping.inputs["Location"].default_value = (0.25, -0.5, 0.0)
    mapping.inputs["Rotation"].default_value = (0.0, 0.0, 0.5)
    mapping.inputs["Scale"].default_value = (2.0, 3.0, 1.0)
    link(mat, uv.outputs["UV"], mapping.inputs["Vector"])

    base_node = image_node(mat, base, (-400.0, 300.0))
    base_node.interpolation = "Closest"
    base_node.extension = "MIRROR"
    link(mat, mapping.outputs["Vector"], base_node.inputs["Vector"])
    link(mat, base_node.outputs["Color"], bsdf.inputs["Base Color"])

    normal_node = image_node(mat, normal, (-400.0, 0.0))
    normal_map = tree.nodes.new("ShaderNodeNormalMap")
    normal_map.space = "TANGENT"
    normal_map.uv_map = "UVMap"
    normal_map.inputs["Strength"].default_value = 0.7
    normal_map.location = (-150.0, 0.0)
    link(mat, normal_node.outputs["Color"], normal_map.inputs["Color"])
    link(mat, normal_map.outputs["Normal"], bsdf.inputs["Normal"])

    metal_node = image_node(mat, metal, (-400.0, -300.0))
    metal_node.projection = "BOX"
    metal_node.projection_blend = 0.3
    separate = tree.nodes.new("ShaderNodeSeparateColor")
    separate.location = (-150.0, -300.0)
    link(mat, metal_node.outputs["Color"], separate.inputs["Color"])
    link(mat, separate.outputs["Red"], bsdf.inputs["Metallic"])

    rough_node = image_node(mat, rough, (-400.0, -600.0))
    link(mat, rough_node.outputs["Color"], bsdf.inputs["Roughness"])

    emit_node = image_node(mat, emission, (-400.0, -900.0))
    link(mat, emit_node.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 2.5

    alpha_node = image_node(mat, alpha, (-400.0, -1200.0))
    link(mat, alpha_node.outputs["Alpha"], bsdf.inputs["Alpha"])
    mat.surface_render_method = "BLENDED"
    mesh.materials.append(mat)


def build_nodes(folder: Path) -> None:
    mesh = grid_mesh("NodeMesh", uv_names=("UVMap", "Second"), color="Tint")
    add_object("Nodes", mesh)
    mat = new_material("NodeMat")
    tree = mat.node_tree
    bsdf = principled(mat)
    coord = tree.nodes.new("ShaderNodeTexCoord")
    coord.location = (-1000.0, 0.0)
    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.uv_map = "Second"
    rgb = tree.nodes.new("ShaderNodeRGB")
    rgb.outputs["Color"].default_value = (0.9, 0.1, 0.2, 1.0)
    value = tree.nodes.new("ShaderNodeValue")
    value.outputs["Value"].default_value = 0.35
    math_node = tree.nodes.new("ShaderNodeMath")
    math_node.operation = "MULTIPLY_ADD"
    math_node.use_clamp = True
    math_node.inputs[0].default_value = 0.8
    math_node.inputs[2].default_value = 0.1
    link(mat, value.outputs["Value"], math_node.inputs[1])
    ramp = tree.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.interpolation = "EASE"
    ramp.color_ramp.elements[0].color = (0.0, 0.1, 0.2, 1.0)
    ramp.color_ramp.elements[1].color = (1.0, 0.9, 0.8, 0.7)
    middle = ramp.color_ramp.elements.new(0.4)
    middle.color = (0.5, 0.0, 0.5, 1.0)
    extra = ramp.color_ramp.elements.new(0.75)
    extra.color = (0.2, 0.6, 0.1, 0.4)
    link(mat, math_node.outputs["Value"], ramp.inputs["Fac"])
    vertex = tree.nodes.new("ShaderNodeVertexColor")
    vertex.layer_name = "Tint"
    mix = tree.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY"
    mix.clamp_result = True
    _sock(mix.inputs, "Factor_Float").default_value = 0.65
    link(mat, ramp.outputs["Color"], _sock(mix.inputs, "A_Color"))
    link(mat, vertex.outputs["Color"], _sock(mix.inputs, "B_Color"))
    combine = tree.nodes.new("ShaderNodeCombineColor")
    combine.mode = "HSV"
    link(mat, rgb.outputs["Color"], combine.inputs["Red"])
    attribute = tree.nodes.new("ShaderNodeAttribute")
    attribute.attribute_name = "Tint"
    attribute.attribute_type = "GEOMETRY"
    bump = tree.nodes.new("ShaderNodeBump")
    bump.invert = True
    bump.inputs["Strength"].default_value = 0.4
    bump.inputs["Distance"].default_value = 0.02
    link(mat, attribute.outputs["Fac"], bump.inputs["Height"])
    link(mat, bump.outputs["Normal"], bsdf.inputs["Normal"])
    link(mat, _sock(mix.outputs, "Result_Color"), bsdf.inputs["Base Color"])
    link(mat, combine.outputs["Color"], bsdf.inputs["Emission Color"])
    link(mat, uv.outputs["UV"], bsdf.inputs["Subsurface Radius"])
    frame = tree.nodes.new("NodeFrame")
    frame.name = "Group"
    frame.label = "入力"
    coord.parent = frame
    coord.location = (20.0, -30.0)
    muted = link(mat, coord.outputs["Generated"], bsdf.inputs["Coat Tint"])
    muted.is_muted = True
    output = next(node for node in tree.nodes if node.bl_idname == "ShaderNodeOutputMaterial")
    output.is_active_output = True
    mesh.materials.append(mat)


def build_shared_images(folder: Path) -> None:
    path = write_png(folder, "shared.png", 6, 6, 7)
    shared = load_image(path)
    same_bytes = load_image(path, colorspace="Non-Color", alpha_mode="PREMUL")
    packed = load_image(path, pack=True)
    generated = bpy.data.images.new("Generated", 4, 3, alpha=True)
    generated.pixels.foreach_set([((i * 7) % 11) / 10.0 for i in range(4 * 3 * 4)])
    generated.update()
    floating = bpy.data.images.new("GeneratedFloat", 3, 2, alpha=True, float_buffer=True)
    floating.pixels.foreach_set([2.0 - i * 0.1 for i in range(3 * 2 * 4)])
    floating.update()
    for index, image in enumerate((shared, shared, same_bytes, packed, generated, floating)):
        mesh = grid_mesh(f"SharedMesh{index}")
        add_object(f"Shared{index}", mesh, (index * 3.0, 0.0, 0.0))
        mat = new_material(f"SharedMat{index}")
        node = image_node(mat, image)
        link(mat, node.outputs["Color"], principled(mat).inputs["Base Color"])
        second = image_node(mat, image, (-400.0, -300.0))
        link(mat, second.outputs["Color"], principled(mat).inputs["Emission Color"])
        mesh.materials.append(mat)


def build_missing(folder: Path) -> None:
    mesh = grid_mesh("MissingMesh")
    add_object("Missing", mesh)
    mat = new_material("MissingMat")
    missing = bpy.data.images.new("lost.png", 2, 2)
    missing.source = "FILE"
    missing.filepath = str(folder / "does_not_exist.png")
    node = image_node(mat, missing)
    link(mat, node.outputs["Color"], principled(mat).inputs["Base Color"])
    sequence = bpy.data.images.new("seq", 2, 2)
    sequence.source = "SEQUENCE"
    seq_node = image_node(mat, sequence, (-400.0, -300.0))
    link(mat, seq_node.outputs["Color"], principled(mat).inputs["Emission Color"])
    mesh.materials.append(mat)


def build_unsupported(folder: Path) -> None:
    mesh = grid_mesh("UnsupportedMesh")
    add_object("Unsupported", mesh)
    mat = new_material("UnsupportedMat")
    tree = mat.node_tree
    noise = tree.nodes.new("ShaderNodeTexNoise")
    link(mat, noise.outputs["Color"], principled(mat).inputs["Base Color"])
    uv = tree.nodes.new("ShaderNodeUVMap")
    uv.uv_map = "NoSuchUV"
    link(mat, uv.outputs["UV"], principled(mat).inputs["Subsurface Radius"])
    vertex = tree.nodes.new("ShaderNodeVertexColor")
    vertex.layer_name = "NoSuchColor"
    link(mat, vertex.outputs["Color"], principled(mat).inputs["Emission Color"])
    mesh.materials.append(mat)


def build_perf(folder: Path, sizes: list[int], shared: int = 1) -> None:
    images = []
    for index, size in enumerate(sizes):
        images.append(load_image(write_png(folder, f"perf_{size}_{index}.png", size, size, index)))
    for index in range(max(shared, len(images))):
        image = images[index % len(images)]
        mesh = grid_mesh(f"PerfMesh{index}")
        add_object(f"Perf{index}", mesh, (index * 3.0, 0.0, 0.0))
        mat = new_material(f"PerfMat{index}")
        node = image_node(mat, image)
        link(mat, node.outputs["Color"], principled(mat).inputs["Base Color"])
        mesh.materials.append(mat)


BUILDERS = {
    "solid": build_solid,
    "slots": build_slots,
    "textures": build_textures,
    "nodes": build_nodes,
    "shared": build_shared_images,
    "missing": build_missing,
    "unsupported": build_unsupported,
}


def build_kind(kind: str, folder: Path) -> None:
    BUILDERS[kind](folder)
