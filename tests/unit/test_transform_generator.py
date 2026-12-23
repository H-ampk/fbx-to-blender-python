import ast
import math

import pytest
from fake_bpy import FakeMatrix, run_generated
from ir_builders import mesh_object, triangle_mesh

from fbx_to_blender_python.generators import GenerationError, PythonScriptGenerator, TransformCodeGenerator
from fbx_to_blender_python.generators.script import collect_diagnostics
from fbx_to_blender_python.generators.transform import SUPPORTED_ROTATION_MODES, matrix_literal
from fbx_to_blender_python.schema import ObjectData, SceneData, TransformData

TOLERANCE = 1e-4
EULER_MODES = ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX")


def _scene(*transforms: TransformData) -> SceneData:
    mesh = triangle_mesh()
    objects = []
    for index, transform in enumerate(transforms):
        obj = mesh_object(index=index, name=f"Obj{index}", mesh_id=mesh.mesh_id)
        obj.transform = transform
        objects.append(obj)
    return SceneData(objects=objects, meshes=[mesh])


def _run(scene: SceneData):
    namespace, fake = run_generated(PythonScriptGenerator().generate(scene))
    objects = {obj["fbx_to_blender_object_id"]: obj for obj in fake.data.objects}
    return namespace, objects


def _diagnostics(namespace) -> list[dict]:
    # main() は診断をローカル変数に持つため、再実行して取得する。
    diagnostics: list[dict] = []
    objects = {}
    collection = namespace["create_collection"]()
    meshes = namespace["create_meshes"]()
    objects = namespace["create_objects"](meshes, collection, diagnostics)
    namespace["restore_hierarchy"](objects, diagnostics)
    namespace["restore_transforms"](objects, diagnostics)
    namespace["bpy"].context.view_layer.update()
    namespace["verify_transforms"](objects, diagnostics)
    return diagnostics


def _close(left, right, tolerance=TOLERANCE) -> bool:
    return all(abs(float(a) - float(b)) <= tolerance for a, b in zip(left, right))


def _matrix_close(actual, expected) -> bool:
    return all(_close(actual[row], expected[row]) for row in range(4))


def _snapshot_from_fake(scene: SceneData) -> None:
    """IR の行列スナップショットを、fake bpy で復元した結果と一致させる。"""
    _, objects = _run(scene)
    for obj in scene.objects:
        rebuilt = objects[obj.object_id]
        obj.transform.matrix_local = tuple(tuple(row) for row in rebuilt.matrix_local.to_list())
        obj.transform.matrix_world = tuple(tuple(row) for row in rebuilt.matrix_world.to_list())


def test_origin_object_is_restored() -> None:
    scene = _scene(TransformData())
    namespace, objects = _run(scene)
    rebuilt = objects["object-0000"]
    assert tuple(rebuilt.location) == (0.0, 0.0, 0.0)
    assert rebuilt.rotation_mode == "XYZ"
    assert tuple(rebuilt.scale) == (1.0, 1.0, 1.0)
    codes = [item["code"] for item in _diagnostics(namespace) if item["code"] != "OBJECT_RENAMED"]
    assert codes == []


def test_location_is_restored() -> None:
    scene = _scene(TransformData(location=(1.5, -2.25, 3.125)))
    _, objects = _run(scene)
    assert tuple(objects["object-0000"].location) == (1.5, -2.25, 3.125)


@pytest.mark.parametrize("mode", EULER_MODES)
def test_all_euler_orders_are_restored(mode: str) -> None:
    scene = _scene(TransformData(rotation_mode=mode, rotation_euler=(0.3, -0.7, 1.1)))
    _, objects = _run(scene)
    rebuilt = objects["object-0000"]
    assert rebuilt.rotation_mode == mode
    assert tuple(rebuilt.rotation_euler) == (0.3, -0.7, 1.1)


