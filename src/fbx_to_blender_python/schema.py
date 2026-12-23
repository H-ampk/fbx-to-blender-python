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

# 復元対象のシェーダーノード。Blender 5.3.1 で識別子の有効性を確認した。
SUPPORTED_SHADER_NODES: tuple[str, ...] = (
    "ShaderNodeBsdfPrincipled",
    "ShaderNodeOutputMaterial",
    "ShaderNodeTexImage",
    "ShaderNodeNormalMap",
    "ShaderNodeBump",
    "ShaderNodeUVMap",
    "ShaderNodeTexCoord",
    "ShaderNodeMapping",
    "ShaderNodeRGB",
    "ShaderNodeValue",
    "ShaderNodeMath",
    "ShaderNodeMix",
    "ShaderNodeValToRGB",
    "ShaderNodeSeparateColor",
    "ShaderNodeCombineColor",
    "ShaderNodeAttribute",
    "ShaderNodeVertexColor",
    "ShaderNodeMixRGB",
    "ShaderNodeSeparateXYZ",
    "ShaderNodeCombineXYZ",
    "ShaderNodeInvert",
    "ShaderNodeEmission",
    "ShaderNodeMixShader",
    "ShaderNodeAddShader",
    "ShaderNodeBsdfTransparent",
    "ShaderNodeBsdfDiffuse",
    "ShaderNodeVectorMath",
    "ShaderNodeGamma",
    "ShaderNodeHueSaturation",
    "ShaderNodeBrightContrast",
    "ShaderNodeClamp",
    "ShaderNodeMapRange",
    "ShaderNodeTangent",
    "ShaderNodeFresnel",
    "ShaderNodeLayerWeight",
    "ShaderNodeDisplacement",
    "NodeReroute",
    "NodeFrame",
)

IMAGE_SOURCE_TYPES = ("EXTERNAL_FILE", "FBX_EMBEDDED", "PACKED", "GENERATED", "MISSING", "UNSUPPORTED", "UNKNOWN")
IMAGE_STATUSES = ("AVAILABLE", "MISSING", "UNSUPPORTED", "FAILED")
PAYLOAD_ENCODINGS = ("ORIGINAL_BYTES", "PIXEL_F32LE")

ID_KINDS = (
    "object",
    "mesh",
    "material",
    "texture",
    "payload",
    "armature",
    "bone",
    "vgroup",
    "shapekey",
    "action",
    "bcol",
)

BONE_INHERIT_SCALE_MODES = ("FULL", "FIX_SHEAR", "ALIGNED", "AVERAGE", "NONE", "NONE_LEGACY")
ARMATURE_DISPLAY_TYPES = ("OCTAHEDRAL", "STICK", "BBONE", "ENVELOPE", "WIRE")
BONE_DISPLAY_TYPES = ("ARMATURE_DEFINED",) + ARMATURE_DISPLAY_TYPES
ARMATURE_POSE_POSITIONS = ("POSE", "REST")
# Blender 5.3.1 の parent_type。BONE_RELATIVE は旧 IR 互換のため受け付ける。
BONE_PARENT_TYPES = ("BONE", "BONE_RELATIVE")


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
class ArmatureModifierData:
    """Armature Modifier の設定。

    armature_object_id は対象アーマチュアオブジェクト、armature_id はそのデータブロック。
    show_viewport / show_render は元の値。ウェイト復元が完了するまで再構築時は一時的に無効化する。
    vertex_group_id は同じオブジェクトの VertexGroupData.group_id。
    """

    index: int = 0
    armature_object_id: str | None = None
    armature_id: str | None = None
    vertex_group: str = ""
    invert_vertex_group: bool = False
    use_vertex_groups: bool = True
    use_bone_envelopes: bool = False
    use_deform_preserve_volume: bool = False
    use_multi_modifier: bool = False
    show_viewport: bool = True
    show_render: bool = True
    show_in_editmode: bool = True
    show_on_cage: bool = False
    show_expanded: bool = True
    is_active: bool = False
    use_pin_to_last: bool = False
    use_apply_on_spline: bool = False
    vertex_group_id: str | None = None


@dataclass
class ModifierData:
    """モディファイアの要約。Armature Modifier は armature に詳細を持つ。"""

    name: str
    modifier_type: str
    properties: dict[str, Any] = field(default_factory=dict)
    unsupported: dict[str, Any] = field(default_factory=dict)
    armature: ArmatureModifierData | None = None


@dataclass
class BoneParentReference:
    """ボーンへの親子付け。

    Blender 5.3.1 の parent_type は BONE。head_tail_factor は
    Object.parent_bone_head_tail_factor で、1.0 がボーンの Tail、0.0 が Head。
    旧 IR の BONE_RELATIVE は Head 基準の BONE として扱う。
    """

    parent_object_id: str
    parent_bone_id: str | None = None
    parent_type: str = "BONE"
    parent_bone_name: str = ""
    head_tail_factor: float = 1.0


