import ast
import copy
import subprocess
import sys
from pathlib import Path

import pytest
from fake_bpy import make_fake_bpy, run_generated
from ir_builders import full_scene, mesh_object, quad_mesh, triangle_mesh, weighted_mesh_scene

from fbx_to_blender_python.generators import GenerationError, PythonScriptGenerator
from fbx_to_blender_python.generators.helpers import py_float, py_index, py_str
from fbx_to_blender_python.generators.script import collect_diagnostics, generate_script
from fbx_to_blender_python.schema import SceneData, TransformData
from fbx_to_blender_python.serialization import scene_to_json

ROOT = Path(__file__).resolve().parents[2]


def _simple_scene() -> SceneData:
    mesh = quad_mesh()
    obj = mesh_object(index=0, name="Quad", mesh_id=mesh.mesh_id)
    obj.transform = TransformData()
    return SceneData(objects=[obj], meshes=[mesh])


def _top_level_functions(source: str) -> list[str]:
    return [node.name for node in ast.parse(source).body if isinstance(node, ast.FunctionDef)]


def test_script_structure() -> None:
    source = PythonScriptGenerator().generate(_simple_scene())
    functions = _top_level_functions(source)
    for name in (
        "create_meshes",
        "create_objects",
        "create_collection",
        "restore_transforms",
        "restore_hierarchy",
        "restore_uvs",
        "restore_materials",
        "create_armatures",
        "apply_weights",
        "create_shape_keys",
        "main",
    ):
        assert name in functions
    assert source.rstrip().endswith('if __name__ == "__main__":\n    main()')
    assert "meshes = {}" in source
    assert "objects = {}" in source


def test_script_is_self_contained() -> None:
    source = PythonScriptGenerator().generate(full_scene())
    tree = ast.parse(source)
    modules = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            modules.append(node.module)
    assert modules == ["bpy", "mathutils"]
    forbidden = (
        "fbx_to_blender_python",
        "import_scene",
        "fbx_import",
        ".fbx",
        "open(",
        "read_factory_settings",
        "read_homefile",
        ".remove(",
        "select_all",
        "urllib",
        "socket",
        "requests",
        "subprocess",
    )
    for token in forbidden:
        assert token not in source


def test_license_notice_is_present() -> None:
    source = PythonScriptGenerator().generate(_simple_scene())
    assert "元モデルの利用規約が引き続き適用される" in source


def test_generated_source_compiles() -> None:
    for scene in (_simple_scene(), full_scene(), weighted_mesh_scene(), SceneData()):
        source = PythonScriptGenerator().generate(scene)
        compile(source, "<generated>", "exec")


def test_generation_is_deterministic() -> None:
    generator = PythonScriptGenerator()
    scene = full_scene()
    first = generator.generate(scene)
    second = generator.generate(copy.deepcopy(scene))
    assert first == second
    assert generator.generate_from_json(scene_to_json(scene)) == first


def test_invalid_ir_is_rejected() -> None:
    scene = _simple_scene()
    scene.meshes[0].faces = [[0, 1, 99]]
    with pytest.raises(GenerationError) as info:
        PythonScriptGenerator().generate(scene)
    assert info.value.code == "VALIDATION_FAILED"
    assert any("INVALID_VERTEX_INDEX" in detail for detail in info.value.details)


def test_duplicate_ids_are_rejected() -> None:
    scene = _simple_scene()
    scene.meshes.append(quad_mesh(name="Duplicate"))
    with pytest.raises(GenerationError) as info:
        PythonScriptGenerator().generate(scene)
    assert info.value.code == "VALIDATION_FAILED"


def test_ir_is_not_modified() -> None:
    scene = weighted_mesh_scene()
    before = copy.deepcopy(scene)
    PythonScriptGenerator().generate(scene)
    assert scene == before


def test_substituted_parent_is_reported(capsys) -> None:
    scene = weighted_mesh_scene()
    for armature in scene.armatures:
        armature.extracted = False
    codes = [item.code for item in collect_diagnostics(scene)]
    assert codes[0] == "PARTIAL_SCENE_RECONSTRUCTION"
    assert "PARENT_SUBSTITUTED" in codes
    assert "TRANSFORM_NOT_RESTORED" not in codes
    assert "PARENT_NOT_RESTORED" not in codes
    source = PythonScriptGenerator().generate(scene)
    assert "完全なシーン再現ではありません" in source
    run_generated(source)
    output = capsys.readouterr().out
    assert "PARTIAL_SCENE_RECONSTRUCTION" in output
    assert "OBJECT_SUBSTITUTED" in output


