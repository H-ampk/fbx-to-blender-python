import json
import math
import os
import shutil
import time
import tracemalloc
from pathlib import Path

import pytest
from test_mesh_reconstruction import _assert_standalone_source, _isolate, _run_isolated

from fbx_to_blender_python.blender_cli import run_blender_python
from fbx_to_blender_python.generators import PythonScriptGenerator
from fbx_to_blender_python.serialization import scene_from_json


ROOT = Path(__file__).resolve().parents[2]
EXTRACTION_HARNESS = ROOT / "tests" / "integration" / "surface_extraction_harness.py"
TOLERANCE = 1e-4
# 角度誤差の許容値（ラジアン）。成分誤差 1e-4 と同程度の向きのずれに対応する。
ANGLE_TOLERANCE = 1e-4
# BYTE_COLOR は 8 bit 量子化。量子化後の値を同じ経路で復元するため、実装誤差は 1e-4 のまま。
BYTE_TOLERANCE = 1e-4

SURFACE_WARNINGS = (
    "UV_LOOP_COUNT_MISMATCH",
    "CORNER_MAPPING_FAILED",
    "UV_LAYER_NOT_RESTORED",
    "UV_LAYER_RENAMED",
    "CUSTOM_NORMALS_NOT_RESTORED",
    "SHARP_EDGE_NOT_RESTORED",
    "UV_SEAM_NOT_RESTORED",
    "COLOR_ATTRIBUTE_NOT_RESTORED",
    "COLOR_ATTRIBUTE_RENAMED",
    "UNSUPPORTED_COLOR_TYPE",
    "UNSUPPORTED_COLOR_DOMAIN",
    "NORMALS_CUSTOM_FLAG_UNKNOWN",
)


def _extract(blender_executable, folder: Path, *, mode: str, kind: str, fbx: Path | None = None, export: Path | None = None):
    ir_path = folder / f"{kind}.{mode}.ir.json"
    snapshot_path = folder / f"{kind}.{mode}.snapshot.json"
    args = ["--mode", mode, "--kind", kind, "--ir", str(ir_path), "--snapshot", str(snapshot_path)]
    if fbx is not None:
        args.extend(["--fbx", str(fbx)])
    if export is not None:
        args.extend(["--export", str(export)])
    completed = run_blender_python(EXTRACTION_HARNESS, args, executable=blender_executable, timeout=300)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    scene = scene_from_json(ir_path.read_text(encoding="utf-8"))
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    return scene, snapshot


def _reconstruct(blender_executable, tmp_path: Path, scene, *, timed: bool = False) -> tuple[dict, str]:
    generated_dir = tmp_path / "generated"
    generated = PythonScriptGenerator().write(scene, generated_dir / "model.py")
    _assert_standalone_source(generated.read_text(encoding="utf-8"))
    isolated, target = _isolate(tmp_path, generated)
    shutil.rmtree(generated_dir)
    report, stdout = _run_isolated(blender_executable, isolated, target, timed=timed, timeout=300)
    assert report["tool_imported"] is False
    assert report["cwd_files"] == ["model.py"]
    return report, stdout


def _max_error(expected, actual) -> float:
    assert len(expected) == len(actual)
    worst = 0.0
    for left, right in zip(expected, actual):
        if isinstance(left, (list, tuple)):
            worst = max(worst, _max_error(left, right))
        else:
            worst = max(worst, abs(float(left) - float(right)))
    return worst


def _angle_error(expected, actual) -> float:
    worst = 0.0
    for left, right in zip(expected, actual):
        ln = math.sqrt(sum(float(v) ** 2 for v in left))
        rn = math.sqrt(sum(float(v) ** 2 for v in right))
        if ln == 0.0 or rn == 0.0:
            worst = max(worst, 0.0 if ln == rn else math.pi)
            continue
        dot = sum(float(a) * float(b) for a, b in zip(left, right)) / (ln * rn)
        # atan2 で小さな角度も安定して求める。
        cross = (
            left[1] * right[2] - left[2] * right[1],
            left[2] * right[0] - left[0] * right[2],
            left[0] * right[1] - left[1] * right[0],
        )
        angle = math.atan2(math.sqrt(sum(c * c for c in cross)) / (ln * rn), dot)
        worst = max(worst, angle)
    return worst


def _pairs(edges) -> set[tuple[int, int]]:
    return {(min(a, b), max(a, b)) for a, b in edges}


