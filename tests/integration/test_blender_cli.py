import json
from pathlib import Path

from fbx_to_blender_python.blender_cli import run_blender, run_blender_python


ROOT = Path(__file__).resolve().parents[2]
FIXTURE_SCRIPT = ROOT / "tests" / "fixtures" / "generate_test_model.py"
PROBE_SCRIPT = ROOT / "tests" / "integration" / "blender_cli_probe.py"


def test_blender_version(blender_executable) -> None:
    completed = run_blender(["--version"], executable=blender_executable)
    assert completed.returncode == 0
    assert "Blender" in completed.stdout


def test_background_python_and_bpy(blender_executable) -> None:
    completed = run_blender(
        [
            "--background",
            "--factory-startup",
            "--python-expr",
            "import bpy; print('BPY_VERSION', bpy.app.version_string)",
        ],
        executable=blender_executable,
    )
    assert completed.returncode == 0
    assert "BPY_VERSION" in completed.stdout


def test_cli_args_stdout_stderr_and_exit_code(blender_executable) -> None:
    completed = run_blender_python(
        PROBE_SCRIPT,
        ["--echo", "from-cli"],
        executable=blender_executable,
    )
    assert completed.returncode == 0
    assert "ARGS from-cli" in completed.stdout
    assert "stderr-probe" in completed.stderr


def test_nonzero_exit_code_is_propagated(blender_executable) -> None:
    completed = run_blender_python(
        PROBE_SCRIPT,
        ["--fail"],
        executable=blender_executable,
    )
    assert completed.returncode == 7
    assert "intentional failure" in completed.stderr


def test_fbx_roundtrip_of_generated_model(blender_executable, tmp_path: Path) -> None:
    fbx_path = tmp_path / "generated_model.fbx"
    report_path = tmp_path / "roundtrip_report.json"
    completed = run_blender_python(
        FIXTURE_SCRIPT,
        ["--output", str(fbx_path), "--report", str(report_path)],
        executable=blender_executable,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert fbx_path.is_file()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert all(report["apis"].values())
    assert report["before"]["object_count"] == 3
    assert report["after"]["object_count"] == 3
    names = {obj["name"] for obj in report["after"]["objects"]}
    assert names == {"TestCube", "TestSphere", "TestChild"}
    child = next(obj for obj in report["after"]["objects"] if obj["name"] == "TestChild")
    assert child["parent"] == "TestCube"
    assert report["diff_count"] == 0, report["diffs"]
