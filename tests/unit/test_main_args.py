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


def test_main_requires_blender_for_fbx(tmp_path: Path, capsys) -> None:
    main = load_main()
    fbx_path = tmp_path / "model.fbx"
    fbx_path.write_bytes(b"Kaydara FBX Binary  \x00" + b"\x00" * 16)
    code = main.main(["--input", str(fbx_path), "--output", str(tmp_path / "model.py")])
    captured = capsys.readouterr()
    assert code == 2
    assert "Blender 内で実行してください" in captured.out
    assert "BPY_UNAVAILABLE" in captured.out
    assert not (tmp_path / "model.py").exists()


def test_ir_input_paths() -> None:
    main = load_main()
    parsed = main.parse_args(["--input-ir", "model.json", "--output", "model.py"])
    assert main.ir_input_path(parsed).name == "model.json"
    parsed = main.parse_args(["--input", "model.json", "--output", "model.py"])
    assert main.ir_input_path(parsed).name == "model.json"
    parsed = main.parse_args(["--input", "model.fbx", "--output", "model.py"])
    assert main.ir_input_path(parsed) is None


def test_main_generates_python_from_ir_json(tmp_path: Path, capsys) -> None:
    from ir_builders import mesh_object, quad_mesh

    from fbx_to_blender_python.schema import SceneData
    from fbx_to_blender_python.serialization import scene_to_json

    main = load_main()
    mesh = quad_mesh()
    scene = SceneData(objects=[mesh_object(index=0, name="Quad", mesh_id=mesh.mesh_id)], meshes=[mesh])
    ir_path = tmp_path / "scene.json"
    ir_path.write_text(scene_to_json(scene), encoding="utf-8")
    output = tmp_path / "model.py"
    code = main.main(["--input-ir", str(ir_path), "--output", str(output)])
    captured = capsys.readouterr()
    assert code == 0, captured.out
    assert "wrote_python:" in captured.out
    source = output.read_text(encoding="utf-8")
    compile(source, str(output), "exec")
    assert "bpy.data.meshes.new('Quad')" in source


def test_main_rejects_invalid_ir_json(tmp_path: Path, capsys) -> None:
    from ir_builders import quad_mesh

    from fbx_to_blender_python.schema import SceneData
    from fbx_to_blender_python.serialization import scene_to_json

    main = load_main()
    mesh = quad_mesh()
    mesh.faces = [[0, 1, 9]]
    ir_path = tmp_path / "scene.json"
    ir_path.write_text(scene_to_json(SceneData(meshes=[mesh])), encoding="utf-8")
    output = tmp_path / "model.py"
    code = main.main(["--input-ir", str(ir_path), "--output", str(output)])
    captured = capsys.readouterr()
    assert code == 1
    assert "VALIDATION_FAILED" in captured.out
    assert not output.exists()


def test_main_rejects_unknown_output_extension(tmp_path: Path, capsys) -> None:
    main = load_main()
    ir_path = tmp_path / "scene.json"
    ir_path.write_text("{}", encoding="utf-8")
    code = main.main(["--input-ir", str(ir_path), "--output", str(tmp_path / "model.txt")])
    captured = capsys.readouterr()
    assert code == 1
    assert "INVALID_OUTPUT_EXTENSION" in captured.out