def compare_surface(source: dict, report: dict) -> dict:
    rebuilt = {mesh["mesh_id"]: mesh for mesh in report["meshes"]}
    assert set(rebuilt) == set(source["meshes"])
    summary = {
        "max_uv_error": 0.0,
        "max_vertex_normal_error": 0.0,
        "max_face_normal_error": 0.0,
        "max_corner_normal_error": 0.0,
        "max_normal_angle_error": 0.0,
        "max_float_color_error": 0.0,
        "max_byte_color_error": 0.0,
        "max_byte_color_srgb_error": 0.0,
        "max_matrix_error": 0.0,
        "max_vertex_error": 0.0,
    }
    for mesh_id, original in source["meshes"].items():
        actual = rebuilt[mesh_id]
        assert actual["faces"] == original["faces"]
        summary["max_vertex_error"] = max(summary["max_vertex_error"], _max_error(original["vertices"], actual["vertices"]))
        assert summary["max_vertex_error"] <= TOLERANCE
        assert _pairs(actual["edges"]) == _pairs(original["edges"])
        assert actual["smooth_flags"] == original["smooth_flags"]

        expected = original["surface"]
        got = actual["surface"]
        assert got["loop_vertices"] == expected["loop_vertices"]

        assert [layer["name"] for layer in got["uv_layers"]] == [layer["name"] for layer in expected["uv_layers"]]
        for left, right in zip(expected["uv_layers"], got["uv_layers"]):
            assert left["active"] == right["active"]
            assert left["active_render"] == right["active_render"]
            error = _max_error(left["coordinates"], right["coordinates"])
            summary["max_uv_error"] = max(summary["max_uv_error"], error)
            assert error <= TOLERANCE
        assert _pairs(got["seam_edges"]) == _pairs(expected["seam_edges"])
        assert _pairs(got["sharp_edges"]) == _pairs(expected["sharp_edges"])

        assert got["has_custom_normals"] == expected["has_custom_normals"]
        if expected["has_custom_normals"]:
            assert got["encoded_custom_normals"] == expected["encoded_custom_normals"]

        for key, label in (
            ("vertex_normals", "max_vertex_normal_error"),
            ("corner_normals", "max_corner_normal_error"),
        ):
            error = _max_error(expected[key], got[key])
            summary[label] = max(summary[label], error)
            assert error <= TOLERANCE, f"{original['name']} {key} error={error}"
            angle = _angle_error(expected[key], got[key])
            summary["max_normal_angle_error"] = max(summary["max_normal_angle_error"], angle)
            assert angle <= ANGLE_TOLERANCE, f"{original['name']} {key} angle={angle}"
        error = _max_error(original["normals"], actual["normals"])
        summary["max_face_normal_error"] = max(summary["max_face_normal_error"], error)
        assert error <= TOLERANCE
        angle = _angle_error(original["normals"], actual["normals"])
        summary["max_normal_angle_error"] = max(summary["max_normal_angle_error"], angle)
        assert angle <= ANGLE_TOLERANCE

        assert [(a["name"], a["data_type"], a["domain"]) for a in got["color_attributes"]] == [
            (a["name"], a["data_type"], a["domain"]) for a in expected["color_attributes"]
        ]
        assert got["active_color_index"] == expected["active_color_index"]
        assert got["render_color_index"] == expected["render_color_index"]
        for left, right in zip(expected["color_attributes"], got["color_attributes"]):
            error = _max_error(left["colors"], right["colors"])
            if left["data_type"] == "FLOAT_COLOR":
                summary["max_float_color_error"] = max(summary["max_float_color_error"], error)
                assert error <= TOLERANCE
            else:
                summary["max_byte_color_error"] = max(summary["max_byte_color_error"], error)
                srgb = _max_error(left["colors_srgb"], right["colors_srgb"])
                summary["max_byte_color_srgb_error"] = max(summary["max_byte_color_srgb_error"], srgb)
                assert error <= BYTE_TOLERANCE
                assert srgb <= BYTE_TOLERANCE

    objects = {item["object_id"]: item for item in report["objects"]}
    assert set(objects) == {item["object_id"] for item in source["objects"]}
    source_groups: dict[int, int] = {}
    rebuilt_groups: dict[int, int] = {}
    for original in source["objects"]:
        actual = objects[original["object_id"]]
        assert actual["parent_id"] == original["parent_id"]
        assert _max_error(original["scale"], actual["scale"]) <= TOLERANCE
        error = _max_error(original["matrix_world"], actual["matrix_world"])
        summary["max_matrix_error"] = max(summary["max_matrix_error"], error)
        assert error <= TOLERANCE
        if original["mesh_group"] is not None:
            assert source_groups.setdefault(original["mesh_group"], actual["mesh_group"]) == actual["mesh_group"]
            assert rebuilt_groups.setdefault(actual["mesh_group"], original["mesh_group"]) == original["mesh_group"]
    return summary


