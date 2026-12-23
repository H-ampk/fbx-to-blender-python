"""生成スクリプトを実行し、再構築されたスキニングを記録する。変換ツールは import しない。"""

from __future__ import annotations

import argparse
import json
import runpy
import sys
from pathlib import Path

import bpy

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from weight_snapshot import snapshot


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def _generated_objects():
    return [obj for obj in bpy.data.objects if obj.get("fbx_to_blender_object_id") is not None]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["run", "reload"], default="run")
    parser.add_argument("--generated")
    parser.add_argument("--report", required=True)
    parser.add_argument("--save")
    parser.add_argument("--blend")
    parsed = parser.parse_args(blender_args())
    if parsed.mode == "reload":
        bpy.ops.wm.open_mainfile(filepath=parsed.blend)
        bpy.context.view_layer.update()
        payload = snapshot(_generated_objects())
        Path(parsed.report).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return 0
    bpy.ops.wm.read_factory_settings(use_empty=True)
    runpy.run_path(parsed.generated, run_name="__main__")
    bpy.context.view_layer.update()
    if parsed.save:
        bpy.ops.wm.save_as_mainfile(filepath=parsed.save)
    payload = snapshot(_generated_objects())
    payload["tool_imported"] = any(name.startswith("fbx_to_blender_python") for name in sys.modules)
    payload["cwd_files"] = sorted(item.name for item in Path.cwd().iterdir())
    Path(parsed.report).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
