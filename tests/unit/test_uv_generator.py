import copy

import pytest
from fake_bpy import run_generated
from surface_fakes import surface_mesh, surface_scene

from fbx_to_blender_python.generators import GenerationError, PythonScriptGenerator
from fbx_to_blender_python.generators.script import collect_diagnostics
from fbx_to_blender_python.schema import UVLayerData
from fbx_to_blender_python.serialization import scene_from_json, scene_to_json
from fbx_to_blender_python.validator import validate_scene


def _mesh(namespace):
    return namespace["bpy"].data.meshes[0]


def _codes(scene, severity=None):
    return {issue.code for issue in validate_scene(scene).issues if severity is None or issue.severity == severity}


def test_uv_layers_are_restored_in_order() -> None:
    scene = surface_scene()
    namespace, _ = run_generated(PythonScriptGenerator().generate(scene))
    mesh = _mesh(namespace)
    assert [layer.name for layer in mesh.uv_layers] == ["UVMap", "ライトマップ"]
    source = scene.meshes[0]
    for layer, expected in zip(mesh.uv_layers, source.uv_layers):
        assert [tuple(item.uv) for item in layer.data] == [tuple(uv) for uv in expected.coordinates]
    assert mesh.uv_layers.active_index == 1
    assert mesh.uv_layers.active_render_index == 0


def test_uv_seams_are_restored_by_vertex_pair() -> None:
    namespace, _ = run_generated(PythonScriptGenerator().generate(surface_scene()))
    mesh = _mesh(namespace)
    seams = {tuple(sorted(edge.vertices)) for edge in mesh.edges if edge.use_seam}
    assert seams == {(1, 4), (3, 4)}


def test_uv_is_restored_once_for_shared_mesh() -> None:
    scene = surface_scene()
    second = copy.deepcopy(scene.objects[0])
    second.object_id = "object-0001"
    second.name = "Other"
    scene.objects.append(second)
    source = PythonScriptGenerator().generate(scene)
    assert source.count("def _restore_uv_0000(") == 1
    namespace, _ = run_generated(source)
    assert len(_mesh(namespace).uv_layers) == 2


def test_mesh_without_uv_creates_no_layers() -> None:
    mesh = surface_mesh()
    mesh.uv_layers = []
    mesh.seam_edges = []
    namespace, _ = run_generated(PythonScriptGenerator().generate(surface_scene(mesh)))
    assert len(_mesh(namespace).uv_layers) == 0


def test_uv_layer_limit_is_diagnosed() -> None:
    mesh = surface_mesh()
    base = mesh.uv_layers[0]
    mesh.uv_layers = [
        UVLayerData(name=f"UV{i}", coordinates=list(base.coordinates), active=i == 8, active_render=i == 0)
        for i in range(9)
    ]
    scene = surface_scene(mesh)
    codes = [item.code for item in collect_diagnostics(scene)]
    assert "UV_LAYER_NOT_RESTORED" in codes
    assert codes[0] == "PARTIAL_SCENE_RECONSTRUCTION"
    namespace, _ = run_generated(PythonScriptGenerator().generate(scene))
    assert len(_mesh(namespace).uv_layers) == 8


def test_corner_mapping_failure_is_an_error() -> None:
    source = PythonScriptGenerator().generate(surface_scene())
    namespace, _ = run_generated(source)
    mesh = _mesh(namespace)
    mapping = namespace["_corner_mapping"]
    # 面の頂点順が回転している場合は対応付ける。
    faces = [[1, 4, 3, 0], [1, 2, 5, 4], [3, 4, 6]]
    assert mapping(mesh, "mesh-0000", faces)[:4] == [1, 2, 3, 0]
    with pytest.raises(RuntimeError, match="CORNER_MAPPING_FAILED"):
        mapping(mesh, "mesh-0000", [[0, 1, 2, 3], [1, 2, 5, 4], [3, 4, 6]])


def test_invalid_uv_is_rejected() -> None:
    mesh = surface_mesh()
    mesh.uv_layers[0].coordinates = mesh.uv_layers[0].coordinates[:-1]
    scene = surface_scene(mesh)
    assert "UV_LOOP_COUNT_MISMATCH" in _codes(scene, "ERROR")
    with pytest.raises(GenerationError):
        PythonScriptGenerator().generate(scene)

    mesh = surface_mesh()
    mesh.uv_layers[0].coordinates[0] = (0.0, 0.0, 0.0)
    assert "INVALID_UV_DIMENSION" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.uv_layers[0].coordinates[0] = (float("nan"), 0.0)
    mesh.uv_layers[0].coordinates[1] = (0.0, float("inf"))
    assert "NON_FINITE_UV" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.uv_layers[1].name = "UVMap"
    assert "DUPLICATE_UV_LAYER_NAME" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.uv_layers[0].active = True
    assert "MULTIPLE_ACTIVE_UV_LAYERS" in _codes(surface_scene(mesh), "ERROR")


def test_seam_edges_round_trip_and_legacy_ir() -> None:
    scene = surface_scene()
    restored = scene_from_json(scene_to_json(scene))
    assert restored.meshes[0].seam_edges == [(4, 1), (3, 4)]
    assert restored.meshes[0].sharp_edges == [(1, 4)]

    import json

    payload = json.loads(scene_to_json(scene))
    del payload["meshes"][0]["seam_edges"]
    del payload["meshes"][0]["sharp_edges"]
    legacy = scene_from_json(json.dumps(payload))
    assert legacy.meshes[0].seam_edges is None
    assert legacy.meshes[0].sharp_edges is None
    assert validate_scene(legacy).ok
