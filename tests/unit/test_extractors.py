from pathlib import Path

from fbx_to_blender_python.extractors.mesh import MeshExtractor
from fbx_to_blender_python.extractors.object import ExtractContext, ObjectExtractor
from fbx_to_blender_python.extractors.scene import SceneExtractor
from fbx_to_blender_python.extractors.transform import TransformExtractor
from fbx_to_blender_python.importer import ImportResult
from fbx_to_blender_python.schema import make_id
from fbx_to_blender_python.serialization import scene_from_json, scene_to_json
from fbx_to_blender_python.validator import validate_scene
from extraction_fakes import FakeMesh, FakeObject, cube_mesh


def test_mesh_extractor_keeps_vertex_edge_face_order() -> None:
    mesh = FakeMesh(
        "Mixed",
        [
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (1.0, 1.0, 0.0),
            (0.0, 1.0, 0.0),
            (0.5, 1.5, 0.0),
            (9.0, 9.0, 9.0),
        ],
        [(0, 1), (1, 2), (2, 3), (3, 0), (3, 4), (4, 2), (5, 5)],
        [[0, 1, 2], [0, 1, 2, 3], [0, 1, 2, 3, 4]],
        smooth=[False, True, False],
    )
    extracted = MeshExtractor().extract(mesh, make_id("mesh", 0))
    assert extracted.vertices[5] == (9.0, 9.0, 9.0)
    assert extracted.edges[-1] == (5, 5)
    assert extracted.faces[0] == [0, 1, 2]
    assert extracted.faces[1] == [0, 1, 2, 3]
    assert extracted.faces[2] == [0, 1, 2, 3, 4]
    assert extracted.smooth_flags == [False, True, False]
    assert extracted.uv_layers == []
    assert extracted.unsupported["uv_layers"]["present"] is False


def test_mesh_extractor_records_extracted_uv() -> None:
    mesh = FakeMesh("UVMesh", [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)], [], [[0, 1, 2]], uv_layers=["UVMap"])
    extracted = MeshExtractor().extract(mesh, "mesh-0000")
    assert [layer.name for layer in extracted.uv_layers] == ["UVMap"]
    assert len(extracted.uv_layers[0].coordinates) == 3
    assert extracted.unsupported["uv_layers"]["present"] is True
    assert extracted.unsupported["uv_layers"]["status"] == "EXTRACTED"
    assert extracted.unsupported["uv_layers"]["names"] == ["UVMap"]


def test_transform_extractor_keeps_local_values() -> None:
    obj = FakeObject(
        "Moved",
        "MESH",
        data=cube_mesh(),
        location=(1.25, -2.5, 3.75),
        rotation_mode="QUATERNION",
        rotation_quaternion=(0.7071067811865476, 0.0, 0.0, 0.7071067811865476),
        scale=(-1.0, 2.0, 0.5),
    )
    transform = TransformExtractor().extract(obj)
    assert transform.location == (1.25, -2.5, 3.75)
    assert transform.rotation_mode == "QUATERNION"
    assert transform.scale == (-1.0, 2.0, 0.5)
    assert transform.matrix_world[0][3] == 1.25


def test_object_extractor_keeps_suffix_and_parent() -> None:
    parent = FakeObject("Parent", "EMPTY", pointer=1)
    child_mesh = cube_mesh(pointer=10)
    child = FakeObject("Child.001", "MESH", data=child_mesh, parent=parent, pointer=2)
    context = ExtractContext(
        object_id_by_key={1: "object-0000", 2: "object-0001"},
        mesh_id_by_key={10: "mesh-0000"},
        imported_keys={1, 2},
    )
    extracted = ObjectExtractor().extract(child, context)
    assert extracted.name == "Child.001"
    assert extracted.parent_id == "object-0000"
    assert extracted.data_id == "mesh-0000"


def test_scene_extractor_shares_mesh_by_datablock_identity() -> None:
    shared = cube_mesh(name="SharedMesh", pointer=50)
    clone = cube_mesh(name="SharedMesh", pointer=51)
    first = FakeObject("A", "MESH", data=shared, pointer=1)
    second = FakeObject("B", "MESH", data=shared, pointer=2)
    third = FakeObject("C", "MESH", data=clone, pointer=3)
    scene = SceneExtractor().extract_objects([first, second, third], blender_version="test")
    by_name = {obj.name: obj for obj in scene.objects}
    assert by_name["A"].data_id == by_name["B"].data_id
    assert by_name["A"].data_id != by_name["C"].data_id
    assert len(scene.meshes) == 2
    assert validate_scene(scene).ok
    restored = scene_from_json(scene_to_json(scene))
    assert restored.objects[0].data_id == scene.objects[0].data_id


def test_scene_extractor_is_reproducible_for_same_input_order() -> None:
    mesh = cube_mesh(pointer=7)
    objects = [
        FakeObject("Cube.001", "MESH", data=mesh, pointer=2),
        FakeObject("Cube", "MESH", data=cube_mesh(name="CubeMesh", pointer=8), pointer=1),
    ]
    first = SceneExtractor().extract_objects(objects)
    second = SceneExtractor().extract_objects(list(reversed(objects)))
    assert [obj.object_id for obj in first.objects] == [obj.object_id for obj in second.objects]
    assert [obj.name for obj in first.objects] == [obj.name for obj in second.objects]
    assert [mesh.mesh_id for mesh in first.meshes] == [mesh.mesh_id for mesh in second.meshes]


def test_scene_extractor_keeps_unsupported_objects() -> None:
    camera = FakeObject("Cam", "CAMERA", pointer=9)
    scene = SceneExtractor().extract_objects([camera])
    assert len(scene.objects) == 1
    assert scene.objects[0].object_type == "CAMERA"
    assert scene.objects[0].unsupported["camera_light_settings"]["present"] is True
    codes = {item.code for item in scene.diagnostics}
    assert "CAMERA_LIGHT_DETAILS_NOT_EXTRACTED" in codes
    assert "DEFERRED_FEATURES_NOT_EXTRACTED" in codes


def test_extract_from_import_result() -> None:
    obj = FakeObject("Single", "MESH", data=cube_mesh(pointer=3), pointer=4)
    result = ImportResult(
        filepath=Path("model.fbx"),
        success=True,
        objects=[],
        object_count=1,
        root_object_names=["Single"],
        warnings=[],
        duration_seconds=0.0,
        blender_objects=[obj],
    )
    scene = SceneExtractor().extract(result)
    assert scene.objects[0].name == "Single"
    assert scene.meshes[0].vertices[0] == (-1.0, -1.0, -1.0)
    assert validate_scene(scene).ok
