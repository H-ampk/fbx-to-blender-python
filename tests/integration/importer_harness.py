"""Blender 内で FBXImporter を実行し、結果を JSON で返す。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import bpy


ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from fbx_to_blender_python.importer import FBXImportError, FBXImporter, ImportOptions


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--fbx", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--keep-scene", action="store_true")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--use-anim", choices=["true", "false"], default="true")
    return parser.parse_args(blender_args())


def add_existing_object() -> None:
    mesh = bpy.data.meshes.new("ExistingMesh")
    mesh.from_pydata([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [], [(0, 1, 2)])
    obj = bpy.data.objects.new("ExistingObject", mesh)
    bpy.context.collection.objects.link(obj)


def main() -> int:
    parsed = parse_args()
    if not parsed.keep_scene:
        bpy.ops.wm.read_factory_settings(use_empty=True)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        add_existing_object()

    before_names = sorted(obj.name for obj in bpy.data.objects)
    options = ImportOptions(use_anim=parsed.use_anim == "true")
    importer = FBXImporter()
    reports = []
    error = None
    try:
        for _ in range(parsed.repeat):
            result = importer.import_file(parsed.fbx, options)
            reports.append(result.to_dict())
    except FBXImportError as exc:
        error = {
            "code": exc.code,
            "message": str(exc),
            "leftover_objects": exc.leftover_objects,
        }

    after_names = sorted(obj.name for obj in bpy.data.objects)
    payload = {
        "before_names": before_names,
        "after_names": after_names,
        "results": reports,
        "error": error,
        "scene_object_count": len(bpy.data.objects),
    }
    report_path = Path(parsed.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"success": error is None, "error": error}, ensure_ascii=False))
    return 0 if error is None else 1


if __name__ == "__main__":
    raise SystemExit(main())
