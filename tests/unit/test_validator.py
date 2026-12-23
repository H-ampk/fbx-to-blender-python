from fbx_to_blender_python.schema import (
    ObjectData,
    SceneData,
    UVLayerData,
    make_id,
)
from fbx_to_blender_python.validator import compare_scenes, validate_scene
from ir_builders import (
    armature_hierarchy,
    mesh_object,
    shapekey_mesh,
    triangle_mesh,
    uv_seam_mesh,
    weighted_mesh_scene,
)
import pytest


def _codes(result, severity: str | None = None) -> set[str]:
    issues = result.issues if severity is None else [item for item in result.issues if item.severity == severity]
    return {item.code for item in issues}


def test_valid_empty_and_weighted_scenes() -> None:
    empty = validate_scene(SceneData())
    assert empty.ok
    weighted = validate_scene(weighted_mesh_scene())
    assert weighted.ok, weighted.errors


def test_duplicate_object_ids() -> None:
    mesh = triangle_mesh()
    scene = SceneData(
        objects=[
            mesh_object(index=0, name="A", mesh_id=mesh.mesh_id),
            mesh_object(index=0, name="B", mesh_id=mesh.mesh_id),
        ],
        meshes=[mesh],
    )
    result = validate_scene(scene)
    assert "DUPLICATE_ID" in _codes(result, "ERROR")


def test_missing_parent_object() -> None:
    mesh = triangle_mesh()
    child = mesh_object(index=0, name="Child", mesh_id=mesh.mesh_id, parent_id="object-9999")
    result = validate_scene(SceneData(objects=[child], meshes=[mesh]))
    assert "MISSING_PARENT_OBJECT" in _codes(result, "ERROR")


def test_object_parent_cycle() -> None:
    first = ObjectData(object_id=make_id("object", 0), name="A", object_type="EMPTY", original_type="EMPTY")
    second = ObjectData(
        object_id=make_id("object", 1),
        name="B",
        object_type="EMPTY",
        original_type="EMPTY",
        parent_id=first.object_id,
    )
    first.parent_id = second.object_id
    result = validate_scene(SceneData(objects=[first, second]))
    assert "OBJECT_HIERARCHY_CYCLE" in _codes(result, "ERROR")


def test_missing_mesh_reference() -> None:
    obj = mesh_object(index=0, name="Missing", mesh_id="mesh-9999")
    result = validate_scene(SceneData(objects=[obj], meshes=[]))
    assert "MISSING_MESH_REFERENCE" in _codes(result, "ERROR")


def test_invalid_vertex_index() -> None:
    mesh = triangle_mesh()
    mesh.faces = [[0, 1, 9]]
    obj = mesh_object(index=0, name="Broken", mesh_id=mesh.mesh_id)
    result = validate_scene(SceneData(objects=[obj], meshes=[mesh]))
    assert "INVALID_VERTEX_INDEX" in _codes(result, "ERROR")


def test_invalid_material_index() -> None:
    mesh = triangle_mesh()
    mesh.material_indices = [3]
    obj = mesh_object(index=0, name="Broken", mesh_id=mesh.mesh_id)
    result = validate_scene(SceneData(objects=[obj], meshes=[mesh]))
    assert "INVALID_MATERIAL_INDEX" in _codes(result, "ERROR")


def test_uv_loop_count_mismatch() -> None:
    mesh = uv_seam_mesh()
    mesh.uv_layers = [UVLayerData(name="UVMap", coordinates=[(0.0, 0.0)])]
    obj = mesh_object(index=0, name="Seam", mesh_id=mesh.mesh_id)
    result = validate_scene(SceneData(objects=[obj], meshes=[mesh]))
    assert "UV_LOOP_COUNT_MISMATCH" in _codes(result, "ERROR")


def test_missing_parent_bone() -> None:
    armature, obj = armature_hierarchy()
    armature.bones[1].parent_id = "bone-9999"
    result = validate_scene(SceneData(objects=[obj], armatures=[armature]))
    assert "MISSING_PARENT_BONE" in _codes(result, "ERROR")


def test_invalid_weight_value() -> None:
    scene = weighted_mesh_scene()
    scene.objects[1].vertex_groups[0].weights[0].weight = -0.1
    result = validate_scene(scene)
    assert "INVALID_WEIGHT" in _codes(result, "ERROR")


def test_weight_above_one_is_warning_and_not_normalized() -> None:
    scene = weighted_mesh_scene()
    scene.objects[1].vertex_groups[0].weights[0].weight = 1.5
    result = validate_scene(scene)
    assert result.ok
    assert "WEIGHT_OUT_OF_UNIT_RANGE" in _codes(result, "WARNING")
    assert scene.objects[1].vertex_groups[0].weights[0].weight == 1.5


def test_shape_key_vertex_count_mismatch() -> None:
    mesh = shapekey_mesh()
    mesh.shape_keys[1].coordinates = [(0.0, 0.0, 0.0)]
    obj = mesh_object(index=0, name="Keys", mesh_id=mesh.mesh_id)
    result = validate_scene(SceneData(objects=[obj], meshes=[mesh]))
    assert "SHAPE_KEY_VERTEX_COUNT_MISMATCH" in _codes(result, "ERROR")


def test_unsupported_schema_version() -> None:
    scene = SceneData()
    scene.metadata.schema_version = "0.0.1"
    result = validate_scene(scene)
    assert "UNSUPPORTED_SCHEMA_VERSION" in _codes(result, "ERROR")


def test_unsupported_object_type_is_warning() -> None:
    obj = ObjectData(
        object_id=make_id("object", 0),
        name="Curve",
        object_type="OTHER",
        original_type="CURVE",
    )
    result = validate_scene(SceneData(objects=[obj]))
    assert result.ok
    assert "UNSUPPORTED_OBJECT_TYPE" in _codes(result, "WARNING")


def test_shared_mesh_is_valid() -> None:
    mesh = triangle_mesh()
    scene = SceneData(
        objects=[
            mesh_object(index=0, name="A", mesh_id=mesh.mesh_id),
            mesh_object(index=1, name="B", mesh_id=mesh.mesh_id),
        ],
        meshes=[mesh],
    )
    result = validate_scene(scene)
    assert result.ok, result.errors


def test_validation_does_not_mutate_source() -> None:
    mesh = triangle_mesh()
    mesh.faces = [[0, 1, 99]]
    original_faces = [list(face) for face in mesh.faces]
    obj = mesh_object(index=0, name="Broken", mesh_id=mesh.mesh_id)
    validate_scene(SceneData(objects=[obj], meshes=[mesh]))
    assert mesh.faces == original_faces


def test_compare_scenes_remains_unimplemented() -> None:
    with pytest.raises(NotImplementedError, match="Issue M"):
        compare_scenes()
