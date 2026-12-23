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


def test_blender_script_args_strips_blender_prefix() -> None:
    main = load_main()
    args = main.blender_script_args(
        ["blender", "--background", "--python", "main.py", "--", "--input", "a.fbx", "--output", "a.py"]
    )
    assert args == ["--input", "a.fbx", "--output", "a.py"]


def test_main_reports_unimplemented(capsys) -> None:
    main = load_main()
    code = main.main(["--input", "model.fbx", "--output", "model.py"])
    captured = capsys.readouterr()
    assert code == 2
    assert "未実装" in captured.out
