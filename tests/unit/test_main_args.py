import importlib.util
from pathlib import Path


def load_main():
    path = Path(__file__).resolve().parents[2] / "main.py"
    spec = importlib.util.spec_from_file_location("fbx_main", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_parse_args() -> None:
    main = load_main()
    parsed = main.parse_args(["--input", "model.fbx", "--output", "model.py"])
    assert parsed.input == "model.fbx"
    assert parsed.output == "model.py"
    assert parsed.output_ir is None


def test_parse_args_accepts_output_ir() -> None:
    main = load_main()
    parsed = main.parse_args(["--input", "model.fbx", "--output-ir", "model.json"])
    assert parsed.output_ir == "model.json"
    assert main.ir_output_path(parsed).name == "model.json"


def test_json_output_argument_is_treated_as_ir() -> None:
    main = load_main()
    parsed = main.parse_args(["--input", "model.fbx", "--output", "model.json"])
    assert main.ir_output_path(parsed).name == "model.json"
    assert main.python_output_path(parsed) is None


def test_blender_script_args_strips_blender_prefix() -> None:
    main = load_main()
    args = main.blender_script_args(
        ["blender", "--background", "--python", "main.py", "--", "--input", "a.fbx", "--output", "a.py"]
    )
    assert args == ["--input", "a.fbx", "--output", "a.py"]


def test_main_reports_missing_file(capsys) -> None:
    main = load_main()
    code = main.main(["--input", "missing-model.fbx", "--output", "model.py"])
    captured = capsys.readouterr()
    assert code == 1
    assert "FILE_NOT_FOUND" in captured.out


def test_main_reports_unimplemented_after_validation(tmp_path: Path, capsys) -> None:
    main = load_main()
    fbx_path = tmp_path / "model.fbx"
    fbx_path.write_bytes(b"Kaydara FBX Binary  \x00" + b"\x00" * 16)
    code = main.main(["--input", str(fbx_path), "--output", str(tmp_path / "model.py")])
    captured = capsys.readouterr()
    assert code == 2
    assert "未実装" in captured.out
