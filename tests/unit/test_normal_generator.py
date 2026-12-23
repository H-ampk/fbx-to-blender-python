import pytest
from fake_bpy import run_generated
from surface_fakes import surface_mesh, surface_scene

from fbx_to_blender_python.generators import GenerationError, PythonScriptGenerator
from fbx_to_blender_python.generators.normal import corner_vectors
from fbx_to_blender_python.generators.script import collect_diagnostics
from fbx_to_blender_python.schema import NormalData
from fbx_to_blender_python.serialization import scene_from_json, scene_to_json
from fbx_to_blender_python.validator import validate_scene


def _mesh(namespace):
    return namespace["bpy"].data.meshes[0]


def _codes(scene, severity=None):
    return {issue.code for issue in validate_scene(scene).issues if severity is None or issue.severity == severity}


def test_encoded_custom_normals_and_sharp_edges_are_restored() -> None:
    scene = surface_scene()
    namespace, _ = run_generated(PythonScriptGenerator().generate(scene))
    mesh = _mesh(namespace)
    assert mesh.has_custom_normals is True
    attribute = mesh.attributes.get("custom_normal")
    assert [tuple(item.value) for item in attribute.data] == scene.meshes[0].normals.encoded_custom_normals
    sharp = {tuple(sorted(edge.vertices)) for edge in mesh.edges if edge.use_edge_sharp}
    assert sharp == {(1, 4)}


def test_computed_normals_do_not_become_custom() -> None:
    mesh = surface_mesh()
    mesh.normals = NormalData(domain="LOOP", vectors=[(0.0, 0.0, 1.0)] * 11, custom=False)
    source = PythonScriptGenerator().generate(surface_scene(mesh))
    assert "_restore_encoded_custom_normals(mesh, 'mesh-0000'" not in source
    assert "_restore_vector_custom_normals(mesh, 'mesh-0000'" not in source
    namespace, _ = run_generated(source)
    assert _mesh(namespace).has_custom_normals is False


def test_legacy_normals_are_not_applied_as_custom() -> None:
    mesh = surface_mesh()
    mesh.normals = NormalData(domain="LOOP", vectors=[(0.0, 0.0, 1.0)] * 11)
    scene = surface_scene(mesh)
    codes = [item.code for item in collect_diagnostics(scene)]
    assert "NORMALS_CUSTOM_FLAG_UNKNOWN" in codes
    namespace, _ = run_generated(PythonScriptGenerator().generate(scene))
    assert _mesh(namespace).has_custom_normals is False


def test_vector_custom_normals_use_split_api() -> None:
    mesh = surface_mesh()
    vectors = [(0.0, 0.6, 0.8)] * 11
    mesh.normals = NormalData(domain="LOOP", vectors=vectors, custom=True)
    scene = surface_scene(mesh)
    assert "CUSTOM_NORMALS_REENCODED" in [item.code for item in collect_diagnostics(scene)]
    namespace, _ = run_generated(PythonScriptGenerator().generate(scene))
    assert _mesh(namespace).custom_normals == vectors


def test_vertex_and_face_custom_normals_expand_to_corners() -> None:
    mesh = surface_mesh()
    mesh.normals = NormalData(domain="FACE", vectors=[(1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)], custom=True)
    expanded = corner_vectors(mesh)
    assert expanded[:4] == [(1.0, 0.0, 0.0)] * 4
    assert expanded[8:] == [(0.0, 0.0, 1.0)] * 3
    mesh.normals = NormalData(domain="VERTEX", vectors=[(float(i), 0.0, 1.0) for i in range(7)], custom=True)
    assert corner_vectors(mesh)[4] == (1.0, 0.0, 1.0)


def test_unknown_custom_domain_is_diagnosed() -> None:
    mesh = surface_mesh()
    mesh.normals = NormalData(domain="EDGE", vectors=[], custom=True)
    codes = [item.code for item in collect_diagnostics(surface_scene(mesh))]
    assert "CUSTOM_NORMALS_NOT_RESTORED" in codes
    assert "PARTIAL_SCENE_RECONSTRUCTION" in codes


def test_invalid_normals_are_rejected() -> None:
    mesh = surface_mesh()
    mesh.normals.vectors = mesh.normals.vectors[:-1]
    assert "NORMAL_COUNT_MISMATCH" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.normals.vectors[0] = (0.0, 1.0)
    assert "INVALID_NORMAL_DIMENSION" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.normals.vectors[0] = (float("inf"), 0.0, 1.0)
    assert "NON_FINITE_NORMAL" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.normals.encoded_custom_normals[0] = (40000, 0)
    scene = surface_scene(mesh)
    assert "INVALID_CUSTOM_NORMAL_ENCODING" in _codes(scene, "ERROR")
    with pytest.raises(GenerationError):
        PythonScriptGenerator().generate(scene)

    mesh = surface_mesh()
    mesh.normals.custom = False
    assert "UNEXPECTED_CUSTOM_NORMAL_ENCODING" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.sharp_edges = [(0, 99)]
    assert "INVALID_SHARP_EDGE" in _codes(surface_scene(mesh), "ERROR")


def test_normals_round_trip() -> None:
    scene = surface_scene()
    restored = scene_from_json(scene_to_json(scene))
    assert restored.meshes[0].normals == scene.meshes[0].normals
