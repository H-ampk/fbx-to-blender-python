"""UV、法線、カラー属性の検証用モデルを Blender 上で独自生成する。

第三者モデルは使わない。--output を指定した場合は FBX へ書き出す。
"""

from __future__ import annotations

import argparse
import math
import random
import sys

import bpy
from mathutils import Vector


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _object(mesh, name: str, location=(0.0, 0.0, 0.0)):
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    bpy.context.scene.collection.objects.link(obj)
    return obj


def _mixed_mesh(name: str):
    """三角形、四角形、N-gon を含む折れ曲がったメッシュ。"""
    vertices = [
        (0.0, 0.0, 0.0),
        (1.0, 0.0, 0.0),
        (2.0, 0.0, 0.2),
        (0.0, 1.0, 0.0),
        (1.0, 1.0, 0.1),
        (2.0, 1.0, 0.4),
        (0.0, 2.0, 0.3),
        (1.0, 2.0, 0.2),
        (2.5, 2.0, 0.0),
        (3.0, 1.0, -0.3),
        (1.5, 3.0, 0.5),
    ]
    edges = [
        (0, 1), (1, 2), (3, 4), (4, 5), (0, 3), (1, 4), (2, 5),
        (3, 6), (4, 7), (6, 7), (2, 9), (9, 8), (8, 5), (7, 10), (10, 8), (6, 10),
    ]
    faces = [
        (0, 1, 4, 3),
        (1, 2, 5, 4),
        (3, 4, 7, 6),
        (2, 9, 8, 5),
        (6, 7, 10),
        (7, 4, 5, 8, 10),
    ]
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, edges, faces)
    mesh.update()
    return mesh


def _set_uv(layer, values) -> None:
    flat = []
    for u, v in values:
        flat.extend((u, v))
    layer.data.foreach_set("uv", flat)


def _add_uv(mesh, name: str, *, offset: float = 0.0, seam_split: bool = False):
    layer = mesh.uv_layers.new(name=name)
    values = []
    for polygon in mesh.polygons:
        for corner, loop_index in enumerate(range(polygon.loop_start, polygon.loop_start + polygon.loop_total)):
            vertex = mesh.vertices[mesh.loops[loop_index].vertex_index].co
            u = vertex.x * 0.5 + offset
            v = vertex.y * 0.5 - offset
            if seam_split and polygon.index % 2 == 1:
                u += 1.5
                v -= 0.75
            values.append((u, v))
    _set_uv(layer, values)
    return layer


def _add_color(mesh, name: str, data_type: str, domain: str, *, seed: int = 0):
    attribute = mesh.color_attributes.new(name=name, type=data_type, domain=domain)
    rng = random.Random(seed)
    flat = []
    for _ in range(len(attribute.data)):
        flat.extend((rng.random(), rng.random(), rng.random(), rng.choice((0.0, 0.25, 0.5, 1.0))))
    attribute.data.foreach_set("color", flat)
    return attribute


def _custom_normals(mesh, *, seed: int = 7) -> None:
    rng = random.Random(seed)
    normals = []
    for _ in mesh.loops:
        normals.append(Vector((rng.uniform(-0.6, 0.6), rng.uniform(-0.6, 0.6), rng.uniform(0.4, 1.0))).normalized())
    mesh.normals_split_custom_set(normals)


def build_uv() -> None:
    plain = _mixed_mesh("NoUV")
    _object(plain, "NoUV")

    single = _mixed_mesh("SingleUV")
    _add_uv(single, "UVMap")
    _object(single, "SingleUV", (3.0, 0.0, 0.0))

    multi = _mixed_mesh("MultiUV")
    _add_uv(multi, "Base", seam_split=True)
    outside = multi.uv_layers.new(name="Outside")
    values = []
    for index in range(len(multi.loops)):
        values.append((-2.5 + index * 0.37, 3.25 - index * 0.11))
    values[1] = values[0]
    _set_uv(outside, values)
    _add_uv(multi, "ライトマップ", offset=0.125)
    multi.uv_layers.active_index = 2
    multi.uv_layers.active_render_index = 1
    multi.edges[5].use_seam = True
    multi.edges[8].use_seam = True
    multi.edges[0].use_seam = True
    _object(multi, "MultiUV", (6.0, 0.0, 0.0))


