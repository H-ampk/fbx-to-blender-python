from fbx_to_blender_python.extractors.mesh import MeshExtractor
from fbx_to_blender_python.extractors.uv import UVExtractor
from surface_fakes import add_uv, two_quad_fake


def test_mesh_without_uv() -> None:
    mesh = two_quad_fake()
    assert UVExtractor().extract(mesh) == []
    extracted = MeshExtractor().extract(mesh, "mesh-0000")
    assert extracted.uv_layers == []
    assert extracted.seam_edges == []


def test_multiple_uv_layers_keep_order_and_selection() -> None:
    mesh = two_quad_fake()
    count = len(mesh.loops)
    first = [(-1.25 + i * 0.5, 2.5 - i * 0.25) for i in range(count)]
    second = [(0.5, 0.5)] * count
    third = [(i * 0.01, -i * 0.02) for i in range(count)]
    add_uv(mesh, "Base", first)
    add_uv(mesh, "Detail", second)
    add_uv(mesh, "日本語UV", third)
    mesh.uv_layers.active_index = 2
    mesh.uv_layers.active_render_index = 1

    layers = UVExtractor().extract(mesh)
    assert [layer.name for layer in layers] == ["Base", "Detail", "日本語UV"]
    assert layers[0].coordinates == first
    assert layers[1].coordinates == second
    assert layers[2].coordinates == third
    assert [layer.active for layer in layers] == [False, False, True]
    assert [layer.active_render for layer in layers] == [False, True, False]


def test_uv_stays_per_corner_across_seams() -> None:
    mesh = two_quad_fake()
    coordinates = [(0.0, 0.0)] * len(mesh.loops)
    # 頂点 1 は面 0 のコーナー 1 と面 1 のコーナー 0。
    coordinates[1] = (1.0, 0.0)
    coordinates[4] = (3.0, -2.0)
    add_uv(mesh, "UVMap", coordinates)
    layer = UVExtractor().extract(mesh)[0]
    assert mesh.loops[1].vertex_index == mesh.loops[4].vertex_index == 1
    assert layer.coordinates[1] == (1.0, 0.0)
    assert layer.coordinates[4] == (3.0, -2.0)


def test_explicit_seam_flags_are_separate() -> None:
    mesh = two_quad_fake()
    add_uv(mesh, "UVMap", [(0.0, 0.0)] * len(mesh.loops))
    mesh.edges[5].use_seam = True
    extracted = MeshExtractor().extract(mesh, "mesh-0000")
    assert extracted.seam_edges == [(1, 4)]
    # UV 座標が連続していても明示的なシームは保持する。
    assert len(set(extracted.uv_layers[0].coordinates)) == 1


def test_uv_values_are_not_normalized() -> None:
    mesh = two_quad_fake()
    coordinates = [(-7.5, 12.25)] + [(1.0 / 3.0, 1e-9)] * (len(mesh.loops) - 1)
    add_uv(mesh, "UVMap", coordinates)
    layer = UVExtractor().extract(mesh)[0]
    assert layer.coordinates[0] == (-7.5, 12.25)
    assert layer.coordinates[1] == (1.0 / 3.0, 1e-9)


def test_uv_follows_face_order_when_loops_are_reordered() -> None:
    mesh = two_quad_fake()
    coordinates = [(float(i), 0.0) for i in range(len(mesh.loops))]
    add_uv(mesh, "UVMap", coordinates)
    # 面 0 と面 1 の loop 範囲を入れ替えた状態を模す。
    mesh.polygons[0].loop_start = 4
    mesh.polygons[1].loop_start = 0
    layer = UVExtractor().extract(mesh)[0]
    assert layer.coordinates[:4] == coordinates[4:8]
    assert layer.coordinates[4:8] == coordinates[:4]


def test_pinned_uv_is_reported() -> None:
    mesh = two_quad_fake()
    add_uv(mesh, "UVMap", [(0.0, 0.0)] * len(mesh.loops))
    mesh.uv_layers[0].data[0].pin_uv = True
    extractor = MeshExtractor()
    extractor.extract(mesh, "mesh-0000")
    assert "UV_PIN_NOT_EXTRACTED" in {item.code for item in extractor.diagnostics}
