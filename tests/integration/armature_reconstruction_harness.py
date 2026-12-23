"""生成スクリプトを実行し、再構築されたアーマチュアを記録する。変換ツールは import しない。"""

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

from armature_snapshot import snapshot


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def _generated_objects():
    return [obj for obj in bpy.data.objects if obj.get("fbx_to_blender_object_id") is not None]


def _context_state() -> dict:
    view_layer = bpy.context.view_layer
    active = view_layer.objects.active
    return {
        "active": active.name if active is not None else None,
        "mode": active.mode if active is not None else None,
        "selected": sorted(obj.name for obj in view_layer.objects if obj.select_get()),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["run", "reload"], default="run")
    parser.add_argument("--generated")
    parser.add_argument("--report", required=True)
    parser.add_argument("--existing", action="store_true")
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
    before = None
    existing_names = []
    if parsed.existing:
        mesh = bpy.data.meshes.new("ExistingMesh")
        existing = bpy.data.objects.new("Existing", mesh)
        bpy.context.scene.collection.objects.link(existing)
        other = bpy.data.objects.new("ExistingOther", None)
        bpy.context.scene.collection.objects.link(other)
        existing.select_set(True)
        other.select_set(True)
        bpy.context.view_layer.objects.active = existing
        bpy.ops.object.mode_set(mode="EDIT")
        before = _context_state()
        existing_names = sorted(obj.name for obj in bpy.data.objects)

    namespace = runpy.run_path(parsed.generated, run_name="__main__")
    bpy.context.view_layer.update()
    after = _context_state()
    if parsed.existing:
        active = bpy.context.view_layer.objects.active
        if active is not None and active.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
    payload = snapshot(_generated_objects())
    payload["context_before"] = before
    payload["context_after"] = after
    payload["existing_preserved"] = all(name in bpy.data.objects for name in existing_names)
    payload["tool_imported"] = any(name.startswith("fbx_to_blender_python") for name in sys.modules)
    payload["cwd_files"] = sorted(item.name for item in Path.cwd().iterdir())
    payload["materials"] = sorted(material.name for material in bpy.data.materials)
    payload["images"] = sorted(image.name for image in bpy.data.images if image.name not in {"Render Result", "Viewer Node"})
    payload["armature_datablocks"] = len(bpy.data.armatures)
    payload["diagnostics"] = []
    del namespace
    if parsed.save:
        bpy.ops.wm.save_as_mainfile(filepath=parsed.save)
    Path(parsed.report).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
