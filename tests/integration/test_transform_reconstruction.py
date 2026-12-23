import json
import os
import shutil
from pathlib import Path

import pytest
from test_mesh_reconstruction import _assert_standalone_source, _isolate, _run_isolated

from fbx_to_blender_python.blender_cli import run_blender_python
from fbx_to_blender_python.generators import PythonScriptGenerator
from fbx_to_blender_python.serialization import scene_from_json


ROOT = Path(__file__).resolve().parents[2]
GENERATE_SCRIPT = ROOT / "tests" / "fixtures" / "generate_transform_models.py"
EXTRACTION_HARNESS = ROOT / "tests" / "integration" / "transform_extraction_harness.py"
MAIN_SCRIPT = ROOT / "main.py"
TOLERANCE = 1e-4
EULER_MODES = ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX")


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
    return scene, snapshot


def _export_fbx(blender_executable, folder: Path, kind: str) -> Path:
    output = folder / f"{kind}.fbx"
    completed = run_blender_python(
        GENERATE_SCRIPT,
        ["--kind", kind, "--output", str(output)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return output


def _reconstruct(blender_executable, tmp_path: Path, scene) -> tuple[dict, str]:
    generated_dir = tmp_path / "generated"
    generated = PythonScriptGenerator().write(scene, generated_dir / "model.py")
    _assert_standalone_source(generated.read_text(encoding="utf-8"))
    isolated, target = _isolate(tmp_path, generated)
    shutil.rmtree(generated_dir)
    report, stdout = _run_isolated(blender_executable, isolated, target)
    assert report["tool_imported"] is False
    assert report["cwd_files"] == ["model.py"]
    return report, stdout


def _vector_error(expected, actual) -> float:
    return max((abs(float(a) - float(b)) for a, b in zip(expected, actual)), default=0.0)


def _matrix_error(expected, actual) -> float:
    return max(_vector_error(expected[row], actual[row]) for row in range(4))


def _quaternion_error(expected, actual) -> float:
    # q と -q は同じ回転。
    same = _vector_error(expected, actual)
    negated = _vector_error(expected, [-value for value in actual])
    return min(same, negated)


def _axis_angle_error(expected, actual) -> float:
    # 角度 0 の場合は軸を比較しない。
    angle_error = abs(float(expected[0]) - float(actual[0]))
    if abs(float(expected[0])) <= TOLERANCE:
        return angle_error
    return max(angle_error, _vector_error(expected[1:], actual[1:]))


def compare_transforms(source: dict, report: dict, *, substituted: dict[str, str] | None = None) -> dict:
    """元シーンのスナップショットと再構築結果を比較する。"""
    substituted = substituted or {}
    expected = {item["object_id"]: item for item in source["objects"]}
    rebuilt = {item["object_id"]: item for item in report["objects"]}
    assert set(rebuilt) == set(expected)
    assert len(report["objects"]) == len(source["objects"])

    summary = {
        "object_count": len(rebuilt),
        "max_matrix_error": 0.0,
        "max_world_vertex_error": 0.0,
        "max_rotation_error": 0.0,
    }
    source_groups: dict[int, int] = {}
    rebuilt_groups: dict[int, int] = {}

    for object_id, original in expected.items():
        actual = rebuilt[object_id]
        assert actual["name"] == original["name"]
        if object_id in substituted:
            assert original["type"] == substituted[object_id]
            assert actual["type"] == "EMPTY"
            assert actual["substituted_from"] == substituted[object_id]
        else:
            assert actual["type"] == original["type"]
        assert actual["parent_id"] == original["parent_id"]
        assert actual["rotation_mode"] == original["rotation_mode"]

        assert _vector_error(original["location"], actual["location"]) <= TOLERANCE
        assert _vector_error(original["world_location"], actual["world_location"]) <= TOLERANCE
        assert _vector_error(original["scale"], actual["scale"]) <= TOLERANCE

        mode = original["rotation_mode"]
        if mode in EULER_MODES:
            rotation_error = _vector_error(original["rotation_euler"], actual["rotation_euler"])
        elif mode == "QUATERNION":
            rotation_error = _quaternion_error(original["rotation_quaternion"], actual["rotation_quaternion"])
        else:
            rotation_error = _axis_angle_error(original["rotation_axis_angle"], actual["rotation_axis_angle"])
        summary["max_rotation_error"] = max(summary["max_rotation_error"], rotation_error)
        assert rotation_error <= TOLERANCE

        for key in ("matrix_parent_inverse", "matrix_local", "matrix_world"):
            error = _matrix_error(original[key], actual[key])
            summary["max_matrix_error"] = max(summary["max_matrix_error"], error)
            assert error <= TOLERANCE, f"{original['name']} {key} error={error}"

        if original["type"] == "MESH":
            assert len(original["world_vertices"]) == len(actual["world_vertices"])
            for expected_vertex, actual_vertex in zip(original["world_vertices"], actual["world_vertices"]):
                error = _vector_error(expected_vertex, actual_vertex)
                summary["max_world_vertex_error"] = max(summary["max_world_vertex_error"], error)
                assert error <= TOLERANCE
            source_group = original["mesh_group"]
            rebuilt_group = actual["mesh_group"]
            assert source_groups.setdefault(source_group, rebuilt_group) == rebuilt_group
            assert rebuilt_groups.setdefault(rebuilt_group, source_group) == source_group
    return summary


def _record(name: str, summary: dict) -> None:
    print(f"TRANSFORM {name} {json.dumps(summary)}")
    target = os.environ.get("TRANSFORM_REPORT")
    if target:
        path = Path(target)
        payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        payload[name] = summary
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _assert_no_transform_warnings(stdout: str) -> None:
    for code in (
        "TRANSFORM_NOT_RESTORED",
        "PARENT_NOT_RESTORED",
        "TRANSFORM_MATRIX_MISMATCH",
        "PARTIAL_SCENE_RECONSTRUCTION",
        "UNSUPPORTED_PARENT_TYPE",
    ):
        assert code not in stdout


def _direct(blender_executable, tmp_path: Path, kind: str):
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, snapshot = _extract(blender_executable, source_dir, mode="direct", kind=kind)
    shutil.rmtree(source_dir)
    report, stdout = _reconstruct(blender_executable, tmp_path, scene)
    return scene, snapshot, report, stdout


def _by_name(report: dict) -> dict:
    return {item["name"]: item for item in report["objects"]}


def test_transforms_are_reconstructed(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout = _direct(blender_executable, tmp_path, "transforms")
    summary = compare_transforms(snapshot, report)
    _assert_no_transform_warnings(stdout)

    objects = _by_name(report)
    assert objects["Origin"]["location"] == [0.0, 0.0, 0.0]
    assert _vector_error(objects["Moved"]["location"], (1.25, -2.5, 0.75)) <= TOLERANCE
    for mode in EULER_MODES:
        assert objects[f"Euler_{mode}"]["rotation_mode"] == mode
    assert objects["Quaternion"]["rotation_mode"] == "QUATERNION"
    assert objects["QuaternionNegated"]["rotation_mode"] == "QUATERNION"
    assert objects["AxisAngle"]["rotation_mode"] == "AXIS_ANGLE"
    assert _vector_error(objects["UniformScale"]["scale"], (2.5, 2.5, 2.5)) <= TOLERANCE
    assert _vector_error(objects["NonUniformScale"]["scale"], (2.0, 0.5, 1.25)) <= TOLERANCE
    assert _vector_error(objects["NegativeScale"]["scale"], (-1.0, 1.0, -2.0)) <= TOLERANCE

    # 頂点座標はローカル座標のまま。
    ir_meshes = {mesh.mesh_id: mesh for mesh in scene.meshes}
    for mesh in report["meshes"]:
        original = ir_meshes[mesh["mesh_id"]]
        for expected, actual in zip(original.vertices, mesh["vertices"]):
            assert _vector_error(expected, actual) <= TOLERANCE
    _record("transforms", summary)


def test_hierarchy_is_reconstructed(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout = _direct(blender_executable, tmp_path, "hierarchy")
    summary = compare_transforms(snapshot, report)
    _assert_no_transform_warnings(stdout)

    objects = _by_name(report)
    identity = [[1.0 if r == c else 0.0 for c in range(4)] for r in range(4)]
    assert objects["MeshChild"]["parent_name"] == "MeshParent"
    assert objects["LeafMesh"]["parent_name"] == "BranchMesh"
    assert objects["BranchMesh"]["parent_name"] == "MidEmpty"
    assert objects["MidEmpty"]["parent_name"] == "RootEmpty"
    assert objects["RootEmpty"]["type"] == "EMPTY"
    assert objects["RootEmpty"]["empty_display_type"] == "CUBE"
    assert abs(objects["RootEmpty"]["empty_display_size"] - 1.75) <= TOLERANCE
    assert objects["OtherRoot"]["parent_name"] is None
    assert _matrix_error(objects["InverseChild"]["matrix_parent_inverse"], identity) > 0.5
    assert _matrix_error(objects["InverseGrandchild"]["matrix_parent_inverse"], identity) > 0.5

    shared = {objects[name]["mesh_group"] for name in ("BranchMesh", "LeafMesh", "OtherRoot", "InverseGrandchild")}
    assert len(shared) == 1
    assert objects["BranchMesh"]["location"] != objects["OtherRoot"]["location"]
    _record("hierarchy", summary)


def test_unsupported_parent_is_substituted(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout = _direct(blender_executable, tmp_path, "unsupported_hierarchy")
    ids = {obj.name: obj.object_id for obj in scene.objects}
    # 階層に関係しないライトは生成しない。
    snapshot["objects"] = [item for item in snapshot["objects"] if item["name"] != "Lamp"]
    summary = compare_transforms(
        snapshot,
        report,
        substituted={ids["Rig"]: "ARMATURE", ids["Cam"]: "CAMERA"},
    )
    assert "OBJECT_SUBSTITUTED" in stdout
    assert "PARENT_SUBSTITUTED" in stdout
    assert "OBJECT_NOT_RESTORED" in stdout
    assert "PARTIAL_SCENE_RECONSTRUCTION" in stdout
    assert "ARMATURES_NOT_RESTORED" in stdout
    assert "TRANSFORM_MATRIX_MISMATCH" not in stdout
    _record("unsupported_hierarchy", summary)


def test_special_parenting_is_diagnosed(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, stdout = _direct(blender_executable, tmp_path, "special_parenting")
    objects = _by_name(report)
    assert objects["BoneChild"]["parent_name"] == "BoneRig"
    assert objects["BoneChild"]["parent_type"] == "OBJECT"
    assert "UNSUPPORTED_PARENT_TYPE" in stdout
    assert "TRANSFORM_NOT_RESTORED" in stdout
    assert "TRANSFORM_MATRIX_MISMATCH" in stdout
    assert "未対応の親子関係形式 BONE" in stdout
    assert "delta_location" in stdout
    # 行列で上書きしていないことを確認する。
    assert _vector_error(objects["DeltaObject"]["location"], (1.0, 0.0, 0.0)) <= TOLERANCE
    original = {item["name"]: item for item in snapshot["objects"]}
    assert _matrix_error(original["DeltaObject"]["matrix_world"], objects["DeltaObject"]["matrix_world"]) > 1.0


@pytest.mark.parametrize("kind", ["transforms", "hierarchy"])
def test_fbx_transforms_are_reconstructed(blender_executable, tmp_path: Path, kind: str) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    fbx = _export_fbx(blender_executable, source_dir, kind)
    scene, snapshot = _extract(blender_executable, source_dir, mode="fbx", kind=kind, fbx=fbx)

    generated = tmp_path / "cli_model.py"
    cli_ir = source_dir / "cli.ir.json"
    completed = run_blender_python(
        MAIN_SCRIPT,
        ["--input", str(fbx), "--output", str(generated), "--output-ir", str(cli_ir)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    cli_scene = scene_from_json(cli_ir.read_text(encoding="utf-8"))
    # CLI は工場出荷時のオブジェクトと名前が衝突しうるため、IR 同士の Transform を確認する。
    assert [obj.transform for obj in cli_scene.objects] == [obj.transform for obj in scene.objects]
    _assert_standalone_source(generated.read_text(encoding="utf-8"))

    isolated, target = _isolate(tmp_path, generated)
    generated.unlink()
    shutil.rmtree(source_dir)
    assert not fbx.exists()

    report, stdout = _run_isolated(blender_executable, isolated, target)
    assert report["tool_imported"] is False
    assert report["cwd_files"] == ["model.py"]
    # 名前の衝突で変わった名前は CLI の IR を基準にする。
    cli_names = {obj.object_id: obj.name for obj in cli_scene.objects}
    for item in snapshot["objects"]:
        item["name"] = cli_names[item["object_id"]]
    summary = compare_transforms(snapshot, report)
    _assert_no_transform_warnings(stdout)
    _record(f"fbx-{kind}", summary)
