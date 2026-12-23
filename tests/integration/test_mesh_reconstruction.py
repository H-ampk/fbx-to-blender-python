import json
import os
import shutil
import time
import tracemalloc
from pathlib import Path

import pytest

from fbx_to_blender_python.blender_cli import run_blender, run_blender_python
from fbx_to_blender_python.generators import PythonScriptGenerator
from fbx_to_blender_python.serialization import scene_from_json


ROOT = Path(__file__).resolve().parents[2]
GENERATE_SCRIPT = ROOT / "tests" / "fixtures" / "generate_mesh_models.py"
EXTRACTION_HARNESS = ROOT / "tests" / "integration" / "extraction_harness.py"
RECONSTRUCTION_HARNESS = ROOT / "tests" / "integration" / "reconstruction_harness.py"
MAIN_SCRIPT = ROOT / "main.py"
TOLERANCE = 1e-4


def _generate_fbx(blender_executable, folder: Path, kind: str) -> Path:
    output = folder / f"{kind}.fbx"
    completed = run_blender_python(
        GENERATE_SCRIPT,
        ["--kind", kind, "--output", str(output)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output.is_file()
    return output


def _extract(blender_executable, folder: Path, *, mode: str, kind: str, fbx: Path | None = None):
    ir_path = folder / f"{kind}.ir.json"
    snapshot_path = folder / f"{kind}.snapshot.json"
    args = ["--mode", mode, "--kind", kind, "--ir", str(ir_path), "--snapshot", str(snapshot_path)]
    if fbx is not None:
        args.extend(["--fbx", str(fbx)])
    completed = run_blender_python(EXTRACTION_HARNESS, args, executable=blender_executable, timeout=180)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    scene = scene_from_json(ir_path.read_text(encoding="utf-8"))
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    return scene, snapshot, ir_path


def _isolated_env() -> dict[str, str]:
    return {"PYTHONPATH": "", "PYTHONSAFEPATH": "1", "PYTHONNOUSERSITE": "1"}


def _assert_standalone_source(source: str) -> None:
    for token in ("fbx_to_blender_python", "import_scene", "fbx_import", ".fbx", ".json", "open("):
        assert token not in source


def _run_isolated(
    blender_executable,
    isolated: Path,
    generated: Path,
    *,
    scene: str = "empty",
    collision_name: str = "Cube",
    timed: bool = False,
    timeout: float = 120,
) -> tuple[dict, str]:
    """生成スクリプトだけを隔離ディレクトリで別 Blender プロセスにより実行する。"""
    report = isolated.parent / f"{isolated.name}.report.json"
    common = ["--report", str(report), "--scene", scene, "--collision-name", collision_name]
    args = ["--background", "--factory-startup", "--python-exit-code", "1"]
    args += ["--python", str(_stage_script(isolated.parent, "setup"))]
    if timed:
        args += ["--python", str(_stage_script(isolated.parent, "timed"))]
        common += ["--generated", str(generated)]
    else:
        args += ["--python", str(generated)]
        args += ["--python", str(_stage_script(isolated.parent, "probe"))]
    args += ["--", *common]
    completed = run_blender(
        args,
        executable=blender_executable,
        timeout=timeout,
        env=_isolated_env(),
        cwd=isolated,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    payload = json.loads(report.read_text(encoding="utf-8"))
    return payload, completed.stdout


def _stage_script(folder: Path, stage: str) -> Path:
    """ハーネスの段階を固定した起動スクリプト。隔離ディレクトリの外に置く。"""
    path = folder / f"stage_{stage}.py"
    path.write_text(
        "import os\n"
        "import runpy\n"
        f"os.environ['RECONSTRUCTION_STAGE'] = {stage!r}\n"
        f"runpy.run_path({str(RECONSTRUCTION_HARNESS)!r}, run_name='__main__')\n",
        encoding="utf-8",
    )
    return path


def _isolate(tmp_path: Path, generated: Path) -> tuple[Path, Path]:
    isolated = tmp_path / "isolated"
    isolated.mkdir()
    target = isolated / "model.py"
    shutil.copyfile(generated, target)
    return isolated, target


def _face_normal(vertices, face) -> tuple[float, float, float]:
    # Newell 法で面の向きを求める。
    nx = ny = nz = 0.0
    for index, current in enumerate(face):
        following = face[(index + 1) % len(face)]
        x1, y1, z1 = vertices[current]
        x2, y2, z2 = vertices[following]
        nx += (y1 - y2) * (z1 + z2)
        ny += (z1 - z2) * (x1 + x2)
        nz += (x1 - x2) * (y1 + y2)
    length = (nx * nx + ny * ny + nz * nz) ** 0.5
    if length == 0.0:
        return (0.0, 0.0, 0.0)
    return (nx / length, ny / length, nz / length)


def _undirected(edge) -> tuple[int, int]:
    a, b = int(edge[0]), int(edge[1])
    return (a, b) if a <= b else (b, a)


def compare_reconstruction(scene, report: dict) -> dict:
    """IR と再構築結果を比較し、項目ごとの結果を返す。"""
    mesh_objects = [obj for obj in scene.objects if obj.object_type == "MESH"]
    rebuilt_objects = {item["object_id"]: item for item in report["objects"]}
    rebuilt_meshes = {item["mesh_id"]: item for item in report["meshes"]}

    assert len(report["collections"]) == 1
    assert len(rebuilt_meshes) == len(scene.meshes)
    rebuilt_mesh_ids = {item["object_id"] for item in report["objects"] if item["type"] == "MESH"}
    assert rebuilt_mesh_ids == {obj.object_id for obj in mesh_objects}
    # MESH 以外に生成されるのは EMPTY と ARMATURE。
    assert all(item["type"] in {"MESH", "EMPTY", "ARMATURE"} for item in report["objects"])

    summary = {
        "mesh_count": len(rebuilt_meshes),
        "object_count": len(rebuilt_mesh_ids),
        "edge_order_preserved": True,
        "edge_topology_preserved": True,
        "max_vertex_error": 0.0,
    }

    for mesh in scene.meshes:
        rebuilt = rebuilt_meshes[mesh.mesh_id]
        assert rebuilt["name"] == mesh.name
        assert len(rebuilt["vertices"]) == len(mesh.vertices)
        assert len(rebuilt["edges"]) == len(mesh.edges)
        assert len(rebuilt["faces"]) == len(mesh.faces)
        for expected, actual in zip(mesh.vertices, rebuilt["vertices"]):
            for left, right in zip(expected, actual):
                error = abs(float(left) - float(right))
                summary["max_vertex_error"] = max(summary["max_vertex_error"], error)
                assert error <= TOLERANCE

        expected_edges = [list(edge) for edge in mesh.edges]
        if expected_edges != rebuilt["edges"]:
            summary["edge_order_preserved"] = False
        assert sorted(_undirected(edge) for edge in expected_edges) == sorted(
            _undirected(edge) for edge in rebuilt["edges"]
        )

        assert [list(face) for face in mesh.faces] == rebuilt["faces"]
        for face, actual_normal in zip(mesh.faces, rebuilt["normals"]):
            expected_normal = _face_normal(mesh.vertices, face)
            for left, right in zip(expected_normal, actual_normal):
                assert abs(left - right) <= TOLERANCE
        assert [bool(flag) for flag in mesh.smooth_flags] == rebuilt["smooth_flags"]

    sharing: dict[str, int] = {}
    groups: dict[int, str] = {}
    for obj in mesh_objects:
        rebuilt = rebuilt_objects[obj.object_id]
        assert rebuilt["type"] == "MESH"
        assert rebuilt["name"] == obj.name
        assert rebuilt["mesh"]["mesh_id"] == obj.data_id
        group = rebuilt["mesh_group"]
        assert sharing.setdefault(obj.data_id, group) == group
        assert groups.setdefault(group, obj.data_id) == obj.data_id
        # Issue #7 以降は Transform と親子関係も復元する。
        if obj.parent_id is None:
            assert rebuilt["parent_id"] is None
        else:
            assert rebuilt["parent_id"] == obj.parent_id
            assert rebuilt["parent_name"] == rebuilt_objects[obj.parent_id]["name"]
        for expected, actual in zip(obj.transform.location, rebuilt["location"]):
            assert abs(float(expected) - float(actual)) <= TOLERANCE
        for expected, actual in zip(obj.transform.scale, rebuilt["scale"]):
            assert abs(float(expected) - float(actual)) <= TOLERANCE
    return summary


def _reconstruct_from_ir(blender_executable, tmp_path: Path, ir_scene, **kwargs):
    scene = ir_scene
    generated_dir = tmp_path / "generated"
    generated = PythonScriptGenerator().write(scene, generated_dir / "model.py")
    _assert_standalone_source(generated.read_text(encoding="utf-8"))
    isolated, target = _isolate(tmp_path, generated)
    shutil.rmtree(generated_dir)
    report, stdout = _run_isolated(blender_executable, isolated, target, **kwargs)
    assert report["tool_imported"] is False
    assert report["cwd_files"] == ["model.py"]
    return report, stdout


@pytest.mark.parametrize("kind", ["cube", "sphere", "plane", "triangle", "quad", "ngon"])
def test_fbx_shapes_are_reconstructed(blender_executable, tmp_path: Path, kind: str) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    fbx = _generate_fbx(blender_executable, source_dir, kind)
    scene, snapshot, ir_path = _extract(blender_executable, source_dir, mode="fbx", kind=kind, fbx=fbx)

    generated = tmp_path / "cli_model.py"
    cli_ir = source_dir / "cli.ir.json"
    completed = run_blender_python(
        MAIN_SCRIPT,
        ["--input", str(fbx), "--output", str(generated), "--output-ir", str(cli_ir)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "wrote_python:" in completed.stdout
    # CLI は既存シーンを消さないため、工場出荷時の Cube と衝突して名前が変わることがある。
    # 比較基準は同じ CLI 実行で得た IR とする。
    cli_scene = scene_from_json(cli_ir.read_text(encoding="utf-8"))
    assert [mesh.vertices for mesh in cli_scene.meshes] == [mesh.vertices for mesh in scene.meshes]
    scene = cli_scene
    _assert_standalone_source(generated.read_text(encoding="utf-8"))

    isolated, target = _isolate(tmp_path, generated)
    generated.unlink()
    # 元 FBX と IR JSON を参照できない状態にする。
    shutil.rmtree(source_dir)
    assert not fbx.exists() and not ir_path.exists()

    report, stdout = _run_isolated(blender_executable, isolated, target)
    assert "reconstructed:" in stdout
    assert report["tool_imported"] is False
    assert report["cwd_files"] == ["model.py"]
    summary = compare_reconstruction(scene, report)

    # 抽出元の Blender データとも直接比較する。
    source_meshes = [item for item in snapshot["objects"] if item["mesh"] is not None]
    assert summary["object_count"] == len(source_meshes)
    assert summary["mesh_count"] == snapshot["mesh_datablock_count"]
    print(f"RECONSTRUCTION {kind} {json.dumps(summary)}")


@pytest.mark.parametrize(
    "kind",
    ["isolated_verts", "isolated_edges", "empty", "multi", "shared", "independent_same_shape", "smooth"],
)
def test_direct_geometry_is_reconstructed(blender_executable, tmp_path: Path, kind: str) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, _, _ = _extract(blender_executable, source_dir, mode="direct", kind=kind)
    shutil.rmtree(source_dir)
    report, _ = _reconstruct_from_ir(blender_executable, tmp_path, scene)
    summary = compare_reconstruction(scene, report)
    if kind == "shared":
        assert summary["mesh_count"] == 1
        assert summary["object_count"] == 2
        assert report["meshes"][0]["users"] == 2
    if kind == "independent_same_shape":
        assert summary["mesh_count"] == 2
    if kind == "isolated_edges":
        assert len(scene.meshes[0].edges) == 4
    print(f"RECONSTRUCTION {kind} {json.dumps(summary)}")


@pytest.mark.parametrize("kind", ["shared", "multi", "japanese", "suffix", "smooth", "parent", "transforms"])
def test_fbx_structure_is_reconstructed(blender_executable, tmp_path: Path, kind: str) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    fbx = _generate_fbx(blender_executable, source_dir, kind)
    scene, _, _ = _extract(blender_executable, source_dir, mode="fbx", kind=kind, fbx=fbx)
    shutil.rmtree(source_dir)
    report, stdout = _reconstruct_from_ir(blender_executable, tmp_path, scene)
    summary = compare_reconstruction(scene, report)
    if kind == "japanese":
        assert report["objects"][0]["name"] == "立方体オブジェクト"
    if kind == "suffix":
        assert report["objects"][0]["name"] == "Cube.001"
    if kind in {"parent", "transforms"}:
        assert "PARTIAL_SCENE_RECONSTRUCTION" not in stdout
        assert "TRANSFORM_NOT_RESTORED" not in stdout
        assert "TRANSFORM_MATRIX_MISMATCH" not in stdout
    print(f"RECONSTRUCTION fbx-{kind} {json.dumps(summary)}")


def test_unsupported_objects_are_reported(blender_executable, tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, _, _ = _extract(blender_executable, source_dir, mode="direct", kind="unsupported")
    shutil.rmtree(source_dir)
    report, stdout = _reconstruct_from_ir(blender_executable, tmp_path, scene)
    compare_reconstruction(scene, report)
    assert sorted(item["type"] for item in report["objects"]) == ["ARMATURE", "MESH"]
    assert stdout.count("OBJECT_NOT_RESTORED") >= 2
    # マテリアルは Issue #9 で復元する。未対応のモディファイアは引き続き診断する。
    assert "MESH_DATA_NOT_RESTORED" not in stdout
    assert "OBJECT_DATA_NOT_RESTORED" in stdout
    assert "UnsupportedMat" in report["materials"]


def test_existing_scene_is_preserved(blender_executable, tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, _, _ = _extract(blender_executable, source_dir, mode="direct", kind="cube")
    shutil.rmtree(source_dir)
    report, stdout = _reconstruct_from_ir(
        blender_executable, tmp_path, scene, scene="existing", collision_name="Cube"
    )
    existing = {item["name"]: item for item in report["existing_objects"]}
    # 工場出荷時の Cube と、追加した同名オブジェクトが残っている。
    assert "Cube" in existing
    assert existing["Cube"]["marker"] is None
    markers = [item for item in report["existing_objects"] if item["marker"] == "keep"]
    assert len(markers) == 1
    assert markers[0]["data_name"] == "UserExistingMesh"
    assert "Camera" in existing and "Light" in existing
    assert "UserExistingMaterial" in report["materials"]

    assert report["collections"] == ["ReconstructedModel.001"]
    assert "ReconstructedModel" in report["all_collections"]
    rebuilt = report["objects"][0]
    assert rebuilt["name"] not in existing
    assert rebuilt["name"].startswith("Cube.")
    assert "OBJECT_RENAMED" in stdout


def test_cli_writes_python_and_ir_together(blender_executable, tmp_path: Path) -> None:
    fbx = _generate_fbx(blender_executable, tmp_path, "cube")
    python_path = tmp_path / "model.py"
    ir_path = tmp_path / "model.json"
    completed = run_blender_python(
        MAIN_SCRIPT,
        ["--input", str(fbx), "--output", str(python_path), "--output-ir", str(ir_path)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert python_path.is_file() and ir_path.is_file()
    scene = scene_from_json(ir_path.read_text(encoding="utf-8"))
    assert python_path.read_text(encoding="utf-8") == PythonScriptGenerator().generate(scene)

    # IR JSON から Blender 外で再生成しても同じ結果になる。
    regenerated = tmp_path / "from_ir.py"
    PythonScriptGenerator().write(scene, regenerated)
    assert regenerated.read_bytes() == python_path.read_bytes()


def test_large_mesh_performance(blender_executable, tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, _, _ = _extract(blender_executable, source_dir, mode="direct", kind="large")
    shutil.rmtree(source_dir)

    generator = PythonScriptGenerator()
    tracemalloc.start()
    started = time.perf_counter()
    source = generator.generate(scene)
    generation_seconds = time.perf_counter() - started
    _, generation_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    isolated = tmp_path / "isolated"
    isolated.mkdir()
    target = isolated / "model.py"
    target.write_text(source, encoding="utf-8", newline="\n")
    report, _ = _run_isolated(blender_executable, isolated, target, timed=True, timeout=300)
    summary = compare_reconstruction(scene, report)
    mesh = report["meshes"][0]
    perf = {
        "generation_seconds": generation_seconds,
        "generation_tracemalloc_peak_bytes": generation_peak,
        "python_bytes": target.stat().st_size,
        "execution_seconds": report["perf"]["execution_seconds"],
        "execution_tracemalloc_peak_bytes": report["perf"]["tracemalloc_peak_bytes"],
        "execution_rss_before_bytes": report["perf"]["rss_before_bytes"],
        "execution_rss_after_bytes": report["perf"]["rss_after_bytes"],
        "vertices": len(mesh["vertices"]),
        "edges": len(mesh["edges"]),
        "faces": len(mesh["faces"]),
        "edge_order_preserved": summary["edge_order_preserved"],
    }
    assert perf["vertices"] == 201 * 201
    assert perf["faces"] == 200 * 200
    (tmp_path / "reconstruction.perf.json").write_text(json.dumps(perf, indent=2), encoding="utf-8")
    print("PERF " + json.dumps(perf))
    if os.environ.get("RECONSTRUCTION_PERF_REPORT"):
        Path(os.environ["RECONSTRUCTION_PERF_REPORT"]).write_text(json.dumps(perf, indent=2), encoding="utf-8")
