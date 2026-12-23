import ast

import pytest
from fake_bpy import make_fake_bpy, run_generated
from ir_builders import armature_hierarchy, mesh_object, quad_mesh, triangle_mesh

from fbx_to_blender_python.generators import GenerationError, ObjectCodeGenerator, PythonScriptGenerator
from fbx_to_blender_python.schema import ObjectData, SceneData, make_id


def _rebuild(scene: SceneData, bpy=None):
    namespace, fake = run_generated(PythonScriptGenerator().generate(scene), bpy)
    return namespace, fake


def _objects_by_id(fake) -> dict:
    return {
        obj["fbx_to_blender_object_id"]: obj
        for obj in fake.data.objects
        if obj.get("fbx_to_blender_object_id") is not None
    }


def test_mesh_object_generation() -> None:
    mesh = quad_mesh()
    obj = mesh_object(index=0, name="Body", mesh_id=mesh.mesh_id)
    fragment = ObjectCodeGenerator().generate(obj)
    assert "object_id='object-0000'" in fragment
    assert "name='Body'" in fragment
    assert "mesh_id='mesh-0000'" in fragment

    _, fake = _rebuild(SceneData(objects=[obj], meshes=[mesh]))
    rebuilt = _objects_by_id(fake)["object-0000"]
    assert rebuilt.name == "Body"
    assert rebuilt.data["fbx_to_blender_mesh_id"] == "mesh-0000"


def test_shared_mesh_is_not_duplicated() -> None:
    mesh = quad_mesh(name="Shared")
    objects = [
        mesh_object(index=0, name="ObjectA", mesh_id=mesh.mesh_id),
        mesh_object(index=1, name="ObjectB", mesh_id=mesh.mesh_id),
    ]
    source = PythonScriptGenerator().generate(SceneData(objects=objects, meshes=[mesh]))
    assert source.count("bpy.data.meshes.new(") == 1
    _, fake = run_generated(source)
    rebuilt = _objects_by_id(fake)
    assert len(fake.data.meshes) == 1
    assert rebuilt["object-0000"].data is rebuilt["object-0001"].data


def test_same_shape_with_different_ids_stays_separate() -> None:
    first = quad_mesh(mesh_id=make_id("mesh", 0), name="Same")
    second = quad_mesh(mesh_id=make_id("mesh", 1), name="Same")
    objects = [
        mesh_object(index=0, name="A", mesh_id=first.mesh_id),
        mesh_object(index=1, name="B", mesh_id=second.mesh_id),
    ]
    _, fake = _rebuild(SceneData(objects=objects, meshes=[first, second]))
    rebuilt = _objects_by_id(fake)
    assert len(fake.data.meshes) == 2
    assert rebuilt["object-0000"].data is not rebuilt["object-0001"].data


def test_japanese_names() -> None:
    mesh = triangle_mesh(name="立方体メッシュ")
    obj = mesh_object(index=0, name="立方体 オブジェクト", mesh_id=mesh.mesh_id)
    source = PythonScriptGenerator().generate(SceneData(objects=[obj], meshes=[mesh]))
    assert "'立方体メッシュ'" in source
    _, fake = run_generated(source)
    assert _objects_by_id(fake)["object-0000"].name == "立方体 オブジェクト"
    assert fake.data.meshes[0].name == "立方体メッシュ"


@pytest.mark.parametrize(
    "name",
    [
        "it's",
        'say "hi"',
        "line\nbreak",
        "back\\slash",
        "tab\there",
        "nul\x00char",
        "'''",
        '"""',
        "x'); import os; os.system('echo pwned",
        "emoji 😀",
        "\u2028separator",
        "lone \ud800 surrogate",
        "  spaced  ",
        "",
    ],
)
def test_special_character_names_are_escaped(name: str) -> None:
    mesh = triangle_mesh(name=name)
    obj = mesh_object(index=0, name=name, mesh_id=mesh.mesh_id)
    source = PythonScriptGenerator().generate(SceneData(objects=[obj], meshes=[mesh]))
    tree = ast.parse(source)
    imports = [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    ]
    assert imports == ["bpy", "Matrix"]
    source.encode("utf-8")
    _, fake = run_generated(source)
    assert _objects_by_id(fake)["object-0000"].name == name
    assert fake.data.meshes[0].name == name


