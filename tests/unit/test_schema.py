import sys

from fbx_to_blender_python.schema import (
    SCHEMA_VERSION,
    MeshData,
    ObjectData,
    SceneData,
    TransformData,
    empty_scene,
    make_id,
)
from ir_builders import (
    armature_hierarchy,
    mesh_object,
    ngon_mesh,
    quad_mesh,
    shapekey_mesh,
    triangle_mesh,
    uv_seam_mesh,
    weighted_mesh_scene,
)


def test_empty_scene_representation() -> None:
    scene = empty_scene(generator_version="0.0.1")
    assert scene.metadata.schema_version == SCHEMA_VERSION
    assert scene.objects == []
    assert scene.meshes == []
    assert SceneData().objects == []


def test_single_mesh_representation() -> None:
    mesh = triangle_mesh()
    obj = mesh_object(index=0, name="Triangle", mesh_id=mesh.mesh_id)
    scene = SceneData(objects=[obj], meshes=[mesh])
    assert scene.objects[0].data_id == scene.meshes[0].mesh_id
    assert scene.meshes[0].faces == [[0, 1, 2]]
    assert scene.meshes[0].vertices[1] == (1.0, 0.0, 0.0)


def test_multiple_objects() -> None:
    mesh_a = triangle_mesh(mesh_id=make_id("mesh", 0), name="A")
    mesh_b = quad_mesh(mesh_id=make_id("mesh", 1), name="B")
    scene = SceneData(
        objects=[
            mesh_object(index=0, name="ObjA", mesh_id=mesh_a.mesh_id),
            mesh_object(index=1, name="ObjB", mesh_id=mesh_b.mesh_id),
        ],
        meshes=[mesh_a, mesh_b],
    )
    assert [obj.name for obj in scene.objects] == ["ObjA", "ObjB"]
    assert {obj.data_id for obj in scene.objects} == {mesh_a.mesh_id, mesh_b.mesh_id}


def test_parent_child_relationship() -> None:
    parent = ObjectData(
        object_id=make_id("object", 0),
        name="Parent",
        object_type="EMPTY",
        original_type="EMPTY",
    )
    mesh = triangle_mesh()
    child = mesh_object(index=1, name="Child", mesh_id=mesh.mesh_id, parent_id=parent.object_id)
    scene = SceneData(objects=[parent, child], meshes=[mesh])
    assert scene.objects[1].parent_id == scene.objects[0].object_id


def test_duplicate_object_names_are_distinguished_by_id() -> None:
    mesh = triangle_mesh()
    first = mesh_object(index=0, name="Cube", mesh_id=mesh.mesh_id)
    second = mesh_object(index=1, name="Cube.001", mesh_id=mesh.mesh_id)
    third = mesh_object(index=2, name="Cube", mesh_id=mesh.mesh_id)
    assert first.object_id != second.object_id != third.object_id
    assert second.name == "Cube.001"
    assert first.name == third.name == "Cube"


def test_shared_mesh_data() -> None:
    mesh = triangle_mesh()
    scene = SceneData(
        objects=[
            mesh_object(index=0, name="Left", mesh_id=mesh.mesh_id),
            mesh_object(index=1, name="Right", mesh_id=mesh.mesh_id),
        ],
        meshes=[mesh],
    )
    assert scene.objects[0].data_id == scene.objects[1].data_id
    assert len(scene.meshes) == 1


def test_triangle_quad_and_ngon_faces() -> None:
    assert triangle_mesh().faces[0] == [0, 1, 2]
    assert quad_mesh().faces[0] == [0, 1, 2, 3]
    assert ngon_mesh().faces[0] == [0, 1, 2, 3, 4]
    mixed = MeshData(
        mesh_id=make_id("mesh", 0),
        name="Mixed",
        vertices=ngon_mesh().vertices + [(2.0, 0.0, 0.0)],
        faces=[[0, 1, 2], [0, 1, 5, 4], [0, 1, 2, 3, 4]],
    )
    assert [len(face) for face in mixed.faces] == [3, 4, 5]


def test_uv_seam_keeps_loop_coordinates() -> None:
    mesh = uv_seam_mesh()
    layer = mesh.uv_layers[0]
    loop_count = sum(len(face) for face in mesh.faces)
    assert len(layer.coordinates) == loop_count
    # 共有コーナーでも UV が一致しない。
    assert layer.coordinates[0] != layer.coordinates[3]
    assert layer.coordinates[2] != layer.coordinates[4]


def test_armature_hierarchy() -> None:
    armature, obj = armature_hierarchy()
    assert obj.data_id == armature.armature_id
    assert armature.bones[1].parent_id == armature.bones[0].bone_id
    assert armature.bones[1].use_connect is True


def test_sparse_weights_are_not_normalized() -> None:
    scene = weighted_mesh_scene()
    weights = scene.objects[1].vertex_groups[0].weights
    assert [(item.vertex_index, item.weight) for item in weights] == [(0, 0.25), (2, 0.75)]
    assert scene.objects[1].vertex_groups[0].bone_name == "Root"


def test_shape_keys_include_basis_and_relative() -> None:
    mesh = shapekey_mesh()
    assert mesh.shape_keys[0].name == "Basis"
    assert mesh.shape_keys[1].relative_key_id == mesh.shape_keys[0].shape_key_id
    assert len(mesh.shape_keys[1].coordinates) == len(mesh.vertices)


def test_transform_defaults() -> None:
    transform = TransformData()
    assert transform.rotation_mode == "XYZ"
    assert transform.rotation_quaternion == (1.0, 0.0, 0.0, 0.0)
    assert transform.scale == (1.0, 1.0, 1.0)


def test_make_id_is_deterministic_and_name_independent() -> None:
    assert make_id("object", 0) == "object-0000"
    assert make_id("mesh", 12) == "mesh-0012"
    assert make_id("object", 0) != make_id("mesh", 0)


def test_schema_modules_do_not_import_bpy() -> None:
    import fbx_to_blender_python.schema as schema
    import fbx_to_blender_python.serialization as serialization
    import fbx_to_blender_python.validator as validator

    assert "bpy" not in sys.modules
    assert schema.SCHEMA_VERSION == "1.0.0"
    assert serialization.scene_to_dict
    assert validator.validate_scene
