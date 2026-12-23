"""表面情報の単体テスト用データ。実モデルは使わない。"""

from __future__ import annotations

from types import SimpleNamespace

from extraction_fakes import FakeMesh

from fbx_to_blender_python.schema import ColorAttributeData, MeshData, NormalData, SceneData, UVLayerData
from ir_builders import mesh_object


def two_quad_fake() -> FakeMesh:
    """共有辺を持つ 2 枚の四角形と三角形、N-gon。"""
    return FakeMesh(
        "Surface",
        [
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (2.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (1.0, 1.0, 0.0),
            (2.0, 1.0, 0.0),
            (0.0, 2.0, 0.0),
            (1.0, 2.0, 0.0),
            (2.0, 2.0, 0.0),
            (1.0, 3.0, 0.0),
        ],
        [(0, 1), (1, 2), (3, 4), (4, 5), (0, 3), (1, 4), (2, 5), (3, 6), (6, 7), (7, 4), (6, 8), (8, 9), (9, 7)],
        [[0, 1, 4, 3], [1, 2, 5, 4], [3, 4, 7, 6], [6, 7, 9, 8]],
        smooth=[True, False, True, True],
    )


def add_uv(mesh: FakeMesh, name: str, coordinates: list[tuple[float, float]]) -> None:
    mesh.uv_layers.append(
        SimpleNamespace(name=name, data=[SimpleNamespace(uv=tuple(uv), pin_uv=False) for uv in coordinates])
    )
    if mesh.uv_layers.active_index < 0:
        mesh.uv_layers.active_index = 0
        mesh.uv_layers.active_render_index = 0


def add_color(mesh: FakeMesh, name: str, data_type: str, domain: str, colors: list[tuple[float, float, float, float]]) -> None:
    mesh.color_attributes.append(
        SimpleNamespace(
            name=name,
            data_type=data_type,
            domain=domain,
            data=[SimpleNamespace(color=tuple(color), color_srgb=(9.0, 9.0, 9.0, 9.0)) for color in colors],
        )
    )
    if mesh.color_attributes.active_color_index < 0:
        mesh.color_attributes.active_color_index = 0
        mesh.color_attributes.render_color_index = 0


def set_custom_normals(mesh: FakeMesh, encoded: list[tuple[int, int]]) -> None:
    mesh.has_custom_normals = True
    mesh.attributes.append(
        SimpleNamespace(
            name="custom_normal",
            data_type="INT16_2D",
            domain="CORNER",
            data=[SimpleNamespace(value=tuple(pair)) for pair in encoded],
        )
    )


def surface_mesh(*, mesh_id: str = "mesh-0000", name: str = "Surface") -> MeshData:
    """UV 2 層、シーム、シャープエッジ、カスタム法線、カラー属性 2 件を持つ IR。"""
    faces = [[0, 1, 4, 3], [1, 2, 5, 4], [3, 4, 6]]
    loop_count = sum(len(face) for face in faces)
    return MeshData(
        mesh_id=mesh_id,
        name=name,
        vertices=[
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (2.0, 0.0, 0.0),
            (0.0, 1.0, 0.0),
            (1.0, 1.0, 0.0),
            (2.0, 1.0, 0.0),
            (0.5, 2.0, 0.0),
        ],
        edges=[(0, 1), (1, 2), (3, 4), (4, 5), (0, 3), (1, 4), (2, 5), (3, 6), (4, 6)],
        faces=faces,
        smooth_flags=[True, False, True],
        uv_layers=[
            UVLayerData(
                name="UVMap",
                coordinates=[(-0.5 + i * 0.25, 1.75 - i * 0.1) for i in range(loop_count)],
                active=False,
                active_render=True,
            ),
            UVLayerData(
                name="ライトマップ",
                coordinates=[(0.5, 0.5)] * loop_count,
                active=True,
                active_render=False,
            ),
        ],
        normals=NormalData(
            domain="LOOP",
            vectors=[(0.0, 0.0, 1.0)] * loop_count,
            custom=True,
            encoded_custom_normals=[(100 * i - 300, 32767 - i) for i in range(loop_count)],
        ),
        color_attributes=[
            ColorAttributeData(
                name="色",
                domain="POINT",
                data_type="FLOAT_COLOR",
                colors=[(-0.25, 0.5, 1.5, 0.1 * i) for i in range(7)],
                active=False,
                active_render=True,
            ),
            ColorAttributeData(
                name="Col",
                domain="CORNER",
                data_type="BYTE_COLOR",
                colors=[(0.2, 0.4, 0.6, 0.8)] * loop_count,
                active=True,
                active_render=False,
            ),
        ],
        sharp_edges=[(1, 4)],
        seam_edges=[(4, 1), (3, 4)],
    )


def surface_scene(mesh: MeshData | None = None) -> SceneData:
    mesh = mesh or surface_mesh()
    return SceneData(objects=[mesh_object(index=0, name="Obj", mesh_id=mesh.mesh_id)], meshes=[mesh])
