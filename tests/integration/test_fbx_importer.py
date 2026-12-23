import json
from pathlib import Path

from fbx_to_blender_python.blender_cli import run_blender_python


ROOT = Path(__file__).resolve().parents[2]
GENERATE_SCRIPT = ROOT / "tests" / "fixtures" / "generate_import_models.py"
ROUNDTRIP_SCRIPT = ROOT / "tests" / "fixtures" / "generate_test_model.py"
HARNESS_SCRIPT = ROOT / "tests" / "integration" / "importer_harness.py"


def _generate_fbx(blender_executable, tmp_path: Path, kind: str, filename: str = "model.fbx") -> Path:
    output = tmp_path / filename
    completed = run_blender_python(
        GENERATE_SCRIPT,
        ["--kind", kind, "--output", str(output)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert output.is_file()
    return output


def _run_import(
    blender_executable,
    fbx_path: Path,
    report_path: Path,
    *,
    keep_scene: bool = False,
    repeat: int = 1,
) -> tuple[int, dict]:
    args = ["--fbx", str(fbx_path), "--report", str(report_path), "--repeat", str(repeat)]
    if keep_scene:
        args.append("--keep-scene")
    completed = run_blender_python(HARNESS_SCRIPT, args, executable=blender_executable)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    return completed.returncode, report


def test_import_single_mesh(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "single")
    code, report = _run_import(blender_executable, fbx_path, tmp_path / "report.json")
    assert code == 0
    result = report["results"][0]
    assert result["object_count"] == 1
    assert result["objects"][0]["name"] == "SingleCube"
    assert result["objects"][0]["category"] == "MESH"


def test_import_multiple_meshes_and_parenting(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "multi")
    code, report = _run_import(blender_executable, fbx_path, tmp_path / "report.json")
    assert code == 0
    result = report["results"][0]
    names = {item["name"] for item in result["objects"]}
    assert names == {"ParentCube", "ChildCube", "SiblingCube"}
    child = next(item for item in result["objects"] if item["name"] == "ChildCube")
    assert child["parent_name"] == "ParentCube"
    assert "ParentCube" in result["root_object_names"]
    assert "SiblingCube" in result["root_object_names"]


def test_import_armature_model(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "armature")
    code, report = _run_import(blender_executable, fbx_path, tmp_path / "report.json")
    assert code == 0
    categories = {item["category"] for item in report["results"][0]["objects"]}
    assert "ARMATURE" in categories
    assert "MESH" in categories


def test_import_model_with_material(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "materials")
    code, report = _run_import(blender_executable, fbx_path, tmp_path / "report.json")
    assert code == 0
    assert report["results"][0]["objects"][0]["name"] == "MaterialCube"


def test_import_reuses_issue2_generated_model(blender_executable, tmp_path: Path) -> None:
    fbx_path = tmp_path / "issue2_model.fbx"
    generated = run_blender_python(
        ROUNDTRIP_SCRIPT,
        ["--output", str(fbx_path), "--report", str(tmp_path / "roundtrip.json")],
        executable=blender_executable,
    )
    assert generated.returncode == 0, generated.stdout + generated.stderr
    code, report = _run_import(blender_executable, fbx_path, tmp_path / "report.json")
    assert code == 0
    names = {item["name"] for item in report["results"][0]["objects"]}
    assert names == {"TestCube", "TestSphere", "TestChild"}


def test_import_japanese_and_space_path(blender_executable, tmp_path: Path) -> None:
    folder = tmp_path / "入力 データ"
    folder.mkdir()
    fbx_path = _generate_fbx(blender_executable, folder, "single", "モデル 01.fbx")
    code, report = _run_import(blender_executable, fbx_path, tmp_path / "report.json")
    assert code == 0
    assert report["results"][0]["object_count"] == 1


def test_import_corrupt_fbx_does_not_leave_objects(blender_executable, tmp_path: Path) -> None:
    fbx_path = tmp_path / "corrupt.fbx"
    fbx_path.write_bytes(b"Kaydara FBX Binary  \x00truncated")
    code, report = _run_import(blender_executable, fbx_path, tmp_path / "report.json")
    assert code == 1
    assert report["error"]["code"] in {"CORRUPT_FBX", "BLENDER_API"}
    assert report["after_names"] == []
    leftover = report["error"].get("leftover_objects") or []
    assert leftover == []


def test_import_into_existing_scene(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "single")
    code, report = _run_import(
        blender_executable,
        fbx_path,
        tmp_path / "report.json",
        keep_scene=True,
    )
    assert code == 0
    assert "ExistingObject" in report["before_names"]
    assert "ExistingObject" in report["after_names"]
    assert "SingleCube" in report["after_names"]
    imported_names = {item["name"] for item in report["results"][0]["objects"]}
    assert imported_names == {"SingleCube"}


def test_import_same_file_twice(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "single")
    code, report = _run_import(
        blender_executable,
        fbx_path,
        tmp_path / "report.json",
        repeat=2,
    )
    assert code == 0
    assert len(report["results"]) == 2
    assert report["results"][0]["objects"][0]["name"] == "SingleCube"
    second_name = report["results"][1]["objects"][0]["name"]
    assert second_name != "SingleCube"
    assert report["scene_object_count"] == 2


def test_import_camera_light_empty(blender_executable, tmp_path: Path) -> None:
    fbx_path = _generate_fbx(blender_executable, tmp_path, "misc")
    code, report = _run_import(blender_executable, fbx_path, tmp_path / "report.json")
    assert code == 0
    categories = {item["category"] for item in report["results"][0]["objects"]}
    assert categories == {"EMPTY", "CAMERA", "LIGHT"}
