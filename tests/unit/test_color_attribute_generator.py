import pytest
from fake_bpy import run_generated
from surface_fakes import surface_mesh, surface_scene

from fbx_to_blender_python.generators import GenerationError, PythonScriptGenerator
from fbx_to_blender_python.generators.script import collect_diagnostics
from fbx_to_blender_python.schema import ColorAttributeData
from fbx_to_blender_python.serialization import scene_from_json, scene_to_json
from fbx_to_blender_python.validator import validate_scene


def _mesh(namespace):
    return namespace["bpy"].data.meshes[0]


def _codes(scene, severity=None):
    return {issue.code for issue in validate_scene(scene).issues if severity is None or issue.severity == severity}


def test_color_attributes_are_restored() -> None:
    scene = surface_scene()
    namespace, _ = run_generated(PythonScriptGenerator().generate(scene))
    mesh = _mesh(namespace)
    attributes = list(mesh.color_attributes)
    assert [item.name for item in attributes] == ["色", "Col"]
    assert [(item.data_type, item.domain) for item in attributes] == [("FLOAT_COLOR", "POINT"), ("BYTE_COLOR", "CORNER")]
    for attribute, expected in zip(attributes, scene.meshes[0].color_attributes):
        assert [tuple(item.color) for item in attribute.data] == [tuple(color) for color in expected.colors]
    assert mesh.color_attributes.active_color_index == 1
    assert mesh.color_attributes.render_color_index == 0


def test_negative_float_color_is_written_unchanged() -> None:
    source = PythonScriptGenerator().generate(surface_scene())
    assert "-0.25, 0.5, 1.5, 0.0" in source
    assert "color_srgb" not in source


def test_mesh_without_colors() -> None:
    mesh = surface_mesh()
    mesh.color_attributes = []
    namespace, _ = run_generated(PythonScriptGenerator().generate(surface_scene(mesh)))
    assert len(_mesh(namespace).color_attributes) == 0


@pytest.mark.parametrize(
    ("data_type", "domain", "code"),
    [("FLOAT", "POINT", "UNSUPPORTED_COLOR_TYPE"), ("FLOAT_COLOR", "FACE", "UNSUPPORTED_COLOR_DOMAIN")],
)
def test_unsupported_color_is_skipped_with_diagnostic(data_type: str, domain: str, code: str) -> None:
    mesh = surface_mesh()
    colors = [(0.0, 0.0, 0.0, 1.0)] * len(mesh.vertices) if domain == "POINT" else []
    mesh.color_attributes.insert(0, ColorAttributeData(name="Odd", domain=domain, data_type=data_type, colors=colors))
    scene = surface_scene(mesh)
    codes = [item.code for item in collect_diagnostics(scene)]
    assert code in codes
    assert "PARTIAL_SCENE_RECONSTRUCTION" in codes
    namespace, _ = run_generated(PythonScriptGenerator().generate(scene))
    rebuilt = _mesh(namespace)
    assert [item.name for item in rebuilt.color_attributes] == ["色", "Col"]
    # 選択位置は作成できた属性の中で対応付ける。
    assert rebuilt.color_attributes.active_color_index == 1
    assert rebuilt.color_attributes.render_color_index == 0


def test_invalid_colors_are_rejected() -> None:
    mesh = surface_mesh()
    mesh.color_attributes[0].colors = mesh.color_attributes[0].colors[:-1]
    assert "COLOR_COUNT_MISMATCH" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.color_attributes[1].colors = mesh.color_attributes[1].colors[:-1]
    assert "COLOR_COUNT_MISMATCH" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.color_attributes[0].colors[0] = (1.0, 1.0, 1.0)
    scene = surface_scene(mesh)
    assert "INVALID_COLOR_DIMENSION" in _codes(scene, "ERROR")
    with pytest.raises(GenerationError):
        PythonScriptGenerator().generate(scene)

    mesh = surface_mesh()
    mesh.color_attributes[0].colors[0] = (1.0, float("nan"), 1.0, 1.0)
    assert "NON_FINITE_COLOR" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.color_attributes[1].name = "色"
    assert "DUPLICATE_COLOR_ATTRIBUTE_NAME" in _codes(surface_scene(mesh), "ERROR")

    mesh = surface_mesh()
    mesh.color_attributes[0].active = True
    assert "MULTIPLE_ACTIVE_COLOR_ATTRIBUTES" in _codes(surface_scene(mesh), "ERROR")


def test_color_name_conflict_with_uv_is_warning() -> None:
    mesh = surface_mesh()
    mesh.color_attributes[0].name = "UVMap"
    result = validate_scene(surface_scene(mesh))
    assert result.ok
    assert "ATTRIBUTE_NAME_CONFLICT" in {issue.code for issue in result.warnings}


def test_color_round_trip() -> None:
    scene = surface_scene()
    restored = scene_from_json(scene_to_json(scene))
    assert restored.meshes[0].color_attributes == scene.meshes[0].color_attributes