def test_special_identifiers_are_escaped() -> None:
    mesh = triangle_mesh(mesh_id="mesh'\n#")
    obj = mesh_object(index=0, name="Body", mesh_id=mesh.mesh_id)
    obj.object_id = 'obj"\\'
    source = PythonScriptGenerator().generate(SceneData(objects=[obj], meshes=[mesh]))
    compile(source, "<generated>", "exec")
    _, fake = run_generated(source)
    assert _objects_by_id(fake)['obj"\\'].data["fbx_to_blender_mesh_id"] == "mesh'\n#"


def test_suffix_names_are_kept() -> None:
    mesh = triangle_mesh(name="CubeMesh.001")
    obj = mesh_object(index=0, name="Cube.001", mesh_id=mesh.mesh_id)
    _, fake = _rebuild(SceneData(objects=[obj], meshes=[mesh]))
    assert _objects_by_id(fake)["object-0000"].name == "Cube.001"
    assert fake.data.meshes[0].name == "CubeMesh.001"


def test_existing_object_is_not_overwritten(capsys) -> None:
    fake = make_fake_bpy()
    existing_mesh = fake.data.meshes.new("Existing")
    existing = fake.data.objects.new("Cube", existing_mesh)
    fake.context.scene.collection.objects.link(existing)

    mesh = triangle_mesh()
    obj = mesh_object(index=0, name="Cube", mesh_id=mesh.mesh_id)
    _rebuild(SceneData(objects=[obj], meshes=[mesh]), fake)
    captured = capsys.readouterr()
    assert existing.name == "Cube"
    assert existing.data is existing_mesh
    rebuilt = _objects_by_id(fake)["object-0000"]
    assert rebuilt is not existing
    assert rebuilt.name == "Cube.001"
    assert "OBJECT_RENAMED" in captured.out


def test_non_mesh_objects_are_reported(capsys) -> None:
    armature, armature_obj = armature_hierarchy()
    armature.extracted = False
    camera = ObjectData(object_id="object-0001", name="Cam", object_type="CAMERA", original_type="CAMERA")
    light = ObjectData(object_id="object-0002", name="Lamp", object_type="LIGHT", original_type="LIGHT")
    empty = ObjectData(object_id="object-0003", name="Empty", object_type="EMPTY", original_type="EMPTY")
    mesh = triangle_mesh()
    body = mesh_object(index=4, name="Body", mesh_id=mesh.mesh_id)
    scene = SceneData(
        objects=[armature_obj, camera, light, empty, body],
        meshes=[mesh],
        armatures=[armature],
    )
    _, fake = _rebuild(scene)
    captured = capsys.readouterr()
    # EMPTY は生成する。階層に関係しない未対応オブジェクトは生成しない。
    assert [obj.name for obj in fake.data.objects] == ["Empty", "Body"]
    assert captured.out.count("OBJECT_NOT_RESTORED") == 3


def test_mesh_object_without_reference_is_rejected() -> None:
    obj = ObjectData(object_id="object-0000", name="Body", object_type="MESH", data_id=None)
    with pytest.raises(GenerationError) as info:
        ObjectCodeGenerator().generate(obj)
    assert info.value.code == "MISSING_MESH_REFERENCE"
    with pytest.raises(GenerationError) as info:
        PythonScriptGenerator().generate(SceneData(objects=[obj]))
    assert info.value.code == "VALIDATION_FAILED"


def test_objects_restore_transform_without_baking_vertices() -> None:
    mesh = triangle_mesh()
    obj = mesh_object(index=3, name="Body", mesh_id=mesh.mesh_id)
    _, fake = _rebuild(SceneData(objects=[obj], meshes=[mesh]))
    rebuilt = _objects_by_id(fake)["object-0003"]
    assert tuple(rebuilt.location) == (3.0, 0.0, 0.0)
    assert rebuilt.parent is None
    assert rebuilt.data.vertices == [tuple(vertex) for vertex in mesh.vertices]
