"""Blender API に依存しない中間データ構造（IR）。

抽出処理とコード生成処理の境界として使う。詳細は
docs/intermediate_representation.md を参照する。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

SCHEMA_VERSION = "1.0.0"

ObjectCategory = Literal["MESH", "ARMATURE", "EMPTY", "CAMERA", "LIGHT", "OTHER"]
SUPPORTED_OBJECT_CATEGORIES: tuple[ObjectCategory, ...] = (
    "MESH",
    "ARMATURE",
    "EMPTY",
    "CAMERA",
    "LIGHT",
    "OTHER",
)

Vec2 = tuple[float, float]
Vec3 = tuple[float, float, float]
Vec4 = tuple[float, float, float, float]
Mat4 = tuple[Vec4, Vec4, Vec4, Vec4]

IDENTITY_MATRIX_4X4: Mat4 = (
    (1.0, 0.0, 0.0, 0.0),
    (0.0, 1.0, 0.0, 0.0),
    (0.0, 0.0, 1.0, 0.0),
    (0.0, 0.0, 0.0, 1.0),
)

ID_KINDS = (
    "object",
    "mesh",
    "material",
    "texture",
    "armature",
    "bone",
    "vgroup",
    "shapekey",
    "action",
)


def make_id(kind: str, index: int) -> str:
    """決定的な内部識別子を作る。

    抽出側は、同一入力に対して同じ順序でエンティティを並べたあと、
    この関数で 0 始まりの連番を振る。オブジェクト名は識別子に使わない。
    """
    if kind not in ID_KINDS:
        raise ValueError(f"未知の識別子種別です: {kind}")
    if index < 0:
        raise ValueError(f"識別子の連番は 0 以上である必要があります: {index}")
    return f"{kind}-{index:04d}"


def identity_matrix() -> Mat4:
    return IDENTITY_MATRIX_4X4


@dataclass
class Metadata:
    """シーン全体の来歴。個人環境の絶対パスは持たない。"""

    schema_version: str = SCHEMA_VERSION
    generator_version: str = ""
    blender_version: str | None = None
    source_format: str = "FBX"
    coordinate_system: str = "RIGHT_HANDED_Z_UP"
    unit_system: str = "METERS"
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Diagnostic:
    """抽出時や検証時に残す診断。データを自動修正しない。"""

    severity: str
    code: str
    message: str
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class TransformData:
    """オブジェクトの変換。

    再構築時の基準は location / rotation_mode に対応する回転 / scale と
    matrix_parent_inverse。行列は検証用スナップショットとして保持する。
    """

    location: Vec3 = (0.0, 0.0, 0.0)
    rotation_mode: str = "XYZ"
    rotation_euler: Vec3 = (0.0, 0.0, 0.0)
    rotation_quaternion: Vec4 = (1.0, 0.0, 0.0, 0.0)
    rotation_axis_angle: Vec4 = (0.0, 0.0, 1.0, 0.0)
    scale: Vec3 = (1.0, 1.0, 1.0)
    matrix_local: Mat4 = IDENTITY_MATRIX_4X4
    matrix_world: Mat4 = IDENTITY_MATRIX_4X4
    matrix_parent_inverse: Mat4 = IDENTITY_MATRIX_4X4


@dataclass
class ModifierData:
    """モディファイアの要約。詳細プロパティは後続 Issue で拡張する。"""

    name: str
    modifier_type: str
    properties: dict[str, Any] = field(default_factory=dict)
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class WeightData:
    """1 頂点に対するウェイト。抽出時に正規化しない。"""

    vertex_index: int
    weight: float


@dataclass
class VertexGroupData:
    """オブジェクト単位の頂点グループ。疎なウェイト配列を持つ。"""

    group_id: str
    group_name: str
    bone_name: str | None = None
    weights: list[WeightData] = field(default_factory=list)


@dataclass
class ObjectData:
    """シーン上のオブジェクト。メッシュ実体とは分離する。"""

    object_id: str
    name: str
    object_type: str
    original_type: str = ""
    parent_id: str | None = None
    data_id: str | None = None
    transform: TransformData = field(default_factory=TransformData)
    material_slots: list[str] = field(default_factory=list)
    vertex_groups: list[VertexGroupData] = field(default_factory=list)
    modifiers: list[ModifierData] = field(default_factory=list)
    custom_properties: dict[str, Any] = field(default_factory=dict)
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class UVLayerData:
    """UV は面コーナー（loop）単位。シームで頂点 UV が割れても失わない。"""

    name: str
    coordinates: list[Vec2] = field(default_factory=list)
    active: bool = False
    active_render: bool = False


@dataclass
class NormalData:
    """法線。domain は VERTEX / LOOP / FACE。ベクトルはメッシュのローカル空間。

    custom は明示的なカスタム法線かどうか。
    True はカスタム法線、False は Blender が計算した法線のスナップショット、
    None は区別が記録されていない旧 IR を表す。
    encoded_custom_normals は Blender の custom_normal 属性（INT16_2D）の生値。
    """

    domain: str
    vectors: list[Vec3] = field(default_factory=list)
    custom: bool | None = None
    encoded_custom_normals: list[tuple[int, int]] | None = None


@dataclass
class ColorAttributeData:
    """頂点カラー。domain は POINT / CORNER。

    colors は Blender の `color` と同じリニア色空間の RGBA。
    """

    name: str
    domain: str = "POINT"
    data_type: str = "FLOAT_COLOR"
    colors: list[Vec4] = field(default_factory=list)
    active: bool = False
    active_render: bool = False


@dataclass
class ShapeKeyData:
    """シェイプキー。coordinates はメッシュ頂点数と同じ絶対座標。"""

    shape_key_id: str
    name: str
    relative_key_id: str | None = None
    coordinates: list[Vec3] = field(default_factory=list)
    value: float = 0.0
    slider_min: float = 0.0
    slider_max: float = 1.0
    vertex_group: str | None = None
    relative: bool = True
    interpolation: str = "KEY_LINEAR"
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class MeshData:
    """共有可能なメッシュ実体。頂点・辺・面の順序を保持する。"""

    mesh_id: str
    name: str
    vertices: list[Vec3] = field(default_factory=list)
    edges: list[tuple[int, int]] = field(default_factory=list)
    faces: list[list[int]] = field(default_factory=list)
    material_indices: list[int] = field(default_factory=list)
    smooth_flags: list[bool] = field(default_factory=list)
    uv_layers: list[UVLayerData] = field(default_factory=list)
    normals: NormalData | None = None
    color_attributes: list[ColorAttributeData] = field(default_factory=list)
    shape_keys: list[ShapeKeyData] = field(default_factory=list)
    unsupported: dict[str, Any] = field(default_factory=dict)
    # シャープエッジと明示的な UV シーム。辺の頂点ペアで保持する。
    # None は記録されていない旧 IR を表す。
    sharp_edges: list[tuple[int, int]] | None = None
    seam_edges: list[tuple[int, int]] | None = None


@dataclass
class TextureReference:
    """マテリアルからテクスチャへの参照。"""

    texture_id: str
    role: str = "BASE_COLOR"


@dataclass
class MaterialData:
    """Principled 相当の要約。ノードグラフの完全再現は保証しない。"""

    material_id: str
    name: str
    base_color: Vec4 = (0.8, 0.8, 0.8, 1.0)
    metallic: float = 0.0
    roughness: float = 0.5
    alpha: float = 1.0
    emission: Vec3 = (0.0, 0.0, 0.0)
    texture_references: list[TextureReference] = field(default_factory=list)
    node_tree: dict[str, Any] | None = None
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class TextureData:
    """テクスチャのメタデータ。画像本体の抽出と埋め込みは後続 Issue。"""

    texture_id: str
    name: str
    file_format: str | None = None
    color_space: str | None = None
    width: int | None = None
    height: int | None = None
    source_type: str = "UNKNOWN"
    embedded_data: str | None = None
    relative_path: str | None = None
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class BoneData:
    """レストポーズ上のボーン。"""

    bone_id: str
    name: str
    parent_id: str | None = None
    head: Vec3 = (0.0, 0.0, 0.0)
    tail: Vec3 = (0.0, 1.0, 0.0)
    roll: float = 0.0
    matrix_local: Mat4 = IDENTITY_MATRIX_4X4
    use_connect: bool = False
    use_deform: bool = True


@dataclass
class ArmatureData:
    """アーマチュア実体。オブジェクトの data_id から参照する。"""

    armature_id: str
    name: str
    bones: list[BoneData] = field(default_factory=list)
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class KeyframeData:
    """1 キーフレーム。ハンドルなど詳細はアニメーション Issue で拡張する。"""

    frame: float
    value: float
    interpolation: str | None = None
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class AnimationCurveData:
    """将来のアニメーション復元用プレースホルダ。"""

    action_id: str
    target_id: str
    data_path: str
    array_index: int = 0
    keyframes: list[KeyframeData] = field(default_factory=list)
    interpolation: str = "BEZIER"
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class SceneData:
    """シーン全体の中間表現。"""

    metadata: Metadata = field(default_factory=Metadata)
    objects: list[ObjectData] = field(default_factory=list)
    meshes: list[MeshData] = field(default_factory=list)
    materials: list[MaterialData] = field(default_factory=list)
    textures: list[TextureData] = field(default_factory=list)
    armatures: list[ArmatureData] = field(default_factory=list)
    animations: list[AnimationCurveData] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    unsupported: dict[str, Any] = field(default_factory=dict)


def empty_scene(*, generator_version: str = "") -> SceneData:
    """空シーン。単体テストと初期化の基準にする。"""
    return SceneData(metadata=Metadata(generator_version=generator_version))
