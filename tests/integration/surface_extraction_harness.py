"""表面情報テスト用モデルから IR と元シーンのスナップショットを書き出す。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import bpy


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
FIXTURES = ROOT / "tests" / "fixtures"
INTEGRATION = ROOT / "tests" / "integration"
for folder in (SRC, FIXTURES, INTEGRATION):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from fbx_to_blender_python.extractors.helpers import datablock_key
from fbx_to_blender_python.extractors.scene import SceneExtractor
from fbx_to_blender_python.importer import FBXImporter
from fbx_to_blender_python.serialization import scene_to_json
from fbx_to_blender_python.validator import validate_scene
from generate_surface_attribute_models import build_kind, clear_scene
from reconstruction_harness import _surface_snapshot


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def _vec(values) -> list[float]:
    return [float(item) for item in values]


def _matrix(matrix) -> list[list[float]]:
    return [[float(matrix[row][col]) for col in range(4)] for row in range(4)]


def snapshot(objects: list, scene) -> dict:
    ids_by_name = {obj.name: obj.object_id for obj in scene.objects}
    mesh_ids_by_object = {obj.object_id: obj.data_id for obj in scene.objects}
    mesh_groups: dict[int, int] = {}
    meshes: dict[str, dict] = {}
    payload = []
    for obj in objects:
        object_id = ids_by_name[obj.name]
        group = None
        mesh_id = None
        if obj.type == "MESH" and obj.data is not None:
            key = datablock_key(obj.data)
            group = mesh_groups.setdefault(key, len(mesh_groups))
            mesh_id = mesh_ids_by_object[object_id]
            if mesh_id not in meshes:
                mesh = obj.data
                meshes[mesh_id] = {
                    "name": mesh.name,
                    "vertices": [_vec(vertex.co) for vertex in mesh.vertices],
                    "edges": [[int(index) for index in edge.vertices] for edge in mesh.edges],
                    "faces": [[int(index) for index in polygon.vertices] for polygon in mesh.polygons],
                    "normals": [_vec(polygon.normal) for polygon in mesh.polygons],
                    "smooth_flags": [bool(polygon.use_smooth) for polygon in mesh.polygons],
                    "surface": _surface_snapshot(mesh),
                }
        payload.append(
            {
                "object_id": object_id,
                "name": obj.name,
                "type": obj.type,
                "parent_id": ids_by_name.get(obj.parent.name) if obj.parent is not None else None,
                "scale": _vec(obj.scale),
                "matrix_world": _matrix(obj.matrix_world),
                "mesh_group": group,
                "mesh_id": mesh_id,
            }
        )
    return {"blender": bpy.app.version_string, "objects": payload, "meshes": meshes}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["direct", "fbx"], required=True)
    parser.add_argument("--kind")
    parser.add_argument("--fbx")
    parser.add_argument("--ir", required=True)
    parser.add_argument("--snapshot", required=True)
    parser.add_argument("--export")
    parsed = parser.parse_args(blender_args())
    clear_scene()
    if parsed.mode == "direct":
        build_kind(parsed.kind)
        objects = list(bpy.data.objects)
        bpy.context.view_layer.update()
        started = time.perf_counter()
        scene = SceneExtractor().extract_objects(objects, blender_version=bpy.app.version_string, source_format="BLEND")
        elapsed = time.perf_counter() - started
        if parsed.export:
            bpy.ops.export_scene.fbx(filepath=parsed.export)
    else:
        import_result = FBXImporter().import_file(parsed.fbx)
        objects = list(import_result.blender_objects)
        bpy.context.view_layer.update()
        started = time.perf_counter()
        scene = SceneExtractor().extract(import_result)
        elapsed = time.perf_counter() - started
    validation = validate_scene(scene)
    Path(parsed.ir).write_text(scene_to_json(scene) + "\n", encoding="utf-8")
    payload = snapshot(objects, scene)
    payload["extraction_seconds"] = elapsed
    Path(parsed.snapshot).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return 0 if validation.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
