"""Blender 内で独自テストモデルを生成し、FBX 往復結果を JSON に書き出す。

実行例:
    blender --background --factory-startup --python tests/fixtures/generate_test_model.py -- --output model.fbx --report report.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import bpy
from mathutils import Euler


TOLERANCE = 1e-4


def blender_args(argv: list[str] | None = None) -> list[str]:
    args = list(sys.argv if argv is None else argv)
    if "--" in args:
        return args[args.index("--") + 1 :]
    return args[1:]


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="独自テストモデルの FBX 往復検証")
    parser.add_argument("--output", required=True, help="出力 FBX パス")
    parser.add_argument("--report", required=True, help="比較結果 JSON パス")
    return parser.parse_args(blender_args() if argv is None else argv)


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def ensure_uv(mesh: bpy.types.Mesh) -> None:
    if not mesh.uv_layers:
        mesh.uv_layers.new(name="UVMap")
    uv_layer = mesh.uv_layers.active.data
    for poly in mesh.polygons:
        for loop_index in poly.loop_indices:
            vertex = mesh.vertices[mesh.loops[loop_index].vertex_index].co
            uv_layer[loop_index].uv = (vertex.x, vertex.y)


def make_material(name: str, color: tuple[float, float, float, float]) -> bpy.types.Material:
    material = bpy.data.materials.new(name=name)
    material.diffuse_color = color
    return material


def add_mesh_object(
    name: str,
    verts: list[tuple[float, float, float]],
    faces: list[tuple[int, ...]],
    location: tuple[float, float, float],
    rotation: tuple[float, float, float],
    scale: tuple[float, float, float],
    material: bpy.types.Material,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(verts, [], faces)
    mesh.update()
    ensure_uv(mesh)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    obj.rotation_euler = Euler(rotation)
    obj.scale = scale
    obj.data.materials.append(material)
    bpy.context.collection.objects.link(obj)
    return obj


def cube_data() -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    verts = [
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
    return verts, faces


def uv_sphere_data(
    segments: int = 8, rings: int = 6
) -> tuple[list[tuple[float, float, float]], list[tuple[int, ...]]]:
    verts: list[tuple[float, float, float]] = [(0.0, 0.0, 1.0)]
    for ring in range(1, rings):
        phi = math.pi * ring / rings
        z = math.cos(phi)
        radius = math.sin(phi)
        for seg in range(segments):
            theta = 2.0 * math.pi * seg / segments
            verts.append((radius * math.cos(theta), radius * math.sin(theta), z))
    verts.append((0.0, 0.0, -1.0))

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
    south = len(verts) - 1
    last_ring = 1 + (rings - 2) * segments
    for seg in range(segments):
        faces.append((south, last_ring + (seg + 1) % segments, last_ring + seg))
    return verts, faces


def snapshot_scene() -> dict:
    objects = []
    for obj in sorted(bpy.data.objects, key=lambda item: item.name):
        mesh_info = None
        if obj.type == "MESH" and obj.data is not None:
            mesh = obj.data
            uv_values: list[list[float]] = []
            uv_name = None
            if mesh.uv_layers:
                active = mesh.uv_layers.active or mesh.uv_layers[0]
                uv_name = active.name
                uv_values = [[float(loop.uv.x), float(loop.uv.y)] for loop in active.data]
            mesh_info = {
                "vertices": len(mesh.vertices),
                "edges": len(mesh.edges),
                "faces": len(mesh.polygons),
                "materials": [slot.material.name if slot.material else None for slot in obj.material_slots],
                "uv_layers": [layer.name for layer in mesh.uv_layers],
                "uv_name": uv_name,
                "uv_count": len(uv_values),
                "uv_values": uv_values,
            }
        objects.append(
            {
                "name": obj.name,
                "type": obj.type,
                "parent": obj.parent.name if obj.parent else None,
                "location": [float(value) for value in obj.location],
                "rotation_euler": [float(value) for value in obj.rotation_euler],
                "scale": [float(value) for value in obj.scale],
                "matrix_world": [[float(value) for value in row] for row in obj.matrix_world],
                "mesh": mesh_info,
            }
        )
    return {
        "blender": bpy.app.version_string,
        "object_count": len(bpy.data.objects),
        "mesh_count": sum(1 for obj in bpy.data.objects if obj.type == "MESH"),
        "material_count": len([mat for mat in bpy.data.materials if mat.users > 0]),
        "objects": objects,
    }


def almost_equal(left: float, right: float, tolerance: float = TOLERANCE) -> bool:
    return abs(left - right) <= tolerance


def compare_snapshots(before: dict, after: dict) -> list[dict]:
    diffs: list[dict] = []
    for key in ("object_count", "mesh_count", "material_count"):
        if before[key] != after[key]:
            diffs.append({"field": key, "before": before[key], "after": after[key]})

    before_map = {obj["name"]: obj for obj in before["objects"]}
    after_map = {obj["name"]: obj for obj in after["objects"]}
    if set(before_map) != set(after_map):
        diffs.append({"field": "object_names", "before": sorted(before_map), "after": sorted(after_map)})

    for name in sorted(set(before_map) & set(after_map)):
        left = before_map[name]
        right = after_map[name]
        if left["parent"] != right["parent"]:
            diffs.append({"field": f"{name}.parent", "before": left["parent"], "after": right["parent"]})
        for attr in ("location", "rotation_euler", "scale"):
            for index, (lv, rv) in enumerate(zip(left[attr], right[attr])):
                if not almost_equal(lv, rv):
                    diffs.append({"field": f"{name}.{attr}[{index}]", "before": lv, "after": rv})
        for row_index, (left_row, right_row) in enumerate(zip(left["matrix_world"], right["matrix_world"])):
            for col_index, (lv, rv) in enumerate(zip(left_row, right_row)):
                if not almost_equal(lv, rv):
                    diffs.append(
                        {
                            "field": f"{name}.matrix_world[{row_index}][{col_index}]",
                            "before": lv,
                            "after": rv,
                        }
                    )
        if left["mesh"] and right["mesh"]:
            for mesh_key in ("vertices", "edges", "faces", "uv_count"):
                if left["mesh"][mesh_key] != right["mesh"][mesh_key]:
                    diffs.append(
                        {
                            "field": f"{name}.mesh.{mesh_key}",
                            "before": left["mesh"][mesh_key],
                            "after": right["mesh"][mesh_key],
                        }
                    )
            for mesh_key in ("materials", "uv_layers"):
                if left["mesh"][mesh_key] != right["mesh"][mesh_key]:
                    diffs.append(
                        {
                            "field": f"{name}.mesh.{mesh_key}",
                            "before": left["mesh"][mesh_key],
                            "after": right["mesh"][mesh_key],
                        }
                    )
            for index, (left_uv, right_uv) in enumerate(
                zip(left["mesh"]["uv_values"], right["mesh"]["uv_values"])
            ):
                if not almost_equal(left_uv[0], right_uv[0]) or not almost_equal(left_uv[1], right_uv[1]):
                    diffs.append(
                        {
                            "field": f"{name}.mesh.uv[{index}]",
                            "before": left_uv,
                            "after": right_uv,
                        }
                    )
                    break
        elif left["mesh"] or right["mesh"]:
            diffs.append({"field": f"{name}.mesh", "before": bool(left["mesh"]), "after": bool(right["mesh"])})
    return diffs


def build_model() -> None:
    clear_scene()
    cube_mat = make_material("CubeMat", (0.8, 0.2, 0.2, 1.0))
    sphere_mat = make_material("SphereMat", (0.2, 0.4, 0.9, 1.0))
    child_mat = make_material("ChildMat", (0.2, 0.8, 0.3, 1.0))
    cube_verts, cube_faces = cube_data()
    sphere_verts, sphere_faces = uv_sphere_data()

    cube = add_mesh_object(
        "TestCube",
        cube_verts,
        cube_faces,
        location=(1.5, -0.5, 0.25),
        rotation=(0.1, 0.2, 0.3),
        scale=(1.2, 0.8, 1.1),
        material=cube_mat,
    )
    add_mesh_object(
        "TestSphere",
        sphere_verts,
        sphere_faces,
        location=(-1.0, 0.75, 0.5),
        rotation=(0.0, 0.4, -0.2),
        scale=(0.9, 0.9, 1.3),
        material=sphere_mat,
    )
    child = add_mesh_object(
        "TestChild",
        cube_verts,
        cube_faces,
        location=(0.0, 0.0, 2.0),
        rotation=(0.0, 0.0, 0.5),
        scale=(0.5, 0.5, 0.5),
        material=child_mat,
    )
    child.parent = cube
    bpy.context.view_layer.update()


def export_fbx(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    result = bpy.ops.export_scene.fbx(
        filepath=str(path),
        use_selection=False,
        apply_scale_options="FBX_SCALE_ALL",
        bake_space_transform=False,
        object_types={"MESH"},
        use_mesh_modifiers=False,
        mesh_smooth_type="OFF",
        path_mode="AUTO",
        embed_textures=False,
        axis_forward="-Z",
        axis_up="Y",
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"FBX export failed: {result}")


def import_fbx(path: Path) -> None:
    clear_scene()
    result = bpy.ops.import_scene.fbx(filepath=str(path))
    if "FINISHED" not in result:
        raise RuntimeError(f"FBX import failed: {result}")
    bpy.context.view_layer.update()


def main(argv: list[str] | None = None) -> int:
    parsed = parse_args(argv)
    output_path = Path(parsed.output)
    report_path = Path(parsed.report)

    required_ops = {
        "meshes.new": hasattr(bpy.data.meshes, "new"),
        "objects.new": hasattr(bpy.data.objects, "new"),
        "collection.link": hasattr(bpy.context.collection.objects, "link"),
        "import_scene.fbx": hasattr(bpy.ops.import_scene, "fbx"),
        "export_scene.fbx": hasattr(bpy.ops.export_scene, "fbx"),
    }

    build_model()
    before = snapshot_scene()
    export_fbx(output_path)
    import_fbx(output_path)
    after = snapshot_scene()
    diffs = compare_snapshots(before, after)
    report = {
        "blender": bpy.app.version_string,
        "python": sys.version,
        "apis": required_ops,
        "fbx": str(output_path),
        "tolerance": TOLERANCE,
        "before": before,
        "after": after,
        "diffs": diffs,
        "diff_count": len(diffs),
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"diff_count={len(diffs)}")
    return 0 if all(required_ops.values()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
