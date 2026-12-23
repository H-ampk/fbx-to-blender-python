"""生成スクリプトを実行し、マテリアルのスナップショットを記録する。変換ツールは import しない。"""

from __future__ import annotations

import json
import os
import runpy
import sys
import time
import tracemalloc
from pathlib import Path

import bpy

folder = str(Path(__file__).resolve().parent)
if folder not in sys.path:
    sys.path.insert(0, folder)

from material_snapshot import material_snapshot  # noqa: E402
from reconstruction_harness import _rss_bytes  # noqa: E402


def main() -> None:
    generated = os.environ["MATERIAL_GENERATED"]
    report_path = Path(os.environ["MATERIAL_REPORT"])
    timed = bool(os.environ.get("MATERIAL_TIMED"))
    perf = None
    if timed:
        rss_before = _rss_bytes()
        tracemalloc.start()
        started = time.perf_counter()
        runpy.run_path(generated, run_name="__main__")
        elapsed = time.perf_counter() - started
        _, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        perf = {
            "execution_seconds": elapsed,
            "tracemalloc_peak_bytes": peak,
            "rss_before_bytes": rss_before,
            "rss_after_bytes": _rss_bytes(),
        }
    else:
        runpy.run_path(generated, run_name="__main__")
    bpy.context.view_layer.update()
    objects = [obj for obj in bpy.data.objects if obj.get("fbx_to_blender_object_id") is not None]
    report = material_snapshot(objects)
    report["tool_imported"] = any(name.startswith("fbx_to_blender_python") for name in sys.modules)
    report["cwd_files"] = sorted(item.name for item in Path.cwd().iterdir())
    report["existing_materials"] = sorted(
        material.name for material in bpy.data.materials if material.get("fbx_to_blender_material_id") is None
    )
    report["temp_leftovers"] = sorted(
        item.name for item in Path(__import__("tempfile").gettempdir()).glob("blender_texture_*")
    )
    if perf is not None:
        report["perf"] = perf
    blend = os.environ.get("MATERIAL_BLEND")
    if blend:
        bpy.ops.wm.save_as_mainfile(filepath=blend)
    report_path.write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")


main()
