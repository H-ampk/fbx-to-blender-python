"""単体テスト用の中間データ生成。実モデルや第三者データは使わない。"""

from __future__ import annotations

from fbx_to_blender_python.schema import (
    AnimationCurveData,
    ArmatureData,
    BoneData,
    KeyframeData,
    MaterialData,
    MeshData,
    Metadata,
    ObjectData,
    SceneData,
    ShapeKeyData,
    TextureData,
    TextureReference,
    TransformData,
    UVLayerData,
    VertexGroupData,
    WeightData,
    make_id,
)


def triangle_mesh(*, mesh_id: str | None = None, name: str = "Triangle") -> MeshData:
    return MeshData(
        mesh_id=mesh_id or make_id("mesh", 0),
        name=name,
        vertices=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)],
        edges=[(0, 1), (1, 2), (2, 0)],
        faces=[[0, 1, 2]],
        material_indices=[0],
        smooth_flags=[False],
    )


def quad_mesh(*, mesh_id: str | None = None, name: str = "Quad") -> MeshData:
    return MeshData(
        mesh_id=mesh_id or make_id("mesh", 0),
        name=name,
        vertices=[
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (1.0, 1.0, 0.0),
            (0.0, 1.0, 0.0),
        ],
        edges=[(0, 1), (1, 2), (2, 3), (3, 0)],
        faces=[[0, 1, 2, 3]],
        material_indices=[0],
        smooth_flags=[True],
    )


def ngon_mesh(*, mesh_id: str | None = None, name: str = "Ngon") -> MeshData:
    return MeshData(
        mesh_id=mesh_id or make_id("mesh", 0),
        name=name,
        vertices=[
            (0.0, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (1.5, 0.8, 0.0),
            (0.5, 1.4, 0.0),
            (-0.5, 0.8, 0.0),
        ],
        edges=[(0, 1), (1, 2), (2, 3), (3, 4), (4, 0)],
        faces=[[0, 1, 2, 3, 4]],
    )


def uv_seam_mesh() -> MeshData:
    mesh = quad_mesh(name="SeamQuad")
    mesh.faces = [[0, 1, 2], [0, 2, 3]]
    mesh.edges = [(0, 1), (1, 2), (2, 0), (2, 3), (3, 0)]
    mesh.material_indices = [0, 0]
    mesh.smooth_flags = [False, False]
    # 共有頂点 0 と 2 でも loop ごとに UV が異なる。
    mesh.uv_layers = [
        UVLayerData(
            name="UVMap",
            coordinates=[
                (0.0, 0.0),
                (1.0, 0.0),
                (1.0, 1.0),
                (0.1, 0.2),
                (0.25, 0.75),
                (0.0, 1.0),
            ],
            active=True,
            active_render=True,
        )
    ]
    return mesh


def mesh_object(
    *,
    index: int,
    name: str,
    mesh_id: str,
    parent_id: str | None = None,
    material_id: str | None = None,
) -> ObjectData:
    return ObjectData(
        object_id=make_id("object", index),
        name=name,
        object_type="MESH",
        original_type="MESH",
        parent_id=parent_id,
        data_id=mesh_id,
        transform=TransformData(location=(float(index), 0.0, 0.0)),
        material_slots=[material_id] if material_id else [],
    )


def simple_material() -> MaterialData:
    return MaterialData(
        material_id=make_id("material", 0),
        name="Material",
        texture_references=[TextureReference(texture_id=make_id("texture", 0))],
    )


def simple_texture() -> TextureData:
    return TextureData(
        texture_id=make_id("texture", 0),
        name="Image",
        file_format="PNG",
        color_space="sRGB",
        width=4,
        height=4,
        source_type="GENERATED",
    )


def armature_hierarchy() -> tuple[ArmatureData, ObjectData]:
    armature = ArmatureData(
        armature_id=make_id("armature", 0),
        name="Armature",
        bones=[
            BoneData(bone_id=make_id("bone", 0), name="Root", head=(0.0, 0.0, 0.0), tail=(0.0, 1.0, 0.0)),
            BoneData(
                bone_id=make_id("bone", 1),
                name="Child",
                parent_id=make_id("bone", 0),
                head=(0.0, 1.0, 0.0),
                tail=(0.0, 2.0, 0.0),
                use_connect=True,
            ),
        ],
    )
    obj = ObjectData(
        object_id=make_id("object", 0),
        name="Armature",
        object_type="ARMATURE",
        original_type="ARMATURE",
        data_id=armature.armature_id,
    )
    return armature, obj


def weighted_mesh_scene() -> SceneData:
    mesh = triangle_mesh()
    material = MaterialData(material_id=make_id("material", 0), name="Material")
    obj = mesh_object(index=1, name="Body", mesh_id=mesh.mesh_id, material_id=material.material_id)
    obj.vertex_groups = [
        VertexGroupData(
            group_id=make_id("vgroup", 0),
            group_name="Root",
            bone_name="Root",
            weights=[
                WeightData(vertex_index=0, weight=0.25),
                WeightData(vertex_index=2, weight=0.75),
            ],
        )
    ]
    armature, armature_obj = armature_hierarchy()
    obj.parent_id = armature_obj.object_id
    return SceneData(
        metadata=Metadata(generator_version="0.0.1", blender_version="5.3.1"),
        objects=[armature_obj, obj],
        meshes=[mesh],
        materials=[material],
        armatures=[armature],
    )


def shapekey_mesh() -> MeshData:
    mesh = triangle_mesh()
    basis_id = make_id("shapekey", 0)
    mesh.shape_keys = [
        ShapeKeyData(
            shape_key_id=basis_id,
            name="Basis",
            relative_key_id=None,
            coordinates=list(mesh.vertices),
            value=0.0,
        ),
        ShapeKeyData(
            shape_key_id=make_id("shapekey", 1),
            name="Smile",
            relative_key_id=basis_id,
            coordinates=[(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.2, 0.0)],
            value=0.5,
            slider_min=0.0,
            slider_max=1.0,
        ),
    ]
    return mesh


def full_scene() -> SceneData:
    mesh = shapekey_mesh()
    mesh.material_indices = [0]
    mesh.smooth_flags = [True]
    mesh.uv_layers = [
        UVLayerData(
            name="UVMap",
            coordinates=[(0.0, 0.0), (1.0, 0.0), (0.5, 1.0)],
            active=True,
            active_render=True,
        )
    ]
    material = simple_material()
    texture = simple_texture()
    obj = mesh_object(index=0, name="Cube", mesh_id=mesh.mesh_id, material_id=material.material_id)
    obj.vertex_groups = [
        VertexGroupData(
            group_id=make_id("vgroup", 0),
            group_name="Root",
            bone_name="Root",
            weights=[WeightData(vertex_index=0, weight=1.0)],
        )
    ]
    scene = SceneData(
        metadata=Metadata(generator_version="0.0.1", blender_version="5.3.1"),
        objects=[obj],
        meshes=[mesh],
        materials=[material],
        textures=[texture],
        animations=[
            AnimationCurveData(
                action_id=make_id("action", 0),
                target_id=obj.object_id,
                data_path="location",
                array_index=0,
                keyframes=[KeyframeData(frame=1.0, value=0.0), KeyframeData(frame=10.0, value=1.25)],
            )
        ],
    )
    return scene