def test_euler_orders_produce_different_rotations() -> None:
    scene = _scene(
        TransformData(rotation_mode="XYZ", rotation_euler=(0.3, -0.7, 1.1)),
        TransformData(rotation_mode="ZYX", rotation_euler=(0.3, -0.7, 1.1)),
    )
    _, objects = _run(scene)
    assert not _matrix_close(objects["object-0000"].matrix_world, objects["object-0001"].matrix_world.to_list())


def test_quaternion_is_restored_after_mode() -> None:
    quaternion = (-0.5, 0.5, -0.5, 0.5)
    scene = _scene(TransformData(rotation_mode="QUATERNION", rotation_quaternion=quaternion))
    source = PythonScriptGenerator().generate(scene)
    runtime = source[source.index("def _restore_transform(") :]
    assert runtime.index("obj.rotation_mode = rotation_mode") < runtime.index(
        "obj.rotation_quaternion = rotation_quaternion"
    )
    _, objects = _run(scene)
    rebuilt = objects["object-0000"]
    assert rebuilt.rotation_mode == "QUATERNION"
    assert tuple(rebuilt.rotation_quaternion) == quaternion


def test_axis_angle_is_restored() -> None:
    axis_angle = (1.2, 0.0, 0.6, 0.8)
    scene = _scene(TransformData(rotation_mode="AXIS_ANGLE", rotation_axis_angle=axis_angle))
    _, objects = _run(scene)
    rebuilt = objects["object-0000"]
    assert rebuilt.rotation_mode == "AXIS_ANGLE"
    assert tuple(rebuilt.rotation_axis_angle) == axis_angle


@pytest.mark.parametrize(
    "scale",
    [(2.0, 2.0, 2.0), (2.0, 0.5, 1.25), (-1.0, 1.0, 1.0), (-2.0, -0.5, 3.0), (0.0, 1.0, 1.0)],
)
def test_scale_is_restored(scale) -> None:
    scene = _scene(TransformData(scale=scale))
    _, objects = _run(scene)
    rebuilt = objects["object-0000"]
    assert tuple(rebuilt.scale) == scale
    # 頂点座標へ Transform を焼き込まない。
    assert rebuilt.data.vertices == [tuple(vertex) for vertex in scene.meshes[0].vertices]


def test_matrix_parent_inverse_is_row_major() -> None:
    mpi = (
        (1.0, 0.1, 0.0, 4.0),
        (0.0, 1.0, 0.2, 5.0),
        (0.3, 0.0, 1.0, 6.0),
        (0.0, 0.0, 0.0, 1.0),
    )
    mesh = triangle_mesh()
    parent = mesh_object(index=0, name="Parent", mesh_id=mesh.mesh_id)
    child = mesh_object(index=1, name="Child", mesh_id=mesh.mesh_id, parent_id=parent.object_id)
    child.transform = TransformData(location=(1.0, 0.0, 0.0), matrix_parent_inverse=mpi)
    scene = SceneData(objects=[child, parent], meshes=[mesh])
    _, objects = _run(scene)
    rebuilt = objects[child.object_id]
    assert rebuilt.parent is objects[parent.object_id]
    assert _matrix_close(rebuilt.matrix_parent_inverse, mpi)
    # 平行移動成分は 4 列目にある。
    assert rebuilt.matrix_parent_inverse[0][3] == 4.0


def test_transform_is_applied_after_hierarchy() -> None:
    scene = _scene(TransformData())
    source = PythonScriptGenerator().generate(scene)
    main = source[source.index("def main():") :]
    order = [
        main.index("create_meshes()"),
        main.index("create_objects("),
        main.index("restore_hierarchy("),
        main.index("restore_transforms("),
        main.index("bpy.context.view_layer.update()"),
        main.index("verify_transforms("),
    ]
    assert order == sorted(order)


