"""アーマチュア抽出・再構築の性能計測。

extract: モデル生成と IR 抽出時間を測る。
rebuild: 生成スクリプトの実行時間とピークメモリを測る。
"""

from __future__ import annotations

import argparse
import json
import runpy
import sys
import time
import tracemalloc
from pathlib import Path

import bpy

ROOT = Path(__file__).resolve().parents[2]
for item in (ROOT / "src", ROOT / "tests" / "fixtures"):
    if str(item) not in sys.path:
        sys.path.insert(0, str(item))


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["extract", "rebuild"], required=True)
    parser.add_argument("--kind", default="perf_chain")
    parser.add_argument("--count", type=int, default=10)
    parser.add_argument("--ir")
    parser.add_argument("--generated")
    parser.add_argument("--report", required=True)
    parsed = parser.parse_args(blender_args())
    report: dict = {}
    if parsed.mode == "extract":
        from fbx_to_blender_python.extractors.scene import SceneExtractor
        from fbx_to_blender_python.serialization import scene_to_json
        from generate_armature_models import build_kind, clear_scene

        clear_scene()
        build_kind(parsed.kind, parsed.count)
        objects = list(bpy.data.objects)
        start = time.perf_counter()
        scene = SceneExtractor().extract_objects(objects, blender_version=bpy.app.version_string, source_format="BLEND")
        report["extract_seconds"] = time.perf_counter() - start
        text = scene_to_json(scene, indent=None)
        Path(parsed.ir).write_text(text, encoding="utf-8")
        report["ir_bytes"] = len(text.encode("utf-8"))
        report["bones"] = sum(len(armature.bones) for armature in scene.armatures)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        start = time.perf_counter()
        runpy.run_path(parsed.generated, run_name="__main__")
        report["rebuild_seconds"] = time.perf_counter() - start
        report["bones"] = sum(len(data.bones) for data in bpy.data.armatures)
        # メモリは別実行で測る。tracemalloc は実行時間を大きく変えるため。
        bpy.ops.wm.read_factory_settings(use_empty=True)
        tracemalloc.start()
        runpy.run_path(parsed.generated, run_name="__main__")
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        report["rebuild_peak_bytes"] = peak
    Path(parsed.report).write_text(json.dumps(report), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
