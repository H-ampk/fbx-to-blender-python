from types import SimpleNamespace

from fbx_to_blender_python.extractors.mesh import MeshExtractor
from fbx_to_blender_python.extractors.normal import NormalExtractor, has_custom_normals
from surface_fakes import set_custom_normals, two_quad_fake


def test_computed_normals_are_not_custom() -> None:
    mesh = two_quad_fake()
    mesh.attributes.append(SimpleNamespace(name="sharp_face", data_type="BOOLEAN", domain="FACE", data=[]))
    normals = NormalExtractor().extract(mesh)
    assert normals is not None
    assert normals.domain == "LOOP"
    assert normals.custom is False
    assert normals.encoded_custom_normals is None
    assert len(normals.vectors) == len(mesh.loops)
    assert has_custom_normals(mesh) is False


def test_corner_normals_are_kept_per_corner() -> None:
    mesh = two_quad_fake()
    mesh.corner_normals[0].vector = (1.0, 0.0, 0.0)
    mesh.corner_normals[4].vector = (0.0, -1.0, 0.0)
    normals = NormalExtractor().extract(mesh)
    assert normals.vectors[0] == (1.0, 0.0, 0.0)
    assert normals.vectors[4] == (0.0, -1.0, 0.0)


def test_custom_normals_keep_encoding() -> None:
    mesh = two_quad_fake()
    encoded = [(i * 10, -i * 20) for i in range(len(mesh.loops))]
    set_custom_normals(mesh, encoded)
    extracted = MeshExtractor().extract(mesh, "mesh-0000")
    assert extracted.normals.custom is True
    assert extracted.normals.encoded_custom_normals == encoded
    assert extracted.unsupported["custom_normals"] == {"status": "EXTRACTED", "present": True}


def test_custom_normals_without_encoding_are_reported() -> None:
    mesh = two_quad_fake()
    mesh.has_custom_normals = True
    extractor = NormalExtractor()
    normals = extractor.extract(mesh, "mesh-0000")
    assert normals.custom is True
    assert normals.encoded_custom_normals is None
    assert [item.code for item in extractor.diagnostics] == ["CUSTOM_NORMAL_ENCODING_UNAVAILABLE"]


def test_sharp_edges_are_vertex_pairs() -> None:
    mesh = two_quad_fake()
    mesh.edges[0].use_edge_sharp = True
    mesh.edges[5].use_edge_sharp = True
    extracted = MeshExtractor().extract(mesh, "mesh-0000")
    assert extracted.sharp_edges == [(0, 1), (1, 4)]
    assert extracted.smooth_flags == [True, False, True, True]