def test_matching_matrices_do_not_warn() -> None:
    scene = _scene(
        TransformData(location=(1.0, 2.0, 3.0), rotation_mode="YXZ", rotation_euler=(0.2, 0.4, -0.1)),
        TransformData(rotation_mode="QUATERNION", rotation_quaternion=(0.0, 0.0, 1.0, 0.0), scale=(-1.0, 2.0, 1.0)),
    )
    _snapshot_from_fake(scene)
    namespace, _ = _run(scene)
    codes = [item["code"] for item in _diagnostics(namespace)]
    assert "TRANSFORM_MATRIX_MISMATCH" not in codes
    assert "TRANSFORM_NOT_RESTORED" not in codes
    assert "PARTIAL_SCENE_RECONSTRUCTION" not in [item.code for item in collect_diagnostics(scene)]


def test_root_parent_inverse_mismatch_is_reported() -> None:
    # 親がないオブジェクトの matrix_parent_inverse は matrix_local / matrix_world に影響しない。
    scene = _scene(TransformData())
    _snapshot_from_fake(scene)
    namespace, objects = _run(scene)
    rebuilt = objects["object-0000"]
    changed = FakeMatrix()
    changed_rows = [list(row) for row in changed.to_list()]
    changed_rows[0][3] = 3.0
    rebuilt.matrix_parent_inverse = FakeMatrix(changed_rows)
    diagnostics: list[dict] = []
    namespace["verify_transforms"](objects, diagnostics)
    mismatch = [item for item in diagnostics if item["code"] == "TRANSFORM_MATRIX_MISMATCH"]
    assert len(mismatch) == 1
    assert mismatch[0]["context"]["matrix_parent_inverse_error"] == pytest.approx(3.0)
    assert mismatch[0]["context"]["matrix_world_error"] <= TOLERANCE
    assert rebuilt.matrix_parent_inverse[0][3] == 3.0


def test_matrix_mismatch_is_reported_without_overwriting() -> None:
    # 行列スナップショットが TRS と矛盾する IR。
    scene = _scene(TransformData(location=(5.0, 0.0, 0.0)))
    namespace, objects = _run(scene)
    diagnostics = _diagnostics(namespace)
    mismatch = [item for item in diagnostics if item["code"] == "TRANSFORM_MATRIX_MISMATCH"]
    assert len(mismatch) == 1
    assert mismatch[0]["target_id"] == "object-0000"
    assert mismatch[0]["context"]["matrix_world_error"] == pytest.approx(5.0)
    assert mismatch[0]["context"]["causes"]
    assert any(item["code"] == "PARTIAL_SCENE_RECONSTRUCTION" for item in diagnostics)
    # TRS を基準に復元し、行列で上書きしない。
    assert tuple(objects["object-0000"].location) == (5.0, 0.0, 0.0)
    source = PythonScriptGenerator().generate(scene)
    assert ".matrix_world =" not in source
    assert ".matrix_local =" not in source
    assert ".matrix_basis =" not in source


def test_mismatch_causes_are_recorded() -> None:
    scene = _scene(TransformData(location=(5.0, 0.0, 0.0)))
    scene.objects[0].unsupported = {
        "delta_transform": {"status": "NOT_EXTRACTED", "present": True},
        "constraints": {"status": "NOT_EXTRACTED", "present": True, "count": 1},
    }
    namespace, _ = _run(scene)
    mismatch = [item for item in _diagnostics(namespace) if item["code"] == "TRANSFORM_MATRIX_MISMATCH"]
    causes = " ".join(mismatch[0]["context"]["causes"])
    assert "delta_location" in causes
    assert "コンストレイント" in causes
    static = [item.code for item in collect_diagnostics(scene)]
    assert "TRANSFORM_NOT_RESTORED" in static
    assert "OBJECT_DATA_NOT_RESTORED" in static


def test_unsupported_rotation_mode_is_reported(capsys) -> None:
    scene = _scene(TransformData(rotation_mode="UNKNOWN"))
    codes = [item.code for item in collect_diagnostics(scene)]
    assert "PARTIAL_SCENE_RECONSTRUCTION" in codes
    run_generated(PythonScriptGenerator().generate(scene))
    assert "TRANSFORM_NOT_RESTORED" in capsys.readouterr().out


