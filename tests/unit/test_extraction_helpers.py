from fbx_to_blender_python.extractors.helpers import (
    assign_ids,
    datablock_key,
    deferred_payload,
    matrix_to_ir,
    mesh_sort_key,
    object_sort_key,
    vec3_from,
)
from fbx_to_blender_python.schema import make_id
from extraction_fakes import FakeMesh, cube_mesh


def test_object_sort_key_uses_type_name_parent_and_occurrence() -> None:
    first = object_sort_key(category="MESH", name="Cube", parent_name=None, occurrence=0)
    second = object_sort_key(category="MESH", name="Cube", parent_name="Root", occurrence=0)
    third = object_sort_key(category="MESH", name="Cube.001", parent_name=None, occurrence=0)
    assert first < third
    assert first < second
    duplicate = object_sort_key(category="MESH", name="Cube", parent_name=None, occurrence=1)
    assert first < duplicate


def test_mesh_sort_key_is_independent_of_object_name_only() -> None:
    user = object_sort_key(category="MESH", name="A", parent_name=None, occurrence=0)
    left = mesh_sort_key(name="Shared", first_user_key=user, occurrence=0)
    right = mesh_sort_key(name="Shared", first_user_key=user, occurrence=1)
    assert left < right


def test_assign_ids_are_deterministic() -> None:
    assert assign_ids("object", 2) == [make_id("object", 0), make_id("object", 1)]
    assert assign_ids("mesh", 1) == ["mesh-0000"]


def test_matrix_to_ir_does_not_round_values() -> None:
    value = 1.0000000000000002
    matrix = [
        [value, 0.0, 0.0, 0.0],
        [0.0, 1.0, 0.0, 0.0],
        [0.0, 0.0, 1.0, 0.0],
        [0.0, 0.0, 0.0, 1.0],
    ]
    converted = matrix_to_ir(matrix)
    assert converted[0][0] == value


def test_vec3_from_keeps_original_floats() -> None:
    value = 0.123456789012345
    assert vec3_from((value, 1.0, -2.0))[0] == value


def test_datablock_key_uses_pointer_when_available() -> None:
    mesh = cube_mesh(pointer=42)
    assert datablock_key(mesh) == 42
    other = FakeMesh("Other", [(0.0, 0.0, 0.0)], [], [], pointer=42)
    assert datablock_key(other) == 42
    different = cube_mesh(pointer=43)
    assert datablock_key(different) != datablock_key(mesh)


def test_deferred_payload_distinguishes_missing_and_unextracted() -> None:
    missing = deferred_payload(present=False, count=0)
    present = deferred_payload(present=True, count=2)
    assert missing["status"] == "NOT_EXTRACTED"
    assert missing["present"] is False
    assert present["present"] is True
    assert present["count"] == 2
