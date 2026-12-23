"""Transform テスト用モデルから IR と元シーンのスナップショットを書き出す。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
FIXTURES = ROOT / "tests" / "fixtures"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(FIXTURES) not in sys.path:
    sys.path.insert(0, str(FIXTURES))

from fbx_to_blender_python.extractors.helpers import datablock_key
from fbx_to_blender_python.extractors.scene import SceneExtractor
from fbx_to_blender_python.importer import FBXImporter
from fbx_to_blender_python.serialization import scene_to_json
from fbx_to_blender_python.validator import validate_scene
from generate_transform_models import build_kind, clear_scene


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["direct", "fbx"], required=True)
    parser.add_argument("--kind")
    parser.add_argument("--fbx")
    parser.add_argument("--ir", required=True)
    parser.add_argument("--snapshot", required=True)
    return parser.parse_args(blender_args())


def _vec(values) -> list[float]:
    return [float(item) for item in values]


def _matrix(matrix) -> list[list[float]]:
    return [[float(matrix[row][col]) for col in range(4)] for row in range(4)]


def snapshot(objects: list, scene) -> dict:
    """IR の object_id と元オブジェクトを名前で対応付けて記録する。"""
    ids_by_name = {obj.name: obj.object_id for obj in scene.objects}
    mesh_keys: dict[int, int] = {}
    payload = []
    for obj in objects:
        mesh_group = None
        world_vertices = None
        if obj.type == "MESH" and obj.data is not None:
            key = datablock_key(obj.data)
            mesh_group = mesh_keys.setdefault(key, len(mesh_keys))
            world_vertices = [_vec(obj.matrix_world @ vertex.co) for vertex in obj.data.vertices]
        payload.append(
            {
                "object_id": ids_by_name[obj.name],
                "name": obj.name,
                "type": obj.type,
                "parent_id": ids_by_name.get(obj.parent.name) if obj.parent is not None else None,
                "parent_type": str(obj.parent_type),
                "location": _vec(obj.location),
                "rotation_mode": str(obj.rotation_mode),
                "rotation_euler": _vec(obj.rotation_euler),
                "rotation_quaternion": [
                    float(obj.rotation_quaternion.w),
                    float(obj.rotation_quaternion.x),
                    float(obj.rotation_quaternion.y),
                    float(obj.rotation_quaternion.z),
                ],
                "rotation_axis_angle": _vec(obj.rotation_axis_angle),
                "scale": _vec(obj.scale),
                "matrix_local": _matrix(obj.matrix_local),
                "matrix_world": _matrix(obj.matrix_world),
                "matrix_parent_inverse": _matrix(obj.matrix_parent_inverse),
                "world_location": _vec(obj.matrix_world.translation),
                "world_vertices": world_vertices,
                "mesh_group": mesh_group,
            }
        )
    return {"blender": bpy.app.version_string, "objects": payload}


def main() -> int:
    parsed = parse_args()
    clear_scene()
    if parsed.mode == "direct":
        build_kind(parsed.kind)
        objects = list(bpy.data.objects)
        bpy.context.view_layer.update()
        scene = SceneExtractor().extract_objects(objects, blender_version=bpy.app.version_string, source_format="BLEND")
    else:
        import_result = FBXImporter().import_file(parsed.fbx)
        objects = list(import_result.blender_objects)
        bpy.context.view_layer.update()
        scene = SceneExtractor().extract(import_result)
    validation = validate_scene(scene)
    Path(parsed.ir).write_text(scene_to_json(scene) + "\n", encoding="utf-8")
    Path(parsed.snapshot).write_text(json.dumps(snapshot(objects, scene), ensure_ascii=False), encoding="utf-8")
    return 0 if validation.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
