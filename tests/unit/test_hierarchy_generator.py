import ast

import pytest
from fake_bpy import run_generated
from ir_builders import armature_hierarchy, mesh_object, triangle_mesh

from fbx_to_blender_python.generators import GenerationError, HierarchyCodeGenerator, PythonScriptGenerator
from fbx_to_blender_python.generators.hierarchy import EMPTY, MESH, SKIPPED, SUBSTITUTE, plan_objects
from fbx_to_blender_python.generators.script import collect_diagnostics
from fbx_to_blender_python.schema import ObjectData, SceneData, TransformData


def _obj(index: int, name: str, kind: str, parent: int | None = None, **kwargs) -> ObjectData:
    return ObjectData(
        object_id=f"object-{index:04d}",
        name=name,
        object_type=kind,
        original_type=kwargs.pop("original_type", kind),
        parent_id=None if parent is None else f"object-{parent:04d}",
        **kwargs,
    )


def _mesh(index: int, name: str, parent: int | None = None, **kwargs) -> ObjectData:
    return _obj(index, name, "MESH", parent, data_id="mesh-0000", **kwargs)


def _scene(objects: list[ObjectData], **kwargs) -> SceneData:
    return SceneData(objects=objects, meshes=[triangle_mesh()], **kwargs)


def _run(scene: SceneData):
    namespace, fake = run_generated(PythonScriptGenerator().generate(scene))
    objects = {
        obj["fbx_to_blender_object_id"]: obj
        for obj in fake.data.objects
        if obj.get("fbx_to_blender_object_id") is not None
    }
    return namespace, objects


def _parent_ids(objects: dict) -> dict[str, str | None]:
    return {
        object_id: (obj.parent["fbx_to_blender_object_id"] if obj.parent is not None else None)
        for object_id, obj in objects.items()
    }


def test_two_level_hierarchy() -> None:
    scene = _scene([_mesh(0, "Parent"), _mesh(1, "Child", 0)])
    _, objects = _run(scene)
    assert _parent_ids(objects) == {"object-0000": None, "object-0001": "object-0000"}


def test_deep_hierarchy_with_children_listed_first() -> None:
    scene = _scene(
        [
            _mesh(3, "Leaf", 2),
            _obj(2, "Mid", "EMPTY", 1),
            _mesh(1, "Branch", 0),
            _obj(0, "Root", "EMPTY"),
        ]
    )
    _, objects = _run(scene)
    assert _parent_ids(objects) == {
        "object-0000": None,
        "object-0001": "object-0000",
        "object-0002": "object-0001",
        "object-0003": "object-0002",
    }


def test_multiple_children_and_multiple_roots() -> None:
    scene = _scene(
        [
            _obj(0, "RootA", "EMPTY"),
            _mesh(1, "A1", 0),
            _mesh(2, "A2", 0),
            _mesh(3, "A3", 0),
            _mesh(4, "RootB"),
            _mesh(5, "B1", 4),
        ]
    )
    _, objects = _run(scene)
    parents = _parent_ids(objects)
    assert [parents[f"object-000{i}"] for i in (1, 2, 3)] == ["object-0000"] * 3
    assert parents["object-0004"] is None
    assert parents["object-0005"] == "object-0004"
    assert objects["object-0000"].type == "EMPTY"
    assert objects["object-0004"].type == "MESH"


def test_duplicate_names_are_linked_by_id() -> None:
    scene = _scene([_mesh(0, "Same"), _mesh(1, "Same"), _mesh(2, "Same", 1)])
    _, objects = _run(scene)
    assert objects["object-0002"].parent is objects["object-0001"]
    source = HierarchyCodeGenerator().generate(scene)
    assert "Same" not in source


def test_hierarchy_uses_object_ids() -> None:
    scene = _scene([_mesh(0, "Parent"), _mesh(1, "Child", 0)])
    fragment = HierarchyCodeGenerator().generate(scene)
    tree = ast.parse(fragment)
    assert [node.name for node in tree.body if isinstance(node, ast.FunctionDef)] == ["restore_hierarchy"]
    assert "child_id='object-0001'" in fragment
    assert "parent_id='object-0000'" in fragment


def test_missing_parent_is_rejected_before_generation() -> None:
    scene = _scene([_mesh(0, "Orphan", 9)])
    with pytest.raises(GenerationError) as info:
        HierarchyCodeGenerator().generate(scene)
    assert info.value.code == "MISSING_PARENT_OBJECT"
    with pytest.raises(GenerationError) as info:
        PythonScriptGenerator().generate(scene)
    assert info.value.code == "VALIDATION_FAILED"
    assert any("MISSING_PARENT_OBJECT" in detail for detail in info.value.details)


@pytest.mark.parametrize(
    "objects",
    [
        [_mesh(0, "Self", 0)],
        [_mesh(0, "A", 1), _mesh(1, "B", 0)],
        [_mesh(0, "A", 2), _mesh(1, "B", 0), _mesh(2, "C", 1)],
    ],
)
def test_cycle_is_rejected_before_generation(objects) -> None:
    scene = _scene(objects)
    with pytest.raises(GenerationError) as info:
        HierarchyCodeGenerator().generate(scene)
    assert info.value.code == "OBJECT_HIERARCHY_CYCLE"
    with pytest.raises(GenerationError) as info:
        PythonScriptGenerator().generate(scene)
    assert info.value.code == "VALIDATION_FAILED"
    assert any("OBJECT_HIERARCHY_CYCLE" in detail for detail in info.value.details)