def build_normals() -> None:
    flat = _mixed_mesh("Flat")
    for polygon in flat.polygons:
        polygon.use_smooth = False
    _object(flat, "Flat")

    smooth = _mixed_mesh("Smooth")
    for polygon in smooth.polygons:
        polygon.use_smooth = True
    _object(smooth, "Smooth", (3.0, 0.0, 0.0))

    mixed = _mixed_mesh("Mixed")
    for polygon in mixed.polygons:
        polygon.use_smooth = polygon.index % 2 == 0
    _object(mixed, "Mixed", (6.0, 0.0, 0.0))

    sharp = _mixed_mesh("Sharp")
    for polygon in sharp.polygons:
        polygon.use_smooth = True
    for index in (5, 8, 3):
        sharp.edges[index].use_edge_sharp = True
    _object(sharp, "Sharp", (9.0, 0.0, 0.0))

    custom = _mixed_mesh("Custom")
    for polygon in custom.polygons:
        polygon.use_smooth = polygon.index != 3
    custom.edges[1].use_edge_sharp = True
    _custom_normals(custom)
    _object(custom, "Custom", (12.0, 0.0, 0.0))

    negative = _object(custom, "NegativeScale", (15.0, 0.0, 0.0))
    negative.scale = (-1.0, 1.5, -0.75)

    smooth_negative = _object(smooth, "NegativeSmooth", (18.0, 0.0, 0.0))
    smooth_negative.scale = (-2.0, 1.0, 1.0)


def build_colors() -> None:
    plain = _mixed_mesh("NoColor")
    _object(plain, "NoColor")

    colors = _mixed_mesh("Colors")
    _add_color(colors, "FloatPoint", "FLOAT_COLOR", "POINT", seed=1)
    _add_color(colors, "FloatCorner", "FLOAT_COLOR", "CORNER", seed=2)
    _add_color(colors, "BytePoint", "BYTE_COLOR", "POINT", seed=3)
    _add_color(colors, "ByteCorner", "BYTE_COLOR", "CORNER", seed=4)
    _add_color(colors, "頂点カラー", "FLOAT_COLOR", "CORNER", seed=5)
    hdr = colors.color_attributes["FloatPoint"]
    hdr.data.foreach_set("color", [-0.5, 1.75, 0.3, 0.9] * len(hdr.data))
    colors.color_attributes.active_color_index = 3
    colors.color_attributes.render_color_index = 4
    _object(colors, "Colors", (3.0, 0.0, 0.0))


def build_combined() -> None:
    root = bpy.data.objects.new("Root", None)
    root.location = (0.5, -1.0, 0.25)
    root.rotation_euler = (0.0, 0.0, math.radians(30.0))
    bpy.context.scene.collection.objects.link(root)

    mesh = _mixed_mesh("Combined")
    _add_uv(mesh, "UVMap", seam_split=True)
    _add_uv(mesh, "Second", offset=0.3)
    mesh.uv_layers.active_index = 1
    mesh.uv_layers.active_render_index = 0
    mesh.edges[5].use_seam = True
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    mesh.edges[8].use_edge_sharp = True
    _custom_normals(mesh, seed=11)
    _add_color(mesh, "Col", "BYTE_COLOR", "CORNER", seed=8)
    _add_color(mesh, "Tint", "FLOAT_COLOR", "POINT", seed=9)
    mesh.color_attributes.active_color_index = 1
    mesh.color_attributes.render_color_index = 0

    first = _object(mesh, "SharedA", (1.0, 0.0, 0.0))
    first.parent = root
    second = _object(mesh, "SharedB", (4.0, 1.0, 0.0))
    second.parent = root
    second.scale = (-1.0, 1.0, 2.0)
    second.rotation_euler = (0.2, 0.0, 0.4)

    twin = mesh.copy()
    twin.name = "Twin"
    third = _object(twin, "TwinObject", (7.0, 0.0, 0.0))
    third.parent = first


def build_grid(size: int = 201) -> None:
    vertices = [(float(x), float(y), 0.1 * math.sin(x * 0.1) * math.cos(y * 0.1)) for y in range(size) for x in range(size)]
    faces = []
    for y in range(size - 1):
        for x in range(size - 1):
            a = y * size + x
            faces.append((a, a + 1, a + size + 1, a + size))
    mesh = bpy.data.meshes.new("Grid")
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    layer = mesh.uv_layers.new(name="UVMap")
    flat = []
    for loop in mesh.loops:
        co = mesh.vertices[loop.vertex_index].co
        flat.extend((co.x / (size - 1), co.y / (size - 1)))
    layer.data.foreach_set("uv", flat)
    for polygon in mesh.polygons:
        polygon.use_smooth = True
    color = mesh.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="CORNER")
    values = []
    for loop in mesh.loops:
        co = mesh.vertices[loop.vertex_index].co
        values.extend((co.x / size, co.y / size, 0.5, 1.0))
    color.data.foreach_set("color", values)
    _object(mesh, "Grid")


BUILDERS = {
    "uv": build_uv,
    "normals": build_normals,
    "colors": build_colors,
    "combined": build_combined,
    "grid": build_grid,
}


def build_kind(kind: str) -> None:
    BUILDERS[kind]()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", choices=sorted(BUILDERS), required=True)
    parser.add_argument("--output", required=True)
    parsed = parser.parse_args(blender_args())
    clear_scene()
    build_kind(parsed.kind)
    bpy.ops.export_scene.fbx(filepath=parsed.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