@dataclass
class SkinningGroupReference:
    """頂点グループとボーンの対応。ウェイト値は VertexGroupData が持つ。

    group_id は同じオブジェクトの VertexGroupData.group_id。None は旧 IR。
    """

    index: int
    group_name: str
    bone_id: str | None = None
    bone_name: str | None = None
    lock_weight: bool = False
    group_id: str | None = None


@dataclass
class SkinningReference:
    """メッシュとアーマチュアのスキニング関連。"""

    armature_object_id: str | None = None
    armature_id: str | None = None
    modifier_name: str | None = None
    relation: str = "MODIFIER"
    vertex_groups: list[SkinningGroupReference] = field(default_factory=list)
    weights_extracted: bool = False


@dataclass
class PoseBoneData:
    """アーマチュアオブジェクトごとの Pose Bone。

    復元の基準は location / rotation_mode に対応する回転 / scale。
    matrix_basis と matrix は比較用。Constraint や Driver の評価結果は
    ローカル Transform へ焼き込まない。
    """

    bone_id: str
    location: Vec3 = (0.0, 0.0, 0.0)
    rotation_mode: str = "QUATERNION"
    rotation_euler: Vec3 = (0.0, 0.0, 0.0)
    rotation_quaternion: Vec4 = (1.0, 0.0, 0.0, 0.0)
    rotation_axis_angle: Vec4 = (0.0, 0.0, 1.0, 0.0)
    scale: Vec3 = (1.0, 1.0, 1.0)
    matrix_basis: Mat4 = IDENTITY_MATRIX_4X4
    matrix: Mat4 = IDENTITY_MATRIX_4X4
    lock_location: tuple[bool, bool, bool] = (False, False, False)
    lock_rotation: tuple[bool, bool, bool] = (False, False, False)
    lock_rotation_w: bool = False
    lock_rotations_4d: bool = False
    lock_scale: tuple[bool, bool, bool] = (False, False, False)
    ik: dict[str, Any] = field(default_factory=dict)
    bbone: dict[str, Any] = field(default_factory=dict)
    color: dict[str, Any] | None = None
    hide: bool = False
    custom_properties: dict[str, Any] = field(default_factory=dict)
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class WeightData:
    """1 頂点に対するウェイト。抽出時に正規化しない。

    所属グループは、このレコードを持つ VertexGroupData の group_id と index で決まる。
    明示的なウェイト 0 もレコードとして残す。
    """

    vertex_index: int
    weight: float


@dataclass
class VertexGroupData:
    """オブジェクト単位の頂点グループ。疎なウェイト配列を持つ。

    index は元のグループ順序。None はリスト順を使う旧 IR。
    lock_weight が None の場合はロックなしとして扱う。
    """

    group_id: str
    group_name: str
    bone_name: str | None = None
    weights: list[WeightData] = field(default_factory=list)
    index: int | None = None
    lock_weight: bool | None = None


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
    # オブジェクトのマテリアルスロット。DATA / OBJECT リンクと空スロットを保持する。
    # None は記録されていない旧 IR を表す。
    material_slot_bindings: list["MaterialSlotData"] | None = None
    # ボーンへの親子付け。None は通常の親子関係、または未記録の旧 IR。
    bone_parent: BoneParentReference | None = None
    # アーマチュアオブジェクトの Pose Bone。None は未抽出。
    pose_bones: list[PoseBoneData] | None = None
    # アーマチュアオブジェクト側の表示・Pose 設定。
    armature_object: dict[str, Any] | None = None
    # スキニング参照。
    skinning_references: list[SkinningReference] | None = None
    # アクティブな頂点グループの index。-1 は未選択。None は未記録の旧 IR。
    active_vertex_group: int | None = None


@dataclass
class MaterialSlotData:
    """マテリアルスロット。material_id が None の場合は空スロット。

    link は DATA / OBJECT。メッシュ側のスロットは常に DATA。
    """

    link: str = "DATA"
    material_id: str | None = None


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
    # メッシュデータ側のマテリアルスロット。None は記録されていない旧 IR を表す。
    material_slots: list[MaterialSlotData] | None = None
    # 頂点ごとの所属グループ index の格納順。None はグループ index の昇順。
    weight_membership_order: list[list[int]] | None = None


@dataclass
class TextureReference:
    """マテリアルからテクスチャへの参照。"""

    texture_id: str
    role: str = "BASE_COLOR"


@dataclass
class ShaderSocketData:
    """シェーダーノードのソケット。

    identifier は Blender のソケット識別子。利用できない場合は None。
    default_value は入力値、または RGB / Value ノードの出力値。
    is_linked は抽出時点で接続されていたかどうか。
    """

    index: int
    name: str
    identifier: str | None = None
    socket_type: str = ""
    default_value: Any = None
    has_value: bool = False
    is_linked: bool = False
    enabled: bool = True
    hide: bool = False


