"""Blender 内でメッシュ抽出を実行し、比較用スナップショットと IR を書き出す。"""

from __future__ import annotations

import argparse
import json
import sys
import time
import tracemalloc
from pathlib import Path

import bpy


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
FIXTURES = ROOT / "tests" / "fixtures"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
if str(FIXTURES) not in sys.path:
    sys.path.insert(0, str(FIXTURES))

from fbx_to_blender_python.extractors.scene import SceneExtractor
from fbx_to_blender_python.importer import FBXImporter
from fbx_to_blender_python.serialization import scene_from_json, scene_to_json
from fbx_to_blender_python.validator import validate_scene
from generate_mesh_models import build_kind, clear_scene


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
    parser.add_argument("--repeat-import", type=int, default=1)
    parser.add_argument("--measure", action="store_true")
    return parser.parse_args(blender_args())


def _vec(values) -> list[float]:
    return [float(item) for item in values]


def _matrix(matrix) -> list[list[float]]:
    return [[float(matrix[row][col]) for col in range(4)] for row in range(4)]


def snapshot_objects(objects: list) -> dict:
    mesh_keys: dict[int, int] = {}
    payload_objects = []
    for obj in objects:
        mesh_info = None
        mesh_group = None
        if obj.type == "MESH" and obj.data is not None:
            pointer = int(obj.data.as_pointer())
            if pointer not in mesh_keys:
                mesh_keys[pointer] = len(mesh_keys)
            mesh_group = mesh_keys[pointer]
            mesh = obj.data
            mesh_info = {
                "name": mesh.name,
                "vertices": [_vec(vertex.co) for vertex in mesh.vertices],
                "edges": [[int(index) for index in edge.vertices] for edge in mesh.edges],
                "faces": [[int(index) for index in polygon.vertices] for polygon in mesh.polygons],
                "smooth_flags": [bool(polygon.use_smooth) for polygon in mesh.polygons],
            }
        payload_objects.append(
            {
                "name": obj.name,
                "type": obj.type,
                "parent_name": obj.parent.name if obj.parent is not None else None,
                "mesh_group": mesh_group,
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
                "mesh": mesh_info,
            }
        )
    return {
        "blender": bpy.app.version_string,
        "object_count": len(payload_objects),
        "mesh_datablock_count": len(mesh_keys),
        "objects": payload_objects,
    }


def main() -> int:
    parsed = parse_args()
    clear_scene()
    objects: list = []
    import_result = None
    if parsed.mode == "direct":
        if not parsed.kind:
            raise SystemExit("--kind が必要です")
        build_kind(parsed.kind)
        objects = list(bpy.data.objects)
        bpy.context.view_layer.update()
        scene = SceneExtractor().extract_objects(
            objects,
            blender_version=bpy.app.version_string,
            source_format="BLEND",
        )
    else:
        if not parsed.fbx:
            raise SystemExit("--fbx が必要です")
        importer = FBXImporter()
        for _ in range(parsed.repeat_import):
            import_result = importer.import_file(parsed.fbx)
        assert import_result is not None
        objects = list(import_result.blender_objects)
        bpy.context.view_layer.update()
        scene = SceneExtractor().extract(import_result)

    snapshot = snapshot_objects(objects)
    tracemalloc.start()
    started = time.perf_counter()
    if parsed.mode == "direct":
        measured = SceneExtractor().extract_objects(
            objects,
            blender_version=bpy.app.version_string,
            source_format="BLEND",
        )
    else:
        measured = SceneExtractor().extract(import_result)
    elapsed = time.perf_counter() - started
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    ir_text = scene_to_json(measured)
    restored = scene_from_json(ir_text)
    validation = validate_scene(measured)
    ir_path = Path(parsed.ir)
    snapshot_path = Path(parsed.snapshot)
    ir_path.parent.mkdir(parents=True, exist_ok=True)
    ir_path.write_text(ir_text + "\n", encoding="utf-8")
    snapshot_path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")

    perf = {
        "elapsed_seconds": elapsed,
        "vertex_count": sum(len(mesh.vertices) for mesh in measured.meshes),
        "edge_count": sum(len(mesh.edges) for mesh in measured.meshes),
        "face_count": sum(len(mesh.faces) for mesh in measured.meshes),
        "json_bytes": ir_path.stat().st_size,
        "memory_current_bytes": current,
        "memory_peak_bytes": peak,
        "validation_ok": validation.ok,
        "roundtrip_equal": restored == measured,
        "ids": {
            "objects": [obj.object_id for obj in measured.objects],
            "meshes": [mesh.mesh_id for mesh in measured.meshes],
            "names": [obj.name for obj in measured.objects],
            "data_ids": [obj.data_id for obj in measured.objects],
        },
    }
    print(json.dumps({"ok": validation.ok, "perf": perf}, ensure_ascii=False))
    if parsed.measure:
        measure_path = ir_path.with_suffix(".perf.json")
        measure_path.write_text(json.dumps(perf, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if validation.ok and restored == measured else 1


if __name__ == "__main__":
    raise SystemExit(main())
