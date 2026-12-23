"""ウェイト抽出・再構築の性能計測。Blender 内で実行する。"""

from __future__ import annotations

import argparse
import ctypes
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


def peak_rss_bytes() -> int | None:
    """プロセス開始からのピーク RSS。"""
    if sys.platform != "win32":
        return rss_bytes()
    rss_bytes()
    return _PEAK.get("value")


_PEAK: dict = {}


def rss_bytes() -> int | None:
    """プロセス RSS。取得できない場合は None。"""
    if sys.platform == "win32":
        class Counters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = Counters()
        counters.cb = ctypes.sizeof(Counters)
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        psapi = ctypes.windll.psapi
        psapi.GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(Counters), ctypes.c_ulong]
        handle = kernel32.GetCurrentProcess()
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            _PEAK["value"] = int(counters.PeakWorkingSetSize)
            return int(counters.WorkingSetSize)
        return None
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return int(usage if sys.platform == "darwin" else usage * 1024)
    except Exception:
        return None


def _memberships(obj):
    records = []
    for vertex in obj.data.vertices:
        for member in vertex.groups:
            records.append((vertex.index, member.group, member.weight))
    return records


def _strategy_times(obj) -> dict:
    """頂点単位、グループ単位、同一ウェイト単位の設定時間を比較する。"""
    names = [group.name for group in obj.vertex_groups]
    records = _memberships(obj)
    results = {}

    def fresh():
        mesh = obj.data.copy()
        copy = bpy.data.objects.new("Strategy", mesh)
        bpy.context.scene.collection.objects.link(copy)
        copy.vertex_groups.clear()
        for name in names:
            copy.vertex_groups.new(name=name)
        return copy

    def cleanup(copy):
        mesh = copy.data
        bpy.data.objects.remove(copy)
        bpy.data.meshes.remove(mesh)

    copy = fresh()
    groups = copy.vertex_groups
    start = time.perf_counter()
    for vertex, group, weight in records:
        groups[group].add([vertex], weight, "REPLACE")
    results["per_vertex"] = time.perf_counter() - start
    cleanup(copy)

    copy = fresh()
    groups = copy.vertex_groups
    by_group: dict[int, list[tuple[int, float]]] = {}
    for vertex, group, weight in records:
        by_group.setdefault(group, []).append((vertex, weight))
    start = time.perf_counter()
    for group, items in by_group.items():
        target = groups[group]
        # グループ単位でも値が異なれば add は値ごとに必要。連続する同値だけをまとめる。
        run: list[int] = []
        current = None
        for vertex, weight in items:
            if current is not None and weight != current:
                target.add(run, current, "REPLACE")
                run = []
            current = weight
            run.append(vertex)
        if run:
            target.add(run, current, "REPLACE")
    results["per_group"] = time.perf_counter() - start
    cleanup(copy)

    copy = fresh()
    groups = copy.vertex_groups
    buckets: dict[tuple[int, float], list[int]] = {}
    for vertex, group, weight in records:
        buckets.setdefault((group, weight), []).append(vertex)
    start = time.perf_counter()
    for (group, weight), members in buckets.items():
        groups[group].add(members, weight, "REPLACE")
    results["same_weight_batch"] = time.perf_counter() - start
    results["same_weight_calls"] = len(buckets)
    cleanup(copy)
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["extract", "rebuild", "strategy"], required=True)
    parser.add_argument("--vertices", type=int, default=1000)
    parser.add_argument("--influences", type=int, default=4)
    parser.add_argument("--ir")
    parser.add_argument("--generated")
    parser.add_argument("--report", required=True)
    parsed = parser.parse_args(blender_args())
    report: dict = {}
    if parsed.mode == "extract":
        from fbx_to_blender_python.extractors.scene import SceneExtractor
        from fbx_to_blender_python.serialization import scene_to_json
        from generate_skinned_models import build_perf, clear_scene

        clear_scene()
        build_perf(parsed.vertices, parsed.influences)
        objects = list(bpy.data.objects)
        before = rss_bytes()
        start = time.perf_counter()
        scene = SceneExtractor().extract_objects(objects, blender_version=bpy.app.version_string, source_format="BLEND")
        report["extract_seconds"] = time.perf_counter() - start
        after = rss_bytes()
        text = scene_to_json(scene, indent=None)
        Path(parsed.ir).write_text(text, encoding="utf-8")
        body = next(obj for obj in scene.objects if obj.object_type == "MESH")
        report["ir_bytes"] = len(text.encode("utf-8"))
        report["vertices"] = len(scene.meshes[0].vertices)
        report["groups"] = len(body.vertex_groups)
        report["weights"] = sum(len(group.weights) for group in body.vertex_groups)
        report["extract_rss_delta"] = None if before is None or after is None else after - before
        report["extract_rss_peak"] = peak_rss_bytes()
    elif parsed.mode == "strategy":
        from generate_skinned_models import build_perf, clear_scene

        clear_scene()
        build_perf(parsed.vertices, parsed.influences)
        report = _strategy_times(bpy.data.objects["PerfBody"])
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        before = rss_bytes()
        start = time.perf_counter()
        namespace = runpy.run_path(parsed.generated, run_name="__main__")
        report["rebuild_seconds"] = time.perf_counter() - start
        after = rss_bytes()
        report["rebuild_rss_delta"] = None if before is None or after is None else after - before
        report["rebuild_rss_peak"] = peak_rss_bytes()
        body = next(obj for obj in bpy.data.objects if obj.type == "MESH")
        rig = next(obj for obj in bpy.data.objects if obj.type == "ARMATURE")
        rig.pose.bones[0].rotation_mode = "XYZ"
        rig.pose.bones[0].rotation_euler = (0.3, 0.0, 0.0)
        start = time.perf_counter()
        bpy.context.view_layer.update()
        depsgraph = bpy.context.evaluated_depsgraph_get()
        evaluated = body.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        report["modifier_eval_seconds"] = time.perf_counter() - start
        report["evaluated_vertices"] = len(mesh.vertices)
        evaluated.to_mesh_clear()
        del namespace
        bpy.ops.wm.read_factory_settings(use_empty=True)
        tracemalloc.start()
        runpy.run_path(parsed.generated, run_name="__main__")
        _current, peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        report["rebuild_tracemalloc_peak"] = peak
    Path(parsed.report).write_text(json.dumps(report), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
