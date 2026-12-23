"""保存した .blend を読み直し、画像のパック状態を記録する。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import bpy

folder = str(Path(__file__).resolve().parent)
if folder not in sys.path:
    sys.path.insert(0, folder)

from material_snapshot import material_snapshot  # noqa: E402

objects = [obj for obj in bpy.data.objects if obj.get("fbx_to_blender_object_id") is not None]
report = material_snapshot(objects)
report["has_data"] = {image.name: bool(image.has_data) for image in bpy.data.images}
Path(os.environ["MATERIAL_REPORT"]).write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