def test_empty_object_keeps_name_and_id() -> None:
    empty = _obj(
        0,
        "Anchor",
        "EMPTY",
        unsupported={"empty_display": {"status": "EXTRACTED", "present": True, "display_type": "CUBE", "display_size": 2.0}},
    )
    _, objects = _run(SceneData(objects=[empty]))
    rebuilt = objects["object-0000"]
    assert rebuilt.name == "Anchor"
    assert rebuilt.type == "EMPTY"
    assert rebuilt.data is None
    assert rebuilt.empty_display_type == "CUBE"
    assert rebuilt.empty_display_size == 2.0


def test_empty_without_display_info_keeps_defaults() -> None:
    source = PythonScriptGenerator().generate(SceneData(objects=[_obj(0, "Anchor", "EMPTY")]))
    assert "display_type=" not in source.split("def create_objects(")[1]


def test_unsupported_parent_is_substituted(capsys) -> None:
    armature, armature_obj = armature_hierarchy()
    # 旧 IR の未抽出アーマチュアは従来どおり EMPTY で代替する。
    armature.extracted = False
    armature_obj.transform = TransformData(location=(0.0, 0.0, 2.0))
    body = mesh_object(index=1, name="Body", mesh_id="mesh-0000", parent_id=armature_obj.object_id)
    body.transform = TransformData(location=(1.0, 0.0, 0.0))
    scene = SceneData(objects=[armature_obj, body], meshes=[triangle_mesh()], armatures=[armature])

    plans = plan_objects(scene)
    assert plans[armature_obj.object_id].action == SUBSTITUTE
    assert plans[armature_obj.object_id].original_type == "ARMATURE"
    codes = [item.code for item in collect_diagnostics(scene)]
    assert "PARENT_SUBSTITUTED" in codes
    assert "PARTIAL_SCENE_RECONSTRUCTION" in codes
    assert "ARMATURES_NOT_RESTORED" in codes

    _, objects = _run(scene)
    substitute = objects[armature_obj.object_id]
    assert substitute.type == "EMPTY"
    assert substitute["fbx_to_blender_substituted_from"] == "ARMATURE"
    assert tuple(substitute.location) == (0.0, 0.0, 2.0)
    assert objects[body.object_id].parent is substitute
    output = capsys.readouterr().out
    assert "OBJECT_SUBSTITUTED" in output
    assert "ARMATURE" in output


def test_object_plan() -> None:
    camera = _obj(2, "Cam", "CAMERA", 0)
    light = _obj(3, "Lamp", "LIGHT")
    curve = _obj(4, "Curve", "OTHER", original_type="CURVE")
    curve_child = _obj(5, "CurveChild", "OTHER", 4, original_type="CURVE")
    scene = _scene([_obj(0, "Root", "EMPTY"), _mesh(1, "Body", 0), camera, light, curve, curve_child])
    plans = plan_objects(scene)
    assert plans["object-0000"].action == EMPTY
    assert plans["object-0001"].action == MESH
    assert plans["object-0002"].action == SUBSTITUTE
    assert plans["object-0003"].action == SKIPPED
    assert plans["object-0004"].action == SKIPPED
    assert plans["object-0005"].action == SKIPPED
    assert plans["object-0004"].original_type == "CURVE"


def test_unsupported_parent_type_is_reported() -> None:
    child = _mesh(
        1,
        "Child",
        0,
        unsupported={"parent_type": {"status": "NOT_EXTRACTED", "present": True, "parent_type": "VERTEX", "parent_bone": ""}},
    )
    armature, armature_obj = armature_hierarchy()
    scene = _scene([armature_obj, child], armatures=[armature])
    diagnostics = collect_diagnostics(scene)
    unsupported = [item for item in diagnostics if item.code == "UNSUPPORTED_PARENT_TYPE"]
    assert len(unsupported) == 1
    assert unsupported[0].target_id == "object-0001"
    assert "VERTEX" in unsupported[0].message
    assert diagnostics[0].code == "PARTIAL_SCENE_RECONSTRUCTION"
    _, objects = _run(scene)
    assert objects["object-0001"].parent_type == "OBJECT"


def test_restored_hierarchy_has_no_unrestored_warning() -> None:
    scene = _scene([_obj(0, "Root", "EMPTY"), _mesh(1, "Body", 0)])
    codes = [item.code for item in collect_diagnostics(scene)]
    for code in ("PARTIAL_SCENE_RECONSTRUCTION", "PARENT_NOT_RESTORED", "TRANSFORM_NOT_RESTORED"):
        assert code not in codes


def test_runtime_missing_parent_is_reported() -> None:
    scene = _scene([_obj(0, "Root", "EMPTY"), _mesh(1, "Body", 0)])
    namespace, objects = _run(scene)
    diagnostics: list[dict] = []
    partial = {"object-0001": objects["object-0001"]}
    namespace["restore_hierarchy"](partial, diagnostics)
    assert [item["code"] for item in diagnostics] == ["PARENT_NOT_RESTORED"]
    assert diagnostics[0]["context"]["parent_id"] == "object-0000"


def test_unrecorded_parent_type_is_disclosed() -> None:
    scene = _scene([_obj(0, "Root", "EMPTY"), _mesh(1, "Body", 0)])
    unknown = [item for item in collect_diagnostics(scene) if item.code == "PARENT_TYPE_UNKNOWN"]
    assert len(unknown) == 1
    assert unknown[0].severity == "INFO"
    assert unknown[0].target_id == "object-0001"
    assert "OBJECT" in unknown[0].message


def test_recorded_object_parent_type_is_not_disclosed() -> None:
    child = _mesh(1, "Body", 0, unsupported={"parent_type": {"present": False, "parent_type": "OBJECT"}})
    scene = _scene([_obj(0, "Root", "EMPTY"), child])
    codes = [item.code for item in collect_diagnostics(scene)]
    assert "PARENT_TYPE_UNKNOWN" not in codes
    assert "UNSUPPORTED_PARENT_TYPE" not in codes
