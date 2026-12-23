"""生成された再構築スクリプトを検証する Blender 側ハーネス。

このハーネスは変換ツールを import しない。
- setup: 既存シーンを準備する
- probe: 生成スクリプト実行後のシーンを記録する
- timed: 生成スクリプトを実行して時間とメモリを計測し、結果を記録する
"""

from __future__ import annotations

import argparse
import json
import os
import runpy
import sys
import time
import tracemalloc
from pathlib import Path

import bpy


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["setup", "probe", "timed"])
    parser.add_argument("--report")
    parser.add_argument("--generated")
    parser.add_argument("--scene", choices=["empty", "existing"], default="empty")
    parser.add_argument("--collision-name", default="Cube")
    parsed = parser.parse_args(blender_args())
    # 同じ Blender プロセスで setup と probe を続けて実行するため、
    # 直前の --python-expr が設定した環境変数を優先する。
    stage = os.environ.get("RECONSTRUCTION_STAGE")
    if stage:
        parsed.mode = stage
    if not parsed.mode:
        parser.error("--mode が必要です")
    return parsed


def _vec(values) -> list[float]:
    return [float(item) for item in values]


def _rss_bytes() -> int | None:
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PROCESS_MEMORY_COUNTERS(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            counters = PROCESS_MEMORY_COUNTERS()
            counters.cb = ctypes.sizeof(counters)
            kernel32 = ctypes.WinDLL("kernel32")
            psapi = ctypes.WinDLL("psapi")
            kernel32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [
                wintypes.HANDLE,
                ctypes.POINTER(PROCESS_MEMORY_COUNTERS),
                wintypes.DWORD,
            ]
            ok = psapi.GetProcessMemoryInfo(
                kernel32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
            )
            return int(counters.WorkingSetSize) if ok else None
        with open("/proc/self/statm", encoding="ascii") as stream:
            pages = int(stream.read().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE")
    except Exception:
        return None


def setup_scene(kind: str, collision_name: str) -> None:
    if kind == "empty":
        bpy.ops.wm.read_factory_settings(use_empty=True)
        return
    # 既存シーン: 工場出荷時のオブジェクトを残し、衝突する名前とマテリアルを追加する。
    mesh = bpy.data.meshes.new("UserExistingMesh")
    mesh.from_pydata([(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [], [(0, 1, 2)])
    obj = bpy.data.objects.new(collision_name, mesh)
    obj["user_marker"] = "keep"
    bpy.context.scene.collection.objects.link(obj)
    bpy.data.materials.new("UserExistingMaterial")
    existing = bpy.data.collections.new("ReconstructedModel")
    bpy.context.scene.collection.children.link(existing)


def _surface_snapshot(mesh) -> dict:
    custom = mesh.attributes.get("custom_normal")
    return {
        "uv_layers": [
            {
                "name": layer.name,
                "active": bool(layer.active),
                "active_render": bool(layer.active_render),
                "coordinates": [_vec(item.uv) for item in layer.data],
            }
            for layer in mesh.uv_layers
        ],
        "loop_vertices": [int(loop.vertex_index) for loop in mesh.loops],
        "seam_edges": [[int(index) for index in edge.vertices] for edge in mesh.edges if edge.use_seam],
        "sharp_edges": [[int(index) for index in edge.vertices] for edge in mesh.edges if edge.use_edge_sharp],
        "has_custom_normals": bool(mesh.has_custom_normals),
        "encoded_custom_normals": (
            [[int(value) for value in item.value] for item in custom.data] if custom is not None else None
        ),
        "vertex_normals": [_vec(item.vector) for item in mesh.vertex_normals],
        "corner_normals": [_vec(item.vector) for item in mesh.corner_normals],
        "color_attributes": [
            {
                "name": attribute.name,
                "data_type": str(attribute.data_type),
                "domain": str(attribute.domain),
                "colors": [_vec(item.color) for item in attribute.data],
                "colors_srgb": [_vec(item.color_srgb) for item in attribute.data],
            }
            for attribute in mesh.color_attributes
        ],
        "active_color_index": int(mesh.color_attributes.active_color_index),
        "render_color_index": int(mesh.color_attributes.render_color_index),
    }


def _mesh_snapshot(mesh) -> dict:
    return {
        "surface": _surface_snapshot(mesh),
        "name": mesh.name,
        "mesh_id": mesh.get("fbx_to_blender_mesh_id"),
        "vertices": [_vec(vertex.co) for vertex in mesh.vertices],
        "edges": [[int(index) for index in edge.vertices] for edge in mesh.edges],
        "faces": [[int(index) for index in polygon.vertices] for polygon in mesh.polygons],
        "normals": [_vec(polygon.normal) for polygon in mesh.polygons],
        "smooth_flags": [bool(polygon.use_smooth) for polygon in mesh.polygons],
        "users": int(mesh.users),
    }


def _matrix(matrix) -> list[list[float]]:
    return [[float(matrix[row][col]) for col in range(4)] for row in range(4)]


def snapshot() -> dict:
    bpy.context.view_layer.update()
    generated_collections = [
        collection for collection in bpy.data.collections if collection.get("fbx_to_blender_collection")
    ]
    mesh_groups: dict[int, int] = {}
    objects = []
    for collection in generated_collections:
        for obj in collection.objects:
            mesh_group = None
            mesh_info = None
            if obj.type == "MESH" and obj.data is not None:
                pointer = int(obj.data.as_pointer())
                if pointer not in mesh_groups:
                    mesh_groups[pointer] = len(mesh_groups)
                mesh_group = mesh_groups[pointer]
                mesh_info = _mesh_snapshot(obj.data)
            objects.append(
                {
                    "object_id": obj.get("fbx_to_blender_object_id"),
                    "name": obj.name,
                    "type": obj.type,
                    "parent_name": obj.parent.name if obj.parent is not None else None,
                    "parent_id": obj.parent.get("fbx_to_blender_object_id") if obj.parent is not None else None,
                    "parent_type": str(obj.parent_type),
                    "substituted_from": obj.get("fbx_to_blender_substituted_from"),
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
                    "world_vertices": (
                        [_vec(obj.matrix_world @ vertex.co) for vertex in obj.data.vertices]
                        if obj.type == "MESH" and obj.data is not None
                        else None
                    ),
                    "empty_display_type": str(obj.empty_display_type) if obj.type == "EMPTY" else None,
                    "empty_display_size": float(obj.empty_display_size) if obj.type == "EMPTY" else None,
                    "mesh_group": mesh_group,
                    "mesh": mesh_info,
                }
            )
    generated_meshes = [
        _mesh_snapshot(mesh) for mesh in bpy.data.meshes if mesh.get("fbx_to_blender_mesh_id") is not None
    ]
    existing_objects = [
        {
            "name": obj.name,
            "type": obj.type,
            "marker": obj.get("user_marker"),
            "data_name": obj.data.name if obj.data is not None else None,
        }
        for obj in bpy.data.objects
        if obj.get("fbx_to_blender_object_id") is None
    ]
    return {
        "blender": bpy.app.version_string,
        "collections": [collection.name for collection in generated_collections],
        "all_collections": sorted(collection.name for collection in bpy.data.collections),
        "objects": objects,
        "meshes": generated_meshes,
        "existing_objects": existing_objects,
        "materials": sorted(material.name for material in bpy.data.materials),
        "tool_imported": any(name.startswith("fbx_to_blender_python") for name in sys.modules),
        "cwd_files": sorted(item.name for item in Path.cwd().iterdir()),
    }


def main() -> int:
    parsed = parse_args()
    if parsed.mode == "setup":
        setup_scene(parsed.scene, parsed.collision_name)
        return 0

    perf = None
    if parsed.mode == "timed":
        generated = Path(parsed.generated)
        rss_before = _rss_bytes()
        tracemalloc.start()
        started = time.perf_counter()
        runpy.run_path(str(generated), run_name="__main__")
        elapsed = time.perf_counter() - started
        current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        rss_after = _rss_bytes()
        perf = {
            "execution_seconds": elapsed,
            "tracemalloc_peak_bytes": peak,
            "tracemalloc_current_bytes": current,
            "rss_before_bytes": rss_before,
            "rss_after_bytes": rss_after,
        }

    report = snapshot()
    if perf is not None:
        report["perf"] = perf
    if os.environ.get("MATERIAL_SNAPSHOT"):
        folder = str(Path(__file__).resolve().parent)
        if folder not in sys.path:
            sys.path.insert(0, folder)
        from material_snapshot import material_snapshot

        generated = [obj for obj in bpy.data.objects if obj.get("fbx_to_blender_object_id") is not None]
        report["material_snapshot"] = material_snapshot(generated)
        report["image_count"] = len(bpy.data.images)
    Path(parsed.report).write_text(json.dumps(report, ensure_ascii=False), encoding="utf-8")
    return 0


if __name__ == "__main__":
    # SystemExit は同じ Blender プロセスの後続 --python を止めるため、失敗時だけ送出する。
    _exit_code = main()
    if _exit_code:
        raise SystemExit(_exit_code)
