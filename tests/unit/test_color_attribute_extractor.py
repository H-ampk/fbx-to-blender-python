import pytest

from fbx_to_blender_python.extractors.color_attribute import ColorAttributeExtractor
from fbx_to_blender_python.extractors.mesh import MeshExtractor
from surface_fakes import add_color, two_quad_fake


def test_mesh_without_colors() -> None:
    assert ColorAttributeExtractor().extract(two_quad_fake()) == []


@pytest.mark.parametrize("data_type", ["FLOAT_COLOR", "BYTE_COLOR"])
@pytest.mark.parametrize("domain", ["POINT", "CORNER"])
def test_color_type_and_domain_are_kept(data_type: str, domain: str) -> None:
    mesh = two_quad_fake()
    count = len(mesh.vertices) if domain == "POINT" else len(mesh.loops)
    colors = [(0.1 * (i % 3), 0.25, 1.25, 0.5) for i in range(count)]
    add_color(mesh, "Col", data_type, domain, colors)
    attribute = ColorAttributeExtractor().extract(mesh)[0]
    assert attribute.name == "Col"
    assert attribute.data_type == data_type
    assert attribute.domain == domain
    # color（リニア）を読み、color_srgb は使わない。
    assert attribute.colors == colors


def test_multiple_colors_keep_order_and_selection() -> None:
    mesh = two_quad_fake()
    add_color(mesh, "A", "FLOAT_COLOR", "POINT", [(1.0, 0.0, 0.0, 1.0)] * len(mesh.vertices))
    add_color(mesh, "頂点カラー", "BYTE_COLOR", "CORNER", [(0.0, 1.0, 0.0, 0.5)] * len(mesh.loops))
    add_color(mesh, "C", "FLOAT_COLOR", "CORNER", [(0.0, 0.0, 1.0, 0.0)] * len(mesh.loops))
    mesh.color_attributes.active_color_index = 1
    mesh.color_attributes.render_color_index = 2
    attributes = ColorAttributeExtractor().extract(mesh)
    assert [item.name for item in attributes] == ["A", "頂点カラー", "C"]
    assert [item.active for item in attributes] == [False, True, False]
    assert [item.active_render for item in attributes] == [False, False, True]


def test_unsupported_color_is_reported() -> None:
    mesh = two_quad_fake()
    add_color(mesh, "Odd", "FLOAT", "FACE", [(0.0, 0.0, 0.0, 1.0)] * len(mesh.polygons))
    extractor = MeshExtractor()
    extracted = extractor.extract(mesh, "mesh-0000")
    codes = {item.code for item in extractor.diagnostics}
    assert {"UNSUPPORTED_COLOR_TYPE", "UNSUPPORTED_COLOR_DOMAIN"} <= codes
    assert extracted.color_attributes[0].data_type == "FLOAT"
    assert extracted.color_attributes[0].domain == "FACE"