@dataclass
class ShaderNodeData:
    """シェーダーノード。supported=False のノードは記録のみで復元しない。"""

    node_id: str
    node_type: str
    name: str
    label: str = ""
    location: Vec2 = (0.0, 0.0)
    supported: bool = True
    inputs: list[ShaderSocketData] = field(default_factory=list)
    outputs: list[ShaderSocketData] = field(default_factory=list)
    properties: dict[str, Any] = field(default_factory=dict)
    texture_id: str | None = None
    parent_node_id: str | None = None
    width: float | None = None
    hide: bool = False
    mute: bool = False
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class ShaderLinkData:
    """ノード間の接続。ソケットは識別子を優先し、名前と番号を代替に使う。"""

    from_node_id: str
    to_node_id: str
    from_socket_identifier: str | None = None
    to_socket_identifier: str | None = None
    from_socket_name: str = ""
    to_socket_name: str = ""
    from_socket_index: int | None = None
    to_socket_index: int | None = None
    from_socket_type: str = ""
    to_socket_type: str = ""
    is_muted: bool = False
    is_valid: bool = True


@dataclass
class MaterialData:
    """マテリアル。nodes が None の場合はノードグラフ未抽出の旧 IR。"""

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
    viewport_color: Vec4 | None = None
    viewport_metallic: float | None = None
    viewport_roughness: float | None = None
    nodes_enabled: bool | None = None
    use_backface_culling: bool | None = None
    render_settings: dict[str, Any] | None = None
    nodes: list[ShaderNodeData] | None = None
    links: list[ShaderLinkData] | None = None
    active_output_node_id: str | None = None


@dataclass
class ImagePayloadData:
    """共有可能な画像バイト列。SHA-256 で重複を検出する。

    encoding は ORIGINAL_BYTES または PIXEL_F32LE。
    """

    payload_id: str
    sha256: str
    data: str
    size_bytes: int
    encoding: str = "ORIGINAL_BYTES"
    file_format: str | None = None


@dataclass
class TextureData:
    """Blender の画像データブロック。画像本体は payload_id で参照する。"""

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
    alpha_mode: str | None = None
    channels: int | None = None
    bit_depth: int | None = None
    is_float: bool | None = None
    payload_id: str | None = None
    status: str | None = None
    color_space_interop: str | None = None
    generated: dict[str, Any] | None = None
    use_fake_user: bool | None = None


@dataclass
class BoneData:
    """レストポーズ上のボーン。

    head / tail / matrix_local はアーマチュア空間のレスト状態。
    アーマチュアオブジェクトの Transform は含めない。
    parent_id は同じアーマチュア内の bone_id。
    None の補助設定は未記録の旧 IR を表し、再構築時は Blender の初期値を使う。
    """

    bone_id: str
    name: str
    parent_id: str | None = None
    head: Vec3 = (0.0, 0.0, 0.0)
    tail: Vec3 = (0.0, 1.0, 0.0)
    roll: float = 0.0
    matrix_local: Mat4 = IDENTITY_MATRIX_4X4
    use_connect: bool = False
    use_deform: bool = True
    length: float | None = None
    use_inherit_rotation: bool | None = None
    inherit_scale: str | None = None
    use_local_location: bool | None = None
    head_radius: float | None = None
    tail_radius: float | None = None
    envelope_distance: float | None = None
    envelope_weight: float | None = None
    settings: dict[str, Any] | None = None
    bbone: dict[str, Any] | None = None
    color: dict[str, Any] | None = None
    custom_properties: dict[str, Any] = field(default_factory=dict)
    unsupported: dict[str, Any] = field(default_factory=dict)


@dataclass
class BoneCollectionData:
    """Bone Collection。bone_ids は所属ボーンの bone_id。"""

    collection_id: str
    name: str
    parent_id: str | None = None
    index: int = 0
    child_number: int = 0
    bone_ids: list[str] = field(default_factory=list)
    is_visible: bool = True
    is_solo: bool = False
    is_expanded: bool = True


@dataclass
class ArmatureData:
    """アーマチュア実体。オブジェクトの data_id から参照する。

    extracted が True ならボーン詳細を抽出済み。None は旧 IR。
    object_ids はこのデータブロックを使うアーマチュアオブジェクト。
    """

    armature_id: str
    name: str
    bones: list[BoneData] = field(default_factory=list)
    unsupported: dict[str, Any] = field(default_factory=dict)
    extracted: bool | None = None
    object_ids: list[str] = field(default_factory=list)
    display_type: str | None = None
    show_names: bool | None = None
    pose_position: str | None = None
    settings: dict[str, Any] | None = None
    collections: list[BoneCollectionData] | None = None
    active_collection_id: str | None = None
    custom_properties: dict[str, Any] = field(default_factory=dict)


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
    image_payloads: list[ImagePayloadData] = field(default_factory=list)


def empty_scene(*, generator_version: str = "") -> SceneData:
    """空シーン。単体テストと初期化の基準にする。"""
    return SceneData(metadata=Metadata(generator_version=generator_version))