def _record(name: str, summary: dict) -> None:
    print(f"SURFACE {name} {json.dumps(summary)}")
    target = os.environ.get("SURFACE_REPORT")
    if target:
        path = Path(target)
        payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        payload[name] = summary
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _assert_clean(stdout: str) -> None:
    for code in SURFACE_WARNINGS:
        assert code not in stdout, code
    assert "PARTIAL_SCENE_RECONSTRUCTION" not in stdout


def _direct(blender_executable, tmp_path: Path, kind: str):
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, snapshot = _extract(blender_executable, source_dir, mode="direct", kind=kind)
    shutil.rmtree(source_dir)
    report, stdout = _reconstruct(blender_executable, tmp_path, scene)
    return scene, snapshot, report, stdout


def _by_name(snapshot: dict) -> dict:
    return {mesh["name"]: mesh for mesh in snapshot["meshes"].values()}


def test_uv_layers_are_reconstructed(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout = _direct(blender_executable, tmp_path, "uv")
    summary = compare_surface(snapshot, report)
    _assert_clean(stdout)
    meshes = _by_name(snapshot)
    assert meshes["NoUV"]["surface"]["uv_layers"] == []
    multi = meshes["MultiUV"]["surface"]
    assert [layer["name"] for layer in multi["uv_layers"]] == ["Base", "Outside", "ライトマップ"]
    assert [layer["active"] for layer in multi["uv_layers"]] == [False, False, True]
    assert [layer["active_render"] for layer in multi["uv_layers"]] == [False, True, False]
    outside = multi["uv_layers"][1]["coordinates"]
    assert any(u < 0.0 or v > 1.0 for u, v in outside)
    assert outside[0] == outside[1]
    assert len(multi["seam_edges"]) == 3
    # 面の頂点数は三角形、四角形、N-gon。
    assert {len(face) for face in meshes["MultiUV"]["faces"]} == {3, 4, 5}
    ir_multi = next(mesh for mesh in scene.meshes if mesh.name == "MultiUV")
    assert len(ir_multi.uv_layers[0].coordinates) == sum(len(face) for face in ir_multi.faces)
    _record("uv", summary)


def test_normals_are_reconstructed(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout = _direct(blender_executable, tmp_path, "normals")
    summary = compare_surface(snapshot, report)
    _assert_clean(stdout)
    rebuilt = {mesh["name"]: mesh for mesh in report["meshes"]}
    for name in ("Flat", "Smooth", "Mixed", "Sharp"):
        assert rebuilt[name]["surface"]["has_custom_normals"] is False
    assert rebuilt["Custom"]["surface"]["has_custom_normals"] is True
    assert len(rebuilt["Sharp"]["surface"]["sharp_edges"]) == 3
    assert True in rebuilt["Mixed"]["smooth_flags"] and False in rebuilt["Mixed"]["smooth_flags"]
    ir = {mesh.name: mesh for mesh in scene.meshes}
    assert ir["Smooth"].normals.custom is False
    assert ir["Custom"].normals.custom is True
    objects = {item["name"]: item for item in report["objects"]}
    assert objects["NegativeScale"]["scale"][0] < 0
    assert objects["NegativeScale"]["mesh_group"] == objects["Custom"]["mesh_group"]
    _record("normals", summary)


def test_color_attributes_are_reconstructed(blender_executable, tmp_path: Path) -> None:
    _, snapshot, report, stdout = _direct(blender_executable, tmp_path, "colors")
    summary = compare_surface(snapshot, report)
    _assert_clean(stdout)
    rebuilt = {mesh["name"]: mesh for mesh in report["meshes"]}
    assert rebuilt["NoColor"]["surface"]["color_attributes"] == []
    colors = rebuilt["Colors"]["surface"]
    assert [(a["name"], a["data_type"], a["domain"]) for a in colors["color_attributes"]] == [
        ("FloatPoint", "FLOAT_COLOR", "POINT"),
        ("FloatCorner", "FLOAT_COLOR", "CORNER"),
        ("BytePoint", "BYTE_COLOR", "POINT"),
        ("ByteCorner", "BYTE_COLOR", "CORNER"),
        ("頂点カラー", "FLOAT_COLOR", "CORNER"),
    ]
    assert colors["active_color_index"] == 3
    assert colors["render_color_index"] == 4
    assert colors["color_attributes"][0]["colors"][0][0] < 0.0
    _record("colors", summary)


def test_combined_model_is_reconstructed(blender_executable, tmp_path: Path) -> None:
    _, snapshot, report, stdout = _direct(blender_executable, tmp_path, "combined")
    summary = compare_surface(snapshot, report)
    _assert_clean(stdout)
    objects = {item["name"]: item for item in report["objects"]}
    assert objects["SharedA"]["mesh_group"] == objects["SharedB"]["mesh_group"]
    assert objects["TwinObject"]["mesh_group"] != objects["SharedA"]["mesh_group"]
    assert len(report["meshes"]) == 2
    shared = next(mesh for mesh in report["meshes"] if mesh["name"] == "Combined")
    assert shared["users"] == 2
    assert len(shared["surface"]["uv_layers"]) == 2
    assert len(shared["surface"]["color_attributes"]) == 2
    _record("combined", summary)


def _fbx_losses(direct: dict, imported: dict) -> dict:
    """FBX 書き出し・読み込みで失われた情報を、ツールの変換前に記録する。"""
    before = _by_name(direct)
    after = _by_name(imported)
    losses: dict[str, list[str]] = {}
    for name, original in before.items():
        imported_mesh = after.get(name)
        if imported_mesh is None:
            losses[name] = ["mesh_missing"]
            continue
        a = original["surface"]
        b = imported_mesh["surface"]
        found = []
        if [(l["active"], l["active_render"]) for l in a["uv_layers"]] != [(l["active"], l["active_render"]) for l in b["uv_layers"]]:
            found.append("uv_selection")
        if len(a["seam_edges"]) != len(b["seam_edges"]):
            found.append("seam_edges")
        if len(a["sharp_edges"]) != len(b["sharp_edges"]):
            found.append("sharp_edges")
        if original["smooth_flags"] != imported_mesh["smooth_flags"]:
            found.append("smooth_flags")
        if a["has_custom_normals"] != b["has_custom_normals"]:
            found.append("custom_normals")
        if [(c["data_type"], c["domain"]) for c in a["color_attributes"]] != [(c["data_type"], c["domain"]) for c in b["color_attributes"]]:
            found.append("color_type_domain")
        if (a["active_color_index"], a["render_color_index"]) != (b["active_color_index"], b["render_color_index"]):
            found.append("color_selection")
        if found:
            losses[name] = found
    return losses


@pytest.mark.parametrize("kind", ["uv", "normals", "colors", "combined"])
def test_fbx_surface_attributes_are_reconstructed(blender_executable, tmp_path: Path, kind: str) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    fbx = source_dir / f"{kind}.fbx"
    _, direct = _extract(blender_executable, source_dir, mode="direct", kind=kind, export=fbx)
    scene, imported = _extract(blender_executable, source_dir, mode="fbx", kind=kind, fbx=fbx)
    losses = _fbx_losses(direct, imported)
    shutil.rmtree(source_dir)
    report, stdout = _reconstruct(blender_executable, tmp_path, scene)
    # 比較基準は FBX から再インポートした Blender データ。ツールの変換だけを評価する。
    summary = compare_surface(imported, report)
    _assert_clean(stdout)
    summary["fbx_losses"] = losses
    _record(f"fbx-{kind}", summary)


def test_large_grid_performance(blender_executable, tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, snapshot = _extract(blender_executable, source_dir, mode="direct", kind="grid")
    shutil.rmtree(source_dir)
    assert len(scene.meshes[0].vertices) == 40401

    tracemalloc.start()
    started = time.perf_counter()
    source = PythonScriptGenerator().generate(scene)
    generation_seconds = time.perf_counter() - started
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    report, stdout = _reconstruct(blender_executable, tmp_path, scene, timed=True)
    summary = compare_surface(snapshot, report)
    _assert_clean(stdout)
    summary.update(
        {
            "extraction_seconds": snapshot["extraction_seconds"],
            "generation_seconds": generation_seconds,
            "generated_bytes": len(source.encode("utf-8")),
            "generation_peak_bytes": peak,
            "reconstruction_seconds": report["perf"]["execution_seconds"],
            "reconstruction_peak_bytes": report["perf"]["tracemalloc_peak_bytes"],
            "reconstruction_rss_before_bytes": report["perf"]["rss_before_bytes"],
            "reconstruction_rss_after_bytes": report["perf"]["rss_after_bytes"],
        }
    )
    _record("grid", summary)