def test_default_transform_is_not_reported() -> None:
    codes = [item.code for item in collect_diagnostics(_simple_scene())]
    assert "PARTIAL_SCENE_RECONSTRUCTION" not in codes
    assert "TRANSFORM_NOT_RESTORED" not in codes


def test_existing_scene_is_preserved() -> None:
    fake = make_fake_bpy()
    mesh = fake.data.meshes.new("UserMesh")
    user_obj = fake.data.objects.new("UserObject", mesh)
    fake.context.scene.collection.objects.link(user_obj)
    material = fake.data.materials.new("UserMaterial")
    existing_collection = fake.data.collections.new("ReconstructedModel")
    fake.context.scene.collection.children.link(existing_collection)

    run_generated(PythonScriptGenerator().generate(_simple_scene()), fake)
    assert user_obj in fake.data.objects
    assert mesh in fake.data.meshes
    assert material in fake.data.materials
    assert user_obj in fake.context.scene.collection.objects
    assert list(existing_collection.objects) == []
    created = [item for item in fake.data.collections if item.get("fbx_to_blender_collection")]
    assert len(created) == 1
    assert created[0].name == "ReconstructedModel.001"
    assert [obj.name for obj in created[0].objects] == ["Quad"]


def test_custom_collection_name_is_escaped() -> None:
    source = PythonScriptGenerator(collection_name="My 'Model'\n").generate(_simple_scene())
    _, fake = run_generated(source)
    assert fake.data.collections[0].name == "My 'Model'\n"


def test_write_creates_utf8_file(tmp_path: Path) -> None:
    mesh = triangle_mesh(name="メッシュ")
    scene = SceneData(objects=[mesh_object(index=0, name="物体", mesh_id=mesh.mesh_id)], meshes=[mesh])
    output = tmp_path / "nested" / "model.py"
    written = PythonScriptGenerator().write(scene, output)
    assert written == output
    data = output.read_bytes()
    assert b"\r\n" not in data
    assert "メッシュ" in data.decode("utf-8")
    assert [item.name for item in output.parent.iterdir()] == ["model.py"]


def test_write_failure_keeps_existing_file(tmp_path: Path) -> None:
    output = tmp_path / "model.py"
    output.write_text("existing", encoding="utf-8")
    scene = _simple_scene()
    scene.meshes[0].edges = [(0, 50)]
    with pytest.raises(GenerationError):
        PythonScriptGenerator().write(scene, output)
    assert output.read_text(encoding="utf-8") == "existing"


def test_generate_from_json_file(tmp_path: Path) -> None:
    scene = full_scene()
    path = tmp_path / "scene.json"
    path.write_text(scene_to_json(scene), encoding="utf-8")
    generator = PythonScriptGenerator()
    assert generator.generate_from_json_file(path) == generator.generate(scene)


def test_invalid_json_is_rejected(tmp_path: Path) -> None:
    path = tmp_path / "broken.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(GenerationError):
        PythonScriptGenerator().generate_from_json_file(path)
    with pytest.raises(GenerationError) as info:
        PythonScriptGenerator().generate_from_json_file(tmp_path / "missing.json")
    assert info.value.code == "IR_NOT_READABLE"


def test_generation_without_bpy(tmp_path: Path) -> None:
    ir_path = tmp_path / "scene.json"
    ir_path.write_text(scene_to_json(full_scene()), encoding="utf-8")
    output = tmp_path / "model.py"
    program = (
        "import sys\n"
        "sys.modules['bpy'] = None\n"
        f"sys.path.insert(0, {str(ROOT / 'src')!r})\n"
        "from fbx_to_blender_python.generators import PythonScriptGenerator\n"
        "from fbx_to_blender_python.generators.script import load_scene_json_file\n"
        f"scene = load_scene_json_file({str(ir_path)!r})\n"
        f"PythonScriptGenerator().write(scene, {str(output)!r})\n"
        "print('bpy_loaded', sys.modules.get('bpy') is not None)\n"
    )
    completed = subprocess.run(
        [sys.executable, "-c", program],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    assert "bpy_loaded False" in completed.stdout
    compile(output.read_text(encoding="utf-8"), str(output), "exec")


def test_helper_literals() -> None:
    assert py_str("a'b") == '"a\'b"'
    assert py_float(1) == "1.0"
    assert py_index(7) == "7"
    with pytest.raises(GenerationError):
        py_float(float("inf"))
    with pytest.raises(GenerationError):
        py_index(True)
    with pytest.raises(GenerationError):
        py_str(3)


def test_legacy_function_api() -> None:
    assert generate_script(_simple_scene()) == PythonScriptGenerator().generate(_simple_scene())
