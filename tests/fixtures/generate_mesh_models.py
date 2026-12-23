"""メッシュ抽出テスト用の独自モデルを Blender 内で生成する。

第三者モデルは使わない。生成した FBX は一時ディレクトリへ書き出す。
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Euler, Quaternion


KINDS = [
    "cube",
    "sphere",
    "plane",
    "triangle",
    "quad",
    "ngon",
    "isolated_verts",
    "isolated_edges",
    "empty",
    "multi",
    "parent",
    "shared",
    "independent_same_shape",
    "japanese",
    "transforms",
    "quaternion",
    "negative_scale",
    "nonuniform",
    "parent_transform",
    "smooth",
    "unsupported",
    "large",
    "suffix",
]


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", required=True, choices=KINDS)
    parser.add_argument("--output")
    parser.add_argument("--keep-scene", action="store_true")
    return parser.parse_args(blender_args())


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def link_object(obj: bpy.types.Object) -> bpy.types.Object:
    bpy.context.collection.objects.link(obj)
    return obj


def mesh_from_pydata(
    name: str,
    vertices: list[tuple[float, float, float]],
    edges: list[tuple[int, int]],
    faces: list[tuple[int, ...] | list[int]],
) -> bpy.types.Mesh:
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, edges, faces)
    mesh.update()
    return mesh


def add_mesh_object(
    name: str,
    mesh: bpy.types.Mesh,
    *,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bpy.types.Object:
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    return link_object(obj)


def cube_geometry() -> tuple[list[tuple[float, float, float]], list[tuple[int, int]], list[tuple[int, ...]]]:
    vertices = [
        (-1.0, -1.0, -1.0),
        (1.0, -1.0, -1.0),
        (1.0, 1.0, -1.0),
        (-1.0, 1.0, -1.0),
        (-1.0, -1.0, 1.0),
        (1.0, -1.0, 1.0),
        (1.0, 1.0, 1.0),
        (-1.0, 1.0, 1.0),
    ]
    faces = [
        (0, 1, 2, 3),
        (4, 7, 6, 5),
        (0, 4, 5, 1),
        (1, 5, 6, 2),
        (2, 6, 7, 3),
        (3, 7, 4, 0),
    ]
    return vertices, [], faces


def sphere_geometry(
    segments: int = 8,
    rings: int = 6,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int]], list[tuple[int, ...]]]:
    vertices: list[tuple[float, float, float]] = [(0.0, 0.0, 1.0)]
    for ring in range(1, rings):
        phi = math.pi * ring / rings
        z = math.cos(phi)
        radius = math.sin(phi)
        for seg in range(segments):
            theta = 2.0 * math.pi * seg / segments
            vertices.append((radius * math.cos(theta), radius * math.sin(theta), z))
    vertices.append((0.0, 0.0, -1.0))
    faces: list[tuple[int, ...]] = []
    for seg in range(segments):
        faces.append((0, 1 + seg, 1 + (seg + 1) % segments))
    for ring in range(rings - 2):
        for seg in range(segments):
            a = 1 + ring * segments + seg
            b = 1 + ring * segments + (seg + 1) % segments
            c = 1 + (ring + 1) * segments + (seg + 1) % segments
            d = 1 + (ring + 1) * segments + seg
            faces.append((a, d, c, b))
    south = len(vertices) - 1
    last_ring = 1 + (rings - 2) * segments
    for seg in range(segments):
        faces.append((south, last_ring + (seg + 1) % segments, last_ring + seg))
    return vertices, [], faces


def build_kind(kind: str) -> None:
    builders = {
        "cube": _build_cube,
        "sphere": _build_sphere,
        "plane": _build_plane,
        "triangle": _build_triangle,
        "quad": _build_quad,
        "ngon": _build_ngon,
        "isolated_verts": _build_isolated_verts,
        "isolated_edges": _build_isolated_edges,
        "empty": _build_empty,
        "multi": _build_multi,
        "parent": _build_parent,
        "shared": _build_shared,
        "independent_same_shape": _build_independent_same_shape,
        "japanese": _build_japanese,
        "transforms": _build_transforms,
        "quaternion": _build_quaternion,
        "negative_scale": _build_negative_scale,
        "nonuniform": _build_nonuniform,
        "parent_transform": _build_parent_transform,
        "smooth": _build_smooth,
        "unsupported": _build_unsupported,
        "large": _build_large,
        "suffix": _build_suffix,
    }
    builders[kind]()
    bpy.context.view_layer.update()


def _build_cube() -> None:
    vertices, edges, faces = cube_geometry()
    add_mesh_object("Cube", mesh_from_pydata("CubeMesh", vertices, edges, faces))


def _build_sphere() -> None:
    vertices, edges, faces = sphere_geometry()
    add_mesh_object("Sphere", mesh_from_pydata("SphereMesh", vertices, edges, faces))


def _build_plane() -> None:
    add_mesh_object(
        "Plane",
        mesh_from_pydata(
            "PlaneMesh",
            [(-1.0, -1.0, 0.0), (1.0, -1.0, 0.0), (1.0, 1.0, 0.0), (-1.0, 1.0, 0.0)],
            [],
            [(0, 1, 2, 3)],
        ),
    )


def _build_triangle() -> None:
    add_mesh_object(
        "Triangle",
        mesh_from_pydata(
            "TriangleMesh",
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
            [],
            [(0, 1, 2)],
        ),
    )


def _build_quad() -> None:
    add_mesh_object(
        "Quad",
        mesh_from_pydata(
            "QuadMesh",
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)],
            [],
            [(0, 1, 2, 3)],
        ),
    )


def _build_ngon() -> None:
    add_mesh_object(
        "Ngon",
        mesh_from_pydata(
            "NgonMesh",
            [
                (0.0, 0.0, 0.0),
                (1.0, 0.0, 0.0),
                (1.5, 0.8, 0.0),
                (0.5, 1.4, 0.0),
                (-0.5, 0.8, 0.0),
            ],
            [],
            [(0, 1, 2, 3, 4)],
        ),
    )


def _build_isolated_verts() -> None:
    add_mesh_object(
        "IsolatedVerts",
        mesh_from_pydata(
            "IsolatedVertsMesh",
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (3.0, 3.0, 3.0)],
            [],
            [(0, 1, 2)],
        ),
    )


def _build_isolated_edges() -> None:
    add_mesh_object(
        "IsolatedEdges",
        mesh_from_pydata(
            "IsolatedEdgesMesh",
            [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (2.0, 0.0, 0.0), (2.0, 1.0, 0.0)],
            [(3, 4)],
            [(0, 1, 2)],
        ),
    )


def _build_empty() -> None:
    add_mesh_object("EmptyMeshObject", mesh_from_pydata("EmptyMesh", [], [], []))


def _build_multi() -> None:
    vertices, edges, faces = cube_geometry()
    add_mesh_object("MeshA", mesh_from_pydata("MeshAData", vertices, edges, faces))
    add_mesh_object(
        "MeshB",
        mesh_from_pydata("MeshBData", vertices, edges, faces),
        location=(3.0, 0.0, 0.0),
    )


def _build_parent() -> None:
    vertices, edges, faces = cube_geometry()
    parent = add_mesh_object("ParentCube", mesh_from_pydata("ParentMesh", vertices, edges, faces))
    child = add_mesh_object(
        "ChildCube",
        mesh_from_pydata("ChildMesh", vertices, edges, faces),
        location=(0.0, 0.0, 2.0),
    )
    child.parent = parent


def _build_shared() -> None:
    vertices, edges, faces = cube_geometry()
    mesh = mesh_from_pydata("SharedMesh", vertices, edges, faces)
    add_mesh_object("SharedA", mesh)
    add_mesh_object("SharedB", mesh, location=(3.0, 0.0, 0.0))


def _build_independent_same_shape() -> None:
    vertices, edges, faces = cube_geometry()
    add_mesh_object("SameA", mesh_from_pydata("SameMesh", vertices, edges, faces))
    add_mesh_object(
        "SameB",
        mesh_from_pydata("SameMesh", vertices, edges, faces),
        location=(3.0, 0.0, 0.0),
    )


def _build_japanese() -> None:
    vertices, edges, faces = cube_geometry()
    add_mesh_object("立方体オブジェクト", mesh_from_pydata("立方体メッシュ", vertices, edges, faces))


def _build_transforms() -> None:
    vertices, edges, faces = cube_geometry()
    obj = add_mesh_object("Transformed", mesh_from_pydata("TransformedMesh", vertices, edges, faces))
    obj.location = (1.25, -2.5, 0.75)
    obj.rotation_euler = Euler((0.1, 0.2, 0.3))
    obj.scale = (1.5, 1.5, 1.5)


def _build_quaternion() -> None:
    vertices, edges, faces = cube_geometry()
    obj = add_mesh_object("QuatCube", mesh_from_pydata("QuatMesh", vertices, edges, faces))
    obj.rotation_mode = "QUATERNION"
    obj.rotation_quaternion = Quaternion((0.9238795325112867, 0.0, 0.0, 0.3826834323650898))


def _build_negative_scale() -> None:
    vertices, edges, faces = cube_geometry()
    obj = add_mesh_object("NegScale", mesh_from_pydata("NegScaleMesh", vertices, edges, faces))
    obj.scale = (-1.0, 1.0, 1.0)


def _build_nonuniform() -> None:
    vertices, edges, faces = cube_geometry()
    obj = add_mesh_object("NonUniform", mesh_from_pydata("NonUniformMesh", vertices, edges, faces))
    obj.scale = (2.0, 0.5, 1.25)


def _build_parent_transform() -> None:
    vertices, edges, faces = cube_geometry()
    parent = add_mesh_object("ParentXform", mesh_from_pydata("ParentXformMesh", vertices, edges, faces))
    parent.location = (1.0, 2.0, 3.0)
    parent.rotation_euler = Euler((0.0, 0.0, 0.4))
    parent.scale = (1.2, 1.2, 1.2)
    child = add_mesh_object(
        "ChildXform",
        mesh_from_pydata("ChildXformMesh", vertices, edges, faces),
        location=(0.0, 0.0, 2.0),
    )
    child.parent = parent
    child.rotation_euler = Euler((0.3, 0.0, 0.0))


def _build_smooth() -> None:
    vertices, edges, faces = cube_geometry()
    mesh = mesh_from_pydata("SmoothMesh", vertices, edges, faces)
    for index, polygon in enumerate(mesh.polygons):
        polygon.use_smooth = index % 2 == 0
    add_mesh_object("SmoothCube", mesh)


def _build_unsupported() -> None:
    vertices, edges, faces = cube_geometry()
    mesh = mesh_from_pydata("UnsupportedMesh", vertices, edges, faces)
    mesh.uv_layers.new(name="UVMap")
    obj = add_mesh_object("UnsupportedCube", mesh)
    material = bpy.data.materials.new("UnsupportedMat")
    obj.data.materials.append(material)
    modifier = obj.modifiers.new(name="Subsurf", type="SUBSURF")
    modifier.levels = 1
    arm_data = bpy.data.armatures.new("UnsupportedArmatureData")
    arm_obj = bpy.data.objects.new("UnsupportedArmature", arm_data)
    link_object(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    bone = arm_data.edit_bones.new("RootBone")
    bone.head = (0.0, 0.0, 0.0)
    bone.tail = (0.0, 0.0, 1.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    camera = bpy.data.objects.new("UnsupportedCamera", bpy.data.cameras.new("UnsupportedCameraData"))
    link_object(camera)
    light = bpy.data.objects.new("UnsupportedLight", bpy.data.lights.new("UnsupportedLightData", type="POINT"))
    link_object(light)


def _build_large() -> None:
    size = 200
    vertices: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int, int]] = []
    for y in range(size + 1):
        for x in range(size + 1):
            vertices.append((float(x), float(y), 0.0))
    stride = size + 1
    for y in range(size):
        for x in range(size):
            a = y * stride + x
            faces.append((a, a + 1, a + 1 + stride, a + stride))
    add_mesh_object("LargeGrid", mesh_from_pydata("LargeGridMesh", vertices, [], faces))


def _build_suffix() -> None:
    vertices, edges, faces = cube_geometry()
    add_mesh_object("Cube.001", mesh_from_pydata("CubeMesh.001", vertices, edges, faces))


def export_fbx(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    object_types = {obj.type for obj in bpy.data.objects}
    result = bpy.ops.export_scene.fbx(
        filepath=str(path),
        use_selection=False,
        object_types=object_types or {"MESH"},
        add_leaf_bones=False,
        bake_space_transform=False,
        axis_forward="-Z",
        axis_up="Y",
        use_mesh_modifiers=False,
        mesh_smooth_type="FACE",
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"FBX export failed: {result}")


def main() -> int:
    parsed = parse_args()
    if not parsed.keep_scene:
        clear_scene()
    build_kind(parsed.kind)
    if parsed.output:
        export_fbx(Path(parsed.output))
        print(f"exported {parsed.kind} -> {parsed.output}")
    else:
        print(f"built {parsed.kind}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
