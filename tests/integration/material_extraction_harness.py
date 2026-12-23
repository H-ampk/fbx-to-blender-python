"""マテリアル検証用モデルから IR と元シーンのスナップショットを書き出す。"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import bpy


ROOT = Path(__file__).resolve().parents[2]
for folder in (ROOT / "src", ROOT / "tests" / "fixtures", ROOT / "tests" / "integration"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from fbx_to_blender_python.extractors.scene import SceneExtractor
from fbx_to_blender_python.importer import FBXImporter
from fbx_to_blender_python.serialization import scene_to_json
from fbx_to_blender_python.validator import validate_scene
from generate_material_models import build_kind, build_perf, clear_scene
from material_snapshot import material_snapshot


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["direct", "fbx"], required=True)
    parser.add_argument("--kind")
    parser.add_argument("--folder", required=True)
    parser.add_argument("--fbx")
    parser.add_argument("--export")
    parser.add_argument("--embed", action="store_true")
    parser.add_argument("--sizes")
    parser.add_argument("--shared", type=int, default=1)
    parser.add_argument("--ir", required=True)
    parser.add_argument("--snapshot", required=True)
    parsed = parser.parse_args(blender_args())
    folder = Path(parsed.folder)
    clear_scene()
    if parsed.mode == "direct":
        if parsed.kind == "perf":
            build_perf(folder, [int(item) for item in parsed.sizes.split(",")], parsed.shared)
        else:
            build_kind(parsed.kind, folder)
        objects = list(bpy.data.objects)
        bpy.context.view_layer.update()
        started = time.perf_counter()
        scene = SceneExtractor().extract_objects(objects, blender_version=bpy.app.version_string, source_format="BLEND")
        elapsed = time.perf_counter() - started
        if parsed.export:
            bpy.ops.export_scene.fbx(filepath=parsed.export, path_mode="COPY" if parsed.embed else "AUTO", embed_textures=parsed.embed)
    else:
        import_result = FBXImporter().import_file(parsed.fbx)
        objects = list(import_result.blender_objects)
        bpy.context.view_layer.update()
        started = time.perf_counter()
        scene = SceneExtractor().extract(import_result)
        elapsed = time.perf_counter() - started
    validation = validate_scene(scene)
    Path(parsed.ir).write_text(scene_to_json(scene) + "\n", encoding="utf-8")
    payload = material_snapshot(objects)
    payload["extraction_seconds"] = elapsed
    payload["validation_errors"] = [issue.code for issue in validation.errors]
    Path(parsed.snapshot).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return 0 if validation.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
