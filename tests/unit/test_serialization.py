import math

import pytest

from fbx_to_blender_python.schema import Metadata, ObjectData, SceneData, TransformData, make_id
from fbx_to_blender_python.serialization import (
    SerializationError,
    scene_from_dict,
    scene_from_json,
    scene_to_dict,
    scene_to_json,
)
from ir_builders import full_scene, triangle_mesh, mesh_object, uv_seam_mesh, weighted_mesh_scene


def test_empty_scene_roundtrip() -> None:
    scene = SceneData()
    restored = scene_from_json(scene_to_json(scene))
    assert restored == scene


def test_full_scene_json_roundtrip_preserves_values() -> None:
    scene = full_scene()
    restored = scene_from_json(scene_to_json(scene, indent=None))
    assert restored == scene
    assert restored.meshes[0].vertices[1][0] == 1.0
    assert restored.objects[0].name == "Cube"


def test_uv_seam_roundtrip() -> None:
    mesh = uv_seam_mesh()
    scene = SceneData(
        objects=[mesh_object(index=0, name="Seam", mesh_id=mesh.mesh_id)],
        meshes=[mesh],
    )
    restored = scene_from_dict(scene_to_dict(scene))
    assert restored.meshes[0].uv_layers[0].coordinates == mesh.uv_layers[0].coordinates


def test_high_precision_float_is_not_rounded() -> None:
    value = 1.0000000000000002
    mesh = triangle_mesh()
    mesh.vertices[0] = (value, 0.0, 0.0)
    scene = SceneData(
        objects=[mesh_object(index=0, name="Precise", mesh_id=mesh.mesh_id)],
        meshes=[mesh],
    )
    restored = scene_from_json(scene_to_json(scene, indent=None))
    assert restored.meshes[0].vertices[0][0] == value


def test_missing_required_object_id() -> None:
    payload = scene_to_dict(SceneData())
    payload["objects"] = [{"name": "Cube", "object_type": "MESH"}]
    with pytest.raises(SerializationError) as exc:
        scene_from_dict(payload)
    assert exc.value.code == "MISSING_FIELD"


def test_unsupported_schema_version_is_rejected() -> None:
    payload = scene_to_dict(SceneData())
    payload["metadata"]["schema_version"] = "9.9.9"
    with pytest.raises(SerializationError) as exc:
        scene_from_dict(payload)
    assert exc.value.code == "UNSUPPORTED_SCHEMA_VERSION"


def test_nan_and_infinity_are_rejected() -> None:
    scene = SceneData(
        objects=[
            ObjectData(
                object_id=make_id("object", 0),
                name="Broken",
                object_type="EMPTY",
                original_type="EMPTY",
                transform=TransformData(location=(math.nan, 0.0, 0.0)),
            )
        ]
    )
    with pytest.raises(SerializationError) as nan_exc:
        scene_to_json(scene)
    assert nan_exc.value.code == "NON_FINITE_NUMBER"

    scene.objects[0].transform.location = (math.inf, 0.0, 0.0)
    with pytest.raises(SerializationError) as inf_exc:
        scene_to_dict(scene)
    assert inf_exc.value.code == "NON_FINITE_NUMBER"


def test_unknown_fields_are_kept_in_unsupported() -> None:
    payload = scene_to_dict(weighted_mesh_scene())
    payload["future_block"] = {"note": "keep-me"}
    payload["objects"][0]["mystery"] = 3
    restored = scene_from_dict(payload)
    assert restored.unsupported["future_block"] == {"note": "keep-me"}
    assert restored.objects[0].unsupported["mystery"] == 3


def test_schema_version_is_written() -> None:
    payload = scene_to_dict(SceneData(metadata=Metadata(generator_version="0.0.1")))
    assert payload["metadata"]["schema_version"] == "1.0.0"
    assert "filepath" not in payload["metadata"]
    assert "absolute_path" not in payload["metadata"]
