"""スキニングテスト用モデルから IR と元シーンのスナップショットを書き出す。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[2]
for item in (ROOT / "src", ROOT / "tests" / "fixtures", Path(__file__).resolve().parent):
    if str(item) not in sys.path:
        sys.path.insert(0, str(item))

from fbx_to_blender_python.extractors.scene import SceneExtractor
from fbx_to_blender_python.importer import FBXImporter
from fbx_to_blender_python.serialization import scene_to_json
from fbx_to_blender_python.validator import validate_scene
from generate_skinned_models import build_kind, clear_scene
from weight_snapshot import snapshot


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["direct", "fbx"], required=True)
    parser.add_argument("--kind")
    parser.add_argument("--fbx")
    parser.add_argument("--ir", required=True)
    parser.add_argument("--snapshot", required=True)
    parsed = parser.parse_args(blender_args())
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
    payload = snapshot(objects)
    payload["validation_errors"] = [f"{issue.code}: {issue.message}" for issue in validation.errors]
    payload["validation_warnings"] = sorted({issue.code for issue in validation.warnings})
    Path(parsed.ir).write_text(scene_to_json(scene) + "\n", encoding="utf-8")
    Path(parsed.snapshot).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return 0 if validation.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