def test_supported_modes_cover_blender_modes() -> None:
    assert set(SUPPORTED_ROTATION_MODES) == set(EULER_MODES) | {"QUATERNION", "AXIS_ANGLE"}


def test_transform_generator_output_is_standalone_function() -> None:
    scene = _scene(TransformData(location=(1.0, 2.0, 3.0)))
    fragment = TransformCodeGenerator().generate(scene)
    tree = ast.parse(fragment)
    assert [node.name for node in tree.body if isinstance(node, ast.FunctionDef)] == ["restore_transforms"]
    verification = TransformCodeGenerator().generate_verification(scene)
    compile(verification, "<verify>", "exec")


@pytest.mark.parametrize("value", [float("nan"), float("inf")])
def test_non_finite_matrix_is_rejected(value: float) -> None:
    matrix = ((1.0, 0.0, 0.0, value), (0.0, 1.0, 0.0, 0.0), (0.0, 0.0, 1.0, 0.0), (0.0, 0.0, 0.0, 1.0))
    with pytest.raises(GenerationError) as info:
        matrix_literal(matrix, label="m", level=0)
    assert info.value.code == "NON_FINITE_NUMBER"
    scene = _scene(TransformData(matrix_parent_inverse=matrix))
    with pytest.raises(GenerationError):
        PythonScriptGenerator().generate(scene)


def test_invalid_matrix_shape_is_rejected() -> None:
    with pytest.raises(GenerationError) as info:
        matrix_literal(((1.0, 0.0), (0.0, 1.0)), label="m", level=0)
    assert info.value.code == "INVALID_TRANSFORM"


def test_empty_object_transform_is_restored() -> None:
    empty = ObjectData(
        object_id="object-0000",
        name="Empty",
        object_type="EMPTY",
        original_type="EMPTY",
        transform=TransformData(location=(0.0, 1.0, 0.0), scale=(1.0, 3.0, 1.0)),
    )
    _, objects = _run(SceneData(objects=[empty]))
    rebuilt = objects["object-0000"]
    assert rebuilt.type == "EMPTY"
    assert tuple(rebuilt.location) == (0.0, 1.0, 0.0)
    assert tuple(rebuilt.scale) == (1.0, 3.0, 1.0)


def test_fake_matrix_identity() -> None:
    assert FakeMatrix().to_list()[3] == [0.0, 0.0, 0.0, 1.0]
    assert math.isclose(FakeMatrix()[0][0], 1.0)


def test_extractor_records_parent_type_and_delta() -> None:
    from extraction_fakes import FakeObject
    from fbx_to_blender_python.extractors.scene import SceneExtractor

    parent = FakeObject("Parent", "EMPTY", pointer=1)
    parent.empty_display_type = "CUBE"
    parent.empty_display_size = 2.5
    child = FakeObject("Child", "EMPTY", parent=parent, pointer=2)
    child.parent_type = "BONE"
    child.parent_bone = "Root"
    child.delta_location = (0.0, 0.0, 1.0)
    scene = SceneExtractor().extract_objects([parent, child])
    by_name = {obj.name: obj for obj in scene.objects}
    assert by_name["Child"].unsupported["parent_type"]["present"] is True
    assert by_name["Child"].unsupported["parent_type"]["parent_type"] == "BONE"
    assert by_name["Child"].unsupported["parent_type"]["parent_bone"] == "Root"
    assert by_name["Child"].unsupported["delta_transform"]["present"] is True
    assert by_name["Parent"].unsupported["parent_type"]["present"] is False
    assert by_name["Parent"].unsupported["empty_display"]["display_type"] == "CUBE"
    assert by_name["Parent"].unsupported["empty_display"]["display_size"] == 2.5
