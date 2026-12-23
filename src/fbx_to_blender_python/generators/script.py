"""自己完結型の Blender Python スクリプト組み立て。bpy には依存しない。"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from fbx_to_blender_python.armature_validator import armature_restorable
from fbx_to_blender_python.generators.armature import ArmatureCodeGenerator, scene_has_armatures
from fbx_to_blender_python.generators.color_attribute import (
    ColorAttributeCodeGenerator,
    color_attribute_supported,
)
from fbx_to_blender_python.generators.helpers import (
    INDENT,
    GenerationError,
    py_str,
    validate_python_source,
)
from fbx_to_blender_python.generators.hierarchy import (
    ARMATURE,
    HIERARCHY_RUNTIME,
    SKIPPED,
    bone_parent_target,
    SUBSTITUTE,
    SUPPORTED_PARENT_TYPES,
    HierarchyCodeGenerator,
    ObjectPlan,
    parent_type_info,
    parent_type_recorded,
    plan_objects,
)
from fbx_to_blender_python.generators.material import MATERIAL_IMPORTS, MaterialCodeGenerator, materials_restorable
from fbx_to_blender_python.generators.mesh import MeshCodeGenerator, mesh_function_name
from fbx_to_blender_python.generators.normal import NormalCodeGenerator
from fbx_to_blender_python.generators.surface import SURFACE_RUNTIME
from fbx_to_blender_python.generators.uv import UVCodeGenerator
from fbx_to_blender_python.generators.object import OBJECT_RUNTIME, ObjectCodeGenerator, is_mesh_object
from fbx_to_blender_python.generators.transform import (
    SUPPORTED_ROTATION_MODES,
    TRANSFORM_RUNTIME,
    TransformCodeGenerator,
)
from fbx_to_blender_python.schema import IDENTITY_MATRIX_4X4, MeshData, ObjectData, SceneData, TransformData
from fbx_to_blender_python.serialization import SerializationError, scene_from_json
from fbx_to_blender_python.generators.weight import WeightCodeGenerator, scene_has_weights
from fbx_to_blender_python.validator import MAX_UV_LAYERS, validate_scene
from fbx_to_blender_python.weight_validator import shared_mesh_owner, weights_payload, weights_restorable

DEFAULT_COLLECTION_NAME = "ReconstructedModel"
_TRANSFORM_EPSILON = 1e-6


@dataclass(frozen=True)
class ScriptDiagnostic:
    """生成コードへ埋め込む診断。"""

    severity: str
    code: str
    message: str
    target_id: str | None = None


def _close(left: float, right: float) -> bool:
    return abs(float(left) - float(right)) <= _TRANSFORM_EPSILON


def _matrix_is_identity(matrix) -> bool:
    return all(
        _close(matrix[row][col], IDENTITY_MATRIX_4X4[row][col])
        for row in range(4)
        for col in range(4)
    )


def transform_is_default(transform: TransformData) -> bool:
    """Blender の新規オブジェクトと同じ初期 Transform かどうか。IR は変更しない。"""
    if not all(_close(value, 0.0) for value in transform.location):
        return False
    if not all(_close(value, 1.0) for value in transform.scale):
        return False
    mode = transform.rotation_mode
    if mode == "QUATERNION":
        w, x, y, z = transform.rotation_quaternion
        if not (_close(abs(w), 1.0) and _close(x, 0.0) and _close(y, 0.0) and _close(z, 0.0)):
            return False
    elif mode == "AXIS_ANGLE":
        if not _close(transform.rotation_axis_angle[0], 0.0):
            return False
    else:
        if not all(_close(value, 0.0) for value in transform.rotation_euler):
            return False
    return (
        _matrix_is_identity(transform.matrix_local)
        and _matrix_is_identity(transform.matrix_world)
        and _matrix_is_identity(transform.matrix_parent_inverse)
    )


def _unsupported_present(unsupported: dict, key: str) -> bool:
    payload = unsupported.get(key)
    if isinstance(payload, dict):
        return bool(payload.get("present"))
    return bool(payload)


def _not_extracted(unsupported: dict, key: str) -> bool:
    """旧 IR などで未抽出のまま残っている情報が存在するか。"""
    payload = unsupported.get(key)
    if isinstance(payload, dict):
        return bool(payload.get("present")) and payload.get("status") != "EXTRACTED"
    return bool(payload)


def _mesh_deferred(mesh: MeshData) -> list[str]:
    deferred: list[str] = []
    if _not_extracted(mesh.unsupported, "uv_layers"):
        deferred.append("UV")
    if mesh.material_slots is None and (mesh.material_indices or _unsupported_present(mesh.unsupported, "materials")):
        deferred.append("マテリアル")
    if _not_extracted(mesh.unsupported, "custom_normals"):
        deferred.append("カスタム法線")
    if _not_extracted(mesh.unsupported, "color_attributes"):
        deferred.append("頂点カラー")
    if mesh.shape_keys or _unsupported_present(mesh.unsupported, "shape_keys"):
        deferred.append("シェイプキー")
    return deferred


def _surface_diagnostics(mesh: MeshData) -> tuple[list[ScriptDiagnostic], bool]:
    """表面情報のうち、部分的にしか復元できないものを診断する。"""
    diagnostics: list[ScriptDiagnostic] = []
    partial = False
    if len(mesh.uv_layers) > MAX_UV_LAYERS:
        partial = True
        diagnostics.append(
            ScriptDiagnostic(
                "WARNING",
                "UV_LAYER_NOT_RESTORED",
                f"メッシュ {mesh.name!r} の UV レイヤーは {len(mesh.uv_layers)} 件あり、"
                f"Blender の上限 {MAX_UV_LAYERS} 件を超える分は復元できません。",
                mesh.mesh_id,
            )
        )
    normals = mesh.normals
    if normals is not None:
        if normals.custom is None:
            diagnostics.append(
                ScriptDiagnostic(
                    "INFO",
                    "NORMALS_CUSTOM_FLAG_UNKNOWN",
                    f"メッシュ {mesh.name!r} の法線はカスタム法線かどうか記録されていないため、"
                    "Blender が計算する法線を使います。カスタム法線としては設定しません。",
                    mesh.mesh_id,
                )
            )
        elif normals.custom is True:
            if normals.domain not in {"VERTEX", "LOOP", "FACE"}:
                partial = True
                diagnostics.append(
                    ScriptDiagnostic(
                        "WARNING",
                        "CUSTOM_NORMALS_NOT_RESTORED",
                        f"メッシュ {mesh.name!r} のカスタム法線 domain {normals.domain} は未対応です。",
                        mesh.mesh_id,
                    )
                )
            elif normals.encoded_custom_normals is not None and mesh.sharp_edges is None:
                partial = True
                diagnostics.append(
                    ScriptDiagnostic(
                        "WARNING",
                        "CUSTOM_NORMALS_SHARP_EDGES_UNKNOWN",
                        f"メッシュ {mesh.name!r} のシャープエッジが記録されていないため、"
                        "カスタム法線の内部表現が正しく復号されない場合があります。",
                        mesh.mesh_id,
                    )
                )
            elif normals.encoded_custom_normals is None:
                diagnostics.append(
                    ScriptDiagnostic(
                        "INFO",
                        "CUSTOM_NORMALS_REENCODED",
                        f"メッシュ {mesh.name!r} のカスタム法線はベクトルから再符号化します。"
                        "Blender 内部の INT16_2D 表現により小さな誤差が生じる場合があります。",
                        mesh.mesh_id,
                    )
                )
    for attribute in mesh.color_attributes:
        if color_attribute_supported(attribute):
            continue
        partial = True
        if attribute.data_type not in {"FLOAT_COLOR", "BYTE_COLOR"}:
            code = "UNSUPPORTED_COLOR_TYPE"
            detail = f"データ型 {attribute.data_type}"
        else:
            code = "UNSUPPORTED_COLOR_DOMAIN"
            detail = f"ドメイン {attribute.domain}"
        diagnostics.append(
            ScriptDiagnostic(
                "WARNING",
                code,
                f"メッシュ {mesh.name!r} のカラー属性 {attribute.name!r} の{detail}は未対応のため復元しません。",
                mesh.mesh_id,
            )
        )
    return diagnostics, partial


_MATERIAL_EXTRACTION_CODES = {
    "MATERIAL_NODE_UNSUPPORTED",
    "MATERIAL_OBJECT_REFERENCE_OUTSIDE",
    "MATERIAL_ANIMATION_NOT_EXTRACTED",
    "MATERIAL_UV_MAP_NOT_FOUND",
    "MATERIAL_COLOR_ATTRIBUTE_NOT_FOUND",
    "TEXTURE_FILE_NOT_FOUND",
    "TEXTURE_SOURCE_UNSUPPORTED",
    "TEXTURE_EMBED_FAILED",
    "TEXTURE_PIXELS_FROM_BUFFER",
}


def _material_diagnostics(scene: SceneData) -> tuple[list[ScriptDiagnostic], bool]:
    """マテリアルと画像のうち、部分的にしか復元できないものを診断する。"""
    diagnostics: list[ScriptDiagnostic] = []
    partial = False
    seen: set[tuple[str, str]] = set()
    for item in scene.diagnostics:
        if item.code not in _MATERIAL_EXTRACTION_CODES:
            continue
        target = item.context.get("material_id") or item.context.get("texture_id")
        key = (item.code, item.message)
        if key in seen:
            continue
        seen.add(key)
        if item.code != "TEXTURE_PIXELS_FROM_BUFFER":
            partial = True
        diagnostics.append(ScriptDiagnostic(item.severity, item.code, item.message, str(target) if target else None))
    for material in scene.materials:
        if material.nodes is None:
            continue
        for node in material.nodes:
            if not node.supported and not any(
                entry.code == "MATERIAL_NODE_UNSUPPORTED" and entry.target_id == material.material_id
                for entry in diagnostics
            ):
                partial = True
                diagnostics.append(
                    ScriptDiagnostic(
                        "WARNING",
                        "MATERIAL_NODE_UNSUPPORTED",
                        f"マテリアル {material.name!r} のノード {node.name!r} ({node.node_type}) は未対応です。",
                        material.material_id,
                    )
                )
    if partial:
        diagnostics.append(
            ScriptDiagnostic(
                "WARNING",
                "MATERIAL_PARTIAL_RECONSTRUCTION",
                "未対応ノード、欠損画像、または未対応の画像ソースがあるため、マテリアルは完全には復元されません。",
            )
        )
    return diagnostics, partial


_WEIGHT_EXTRACTION_CODES = {
    "VERTEX_GROUP_RESTORE_FAILED",
    "VERTEX_GROUP_REFERENCE_INVALID",
    "VERTEX_WEIGHT_RESTORE_FAILED",
    "VERTEX_WEIGHT_OUT_OF_RANGE",
    "VERTEX_WEIGHT_DUPLICATE",
    "VERTEX_WEIGHT_SHARED_MESH_CONFLICT",
    "CUSTOM_PROPERTY_UNSUPPORTED",
    "UNSUPPORTED_MODIFIER_AFFECTS_SKINNING",
}


def _mesh_weights_available(scene: SceneData, obj: ObjectData) -> bool:
    """オブジェクト自身、または同じメッシュの代表オブジェクトのウェイトが復元可能か。"""
    if weights_restorable(obj):
        return True
    if weights_payload(obj).get("complete") is False:
        return False
    users = [item for item in scene.objects if item.object_type == "MESH" and item.data_id == obj.data_id]
    return shared_mesh_owner(users) is not None


_ARMATURE_EXTRACTION_CODES = {
    "BONE_CONSTRAINT_UNSUPPORTED",
    "BONE_DRIVER_UNSUPPORTED",
    "BONE_CUSTOM_SHAPE_UNSUPPORTED",
    "BONE_CUSTOM_PROPERTY_UNSUPPORTED",
    "POSE_BONE_PARTIAL_RECONSTRUCTION",
    "ARMATURE_MODIFIER_NOT_RESTORED",
    "BONE_PARENTING_NOT_RESTORED",
    "ARMATURE_IN_EDIT_MODE",
}


def _armature_diagnostics(scene: SceneData, plans: dict[str, ObjectPlan]) -> list[ScriptDiagnostic]:
    diagnostics: list[ScriptDiagnostic] = []
    seen: set[tuple[str, str]] = set()
    for item in scene.diagnostics:
        if item.code not in _ARMATURE_EXTRACTION_CODES:
            continue
        key = (item.code, item.message)
        if key in seen:
            continue
        seen.add(key)
        target = item.context.get("object_id") or item.context.get("armature_id")
        diagnostics.append(ScriptDiagnostic(item.severity, item.code, item.message, str(target) if target else None))
    for item in scene.diagnostics:
        if item.code not in _WEIGHT_EXTRACTION_CODES:
            continue
        key = (item.code, item.message)
        if key in seen:
            continue
        seen.add(key)
        target = item.context.get("object_id")
        diagnostics.append(ScriptDiagnostic(item.severity, item.code, item.message, str(target) if target else None))
    for obj in scene.objects:
        if not plans[obj.object_id].generated:
            continue
        modifiers = [modifier for modifier in obj.modifiers if modifier.armature is not None]
        if modifiers and not _mesh_weights_available(scene, obj):
            diagnostics.append(
                ScriptDiagnostic(
                    "WARNING",
                    "SKINNING_WEIGHTS_NOT_RESTORED",
                    f"オブジェクト {obj.name!r} の Armature Modifier は復元しますが、ウェイトは未復元です。"
                    "意図しない変形を避けるため、Modifier の評価を無効にします。",
                    obj.object_id,
                )
            )
        for modifier in modifiers:
            detail = modifier.armature
            if detail is not None and detail.armature_object_id is not None:
                target_plan = plans.get(detail.armature_object_id)
                if target_plan is None or target_plan.action != ARMATURE:
                    diagnostics.append(
                        ScriptDiagnostic(
                            "WARNING",
                            "ARMATURE_MODIFIER_NOT_RESTORED",
                            f"Armature Modifier {modifier.name!r} の対象アーマチュアは生成されません。",
                            obj.object_id,
                        )
                    )
    return diagnostics


def collect_diagnostics(scene: SceneData) -> list[ScriptDiagnostic]:
    """未復元の情報を診断として列挙する。IR は読み取るだけ。"""
    diagnostics: list[ScriptDiagnostic] = []
    plans = plan_objects(scene)
    generated_objects = [obj for obj in scene.objects if plans[obj.object_id].generated]
    partial = False

    for obj in scene.objects:
        plan = plans[obj.object_id]
        if plan.action == SKIPPED:
            partial = True
            continue
        if plan.action == SUBSTITUTE:
            partial = True
        if obj.transform.rotation_mode not in SUPPORTED_ROTATION_MODES:
            # 実行時にも restore_transforms が同じ診断を出すため、ここでは部分復元として扱う。
            partial = True
        if _unsupported_present(obj.unsupported, "delta_transform"):
            partial = True
            diagnostics.append(
                ScriptDiagnostic(
                    "WARNING",
                    "TRANSFORM_NOT_RESTORED",
                    f"オブジェクト {obj.name!r} の delta_location / delta_rotation / delta_scale は未復元です。"
                    "location、回転、scale、matrix_parent_inverse は復元します。",
                    obj.object_id,
                )
            )
        if obj.parent_id is None:
            continue
        parent_plan = plans[obj.parent_id]
        if not parent_plan.generated:
            # 実行時に restore_hierarchy が PARENT_NOT_RESTORED を出す。
            partial = True
        elif parent_plan.action == SUBSTITUTE:
            diagnostics.append(
                ScriptDiagnostic(
                    "WARNING",
                    "PARENT_SUBSTITUTED",
                    f"オブジェクト {obj.name!r} の親 {obj.parent_id} は元のタイプ {parent_plan.original_type} を"
                    f"EMPTY で代替しています。理由: {parent_plan.reason}",
                    obj.object_id,
                )
            )
        if not parent_type_recorded(obj) and obj.bone_parent is None:
            diagnostics.append(
                ScriptDiagnostic(
                    "INFO",
                    "PARENT_TYPE_UNKNOWN",
                    f"オブジェクト {obj.name!r} の親子関係形式は IR に記録されていないため、"
                    "通常のオブジェクト親子関係（OBJECT）として復元します。"
                    "ボーンペアレントなどの特殊な形式だったかどうかは判定できません。",
                    obj.object_id,
                )
            )
            continue
        parent_type, parent_bone = parent_type_info(obj)
        if obj.bone_parent is not None:
            parent_type = obj.bone_parent.parent_type
            parent_bone = obj.bone_parent.parent_bone_name
        if parent_type in {"BONE", "BONE_RELATIVE"} and parent_plan.action == ARMATURE:
            if bone_parent_target(scene, obj) is None:
                partial = True
                diagnostics.append(
                    ScriptDiagnostic(
                        "WARNING",
                        "BONE_PARENTING_NOT_RESTORED",
                        f"オブジェクト {obj.name!r} の親ボーン {parent_bone!r} が見つからないため、"
                        "通常のオブジェクト親子関係として復元します。",
                        obj.object_id,
                    )
                )
            continue
        if parent_type not in SUPPORTED_PARENT_TYPES:
            partial = True
            bone = f"（ボーン {parent_bone!r}）" if parent_bone else ""
            diagnostics.append(
                ScriptDiagnostic(
                    "WARNING",
                    "UNSUPPORTED_PARENT_TYPE",
                    f"オブジェクト {obj.name!r} の親子関係形式 {parent_type}{bone} は未対応です。"
                    "通常のオブジェクト親子関係としてのみ復元します。",
                    obj.object_id,
                )
            )
    surface: list[ScriptDiagnostic] = []
    for mesh in scene.meshes:
        items, mesh_partial = _surface_diagnostics(mesh)
        surface.extend(items)
        partial = partial or mesh_partial
        for key in ("uv_layers", "custom_normals", "color_attributes"):
            if _not_extracted(mesh.unsupported, key):
                partial = True
    for item in scene.diagnostics:
        if item.code in {"UV_PIN_NOT_EXTRACTED", "CUSTOM_NORMAL_ENCODING_UNAVAILABLE"}:
            partial = partial or item.code == "UV_PIN_NOT_EXTRACTED"
            target = item.context.get("mesh_id")
            surface.append(
                ScriptDiagnostic(item.severity, item.code, item.message, str(target) if target else None)
            )
    material_items, material_partial = _material_diagnostics(scene)
    surface.extend(material_items)
    partial = partial or material_partial
    armature_items = _armature_diagnostics(scene, plans)
    if any(item.severity in {"WARNING", "ERROR"} for item in armature_items):
        partial = True
    if partial:
        diagnostics.insert(
            0,
            ScriptDiagnostic(
                "WARNING",
                "PARTIAL_SCENE_RECONSTRUCTION",
                "未対応オブジェクト、代替オブジェクト、未対応の Transform / 親子関係、"
                "または復元できない表面情報があるため、この結果は完全なシーン再現ではありません。",
            ),
        )
    diagnostics.extend(surface)

    for mesh in scene.meshes:
        deferred = _mesh_deferred(mesh)
        if deferred:
            diagnostics.append(
                ScriptDiagnostic(
                    "WARNING",
                    "MESH_DATA_NOT_RESTORED",
                    f"メッシュ {mesh.name!r} の次の情報は未復元です: {', '.join(deferred)}",
                    mesh.mesh_id,
                )
            )
    for obj in generated_objects:
        deferred = []
        if obj.material_slot_bindings is None and (obj.material_slots or _unsupported_present(obj.unsupported, "materials")):
            deferred.append("マテリアルスロット")
        if not _mesh_weights_available(scene, obj) and (obj.vertex_groups or _unsupported_present(obj.unsupported, "weights")):
            deferred.append("頂点グループ")
        if any(modifier.armature is None for modifier in obj.modifiers):
            deferred.append("モディファイア")
        if _unsupported_present(obj.unsupported, "animation"):
            deferred.append("アニメーション")
        if _unsupported_present(obj.unsupported, "constraints"):
            deferred.append("コンストレイント")
        if _unsupported_present(obj.unsupported, "drivers"):
            deferred.append("ドライバ")
        if deferred:
            diagnostics.append(
                ScriptDiagnostic(
                    "WARNING",
                    "OBJECT_DATA_NOT_RESTORED",
                    f"オブジェクト {obj.name!r} の次の情報は未復元です: {', '.join(deferred)}",
                    obj.object_id,
                )
            )
    legacy_materials = [material for material in scene.materials if material.nodes is None]
    legacy_textures = [
        texture for texture in scene.textures
        if texture.status is None and texture.payload_id is None and texture.embedded_data is None
    ]
    if legacy_materials or legacy_textures:
        diagnostics.append(
            ScriptDiagnostic("WARNING", "MATERIALS_NOT_RESTORED", "マテリアルとテクスチャは未復元です。")
        )
    diagnostics.extend(armature_items)
    if any(not armature_restorable(armature) for armature in scene.armatures):
        diagnostics.append(
            ScriptDiagnostic("WARNING", "ARMATURES_NOT_RESTORED", "未抽出のアーマチュアは復元しません。")
        )
    if scene.animations:
        diagnostics.append(
            ScriptDiagnostic("WARNING", "ANIMATIONS_NOT_RESTORED", "アニメーションは未復元です。")
        )
    return diagnostics


def _diagnostic_literal(item: ScriptDiagnostic, level: int) -> list[str]:
    pad = INDENT * level
    inner = INDENT * (level + 1)
    target = "None" if item.target_id is None else py_str(item.target_id)
    return [
        f"{pad}{{",
        f"{inner}'severity': {py_str(item.severity)},",
        f"{inner}'code': {py_str(item.code)},",
        f"{inner}'message': {py_str(item.message)},",
        f"{inner}'target_id': {target},",
        f"{pad}}},",
    ]


_RUNTIME = '''
def _diagnose(diagnostics, severity, code, message, **context):
    item = {
        'severity': severity,
        'code': code,
        'message': message,
        'target_id': context.pop('object_id', None),
    }
    if context:
        item['context'] = context
    diagnostics.append(item)


def _verify_mesh(mesh, mesh_id, vertices, faces):
    if len(mesh.vertices) != len(vertices):
        raise RuntimeError(
            f"メッシュ {mesh_id} の頂点数が一致しません: "
            f"expected={len(vertices)} actual={len(mesh.vertices)}"
        )
    if len(mesh.polygons) != len(faces):
        raise RuntimeError(
            f"メッシュ {mesh_id} の面数が一致しません: "
            f"expected={len(faces)} actual={len(mesh.polygons)}"
        )


def _apply_smooth_flags(mesh, mesh_id, smooth_flags):
    if len(mesh.polygons) != len(smooth_flags):
        raise RuntimeError(
            f"メッシュ {mesh_id} のスムーズフラグ数が面数と一致しません: "
            f"polygons={len(mesh.polygons)} smooth_flags={len(smooth_flags)}"
        )
    for polygon, use_smooth in zip(mesh.polygons, smooth_flags):
        polygon.use_smooth = use_smooth


def _create_object(objects, meshes, collection, diagnostics, *, object_id, name, mesh_id):
    mesh = meshes[mesh_id]
    obj = bpy.data.objects.new(name, mesh)
    collection.objects.link(obj)
    obj['fbx_to_blender_object_id'] = object_id
    if obj.name != name:
        _diagnose(
            diagnostics,
            'INFO',
            'OBJECT_RENAMED',
            f"同名オブジェクトが既に存在するため、{name!r} は {obj.name!r} として生成しました。",
            object_id=object_id,
            requested_name=name,
            actual_name=obj.name,
        )
    objects[object_id] = obj
    return obj
'''


_EXTENSIONS = '''
def restore_materials(meshes, objects, diagnostics):
    """抽出済みマテリアルがない場合は何もしない。"""
    return None


def create_armatures(objects, collection, diagnostics):
    """アーマチュア生成の拡張ポイント。現在は何もしない。"""
    return None


def apply_weights(objects, diagnostics):
    """ウェイト設定の拡張ポイント。現在は何もしない。"""
    return None


def enable_armature_modifiers(objects, diagnostics):
    """ウェイト情報がない場合は Armature Modifier を無効のままにする。"""
    return None


def create_shape_keys(meshes, diagnostics):
    """シェイプキー生成の拡張ポイント。現在は何もしない。"""
    return None


def report_diagnostics(diagnostics):
    for item in diagnostics:
        target = item.get('target_id')
        suffix = f" [{target}]" if target else ""
        print(f"{item['severity'].lower()}: {item['code']}{suffix}: {item['message']}")
'''


_EXTENSIONS_WITHOUT_MATERIALS = _EXTENSIONS.replace(
    '''def restore_materials(meshes, objects, diagnostics):
    """抽出済みマテリアルがない場合は何もしない。"""
    return None


''',
    "",
)


class PythonScriptGenerator:
    """SceneData から、Blender 内で単独実行できる Python スクリプトを生成する。"""

    def __init__(
        self,
        *,
        collection_name: str = DEFAULT_COLLECTION_NAME,
        mesh_generator: MeshCodeGenerator | None = None,
        object_generator: ObjectCodeGenerator | None = None,
        hierarchy_generator: HierarchyCodeGenerator | None = None,
        transform_generator: TransformCodeGenerator | None = None,
        uv_generator: UVCodeGenerator | None = None,
        normal_generator: NormalCodeGenerator | None = None,
        color_generator: ColorAttributeCodeGenerator | None = None,
    ) -> None:
        if not isinstance(collection_name, str) or not collection_name:
            raise GenerationError("コレクション名は空でない文字列である必要があります。", code="INVALID_STRING")
        self.collection_name = collection_name
        self.mesh_generator = mesh_generator or MeshCodeGenerator()
        self.object_generator = object_generator or ObjectCodeGenerator()
        self.hierarchy_generator = hierarchy_generator or HierarchyCodeGenerator()
        self.transform_generator = transform_generator or TransformCodeGenerator()
        self.uv_generator = uv_generator or UVCodeGenerator()
        self.normal_generator = normal_generator or NormalCodeGenerator()
        self.color_generator = color_generator or ColorAttributeCodeGenerator()
        self.material_generator = MaterialCodeGenerator()
        self.armature_generator = ArmatureCodeGenerator()
        self.weight_generator = WeightCodeGenerator()

    def generate(self, scene: SceneData) -> str:
        """検証済み IR からスクリプト文字列を生成する。IR は変更しない。"""
        self._validate(scene)
        source = self._assemble(scene)
        validate_python_source(source)
        return source

    def write(self, scene: SceneData, output_path: str | os.PathLike[str]) -> Path:
        """スクリプトを UTF-8 で書き出す。生成に失敗した場合は既存ファイルを変えない。"""
        source = self.generate(scene)
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(source)
            os.replace(temp_name, path)
        except BaseException:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
        return path

    def generate_from_json(self, text: str) -> str:
        """IR JSON 文字列からスクリプトを生成する。"""
        return self.generate(load_scene_json(text))

    def generate_from_json_file(self, path: str | os.PathLike[str]) -> str:
        """IR JSON ファイルからスクリプトを生成する。"""
        return self.generate(load_scene_json_file(path))

    def _validate(self, scene: SceneData) -> None:
        if not isinstance(scene, SceneData):
            raise GenerationError("SceneData を指定してください。", code="INVALID_SCENE")
        result = validate_scene(scene)
        if not result.ok:
            details = [f"{issue.code}: {issue.message}" for issue in result.errors]
            raise GenerationError(
                "IR のバリデーションに失敗したため、コード生成を中止しました。",
                code="VALIDATION_FAILED",
                details=details,
            )

    def _assemble(self, scene: SceneData) -> str:
        plans: dict[str, ObjectPlan] = plan_objects(scene)
        diagnostics = collect_diagnostics(scene)
        referenced = {obj.data_id for obj in scene.objects if is_mesh_object(obj)}
        mesh_ids = {mesh.mesh_id for mesh in scene.meshes}
        for obj in scene.objects:
            if is_mesh_object(obj) and obj.data_id not in mesh_ids:
                raise GenerationError(
                    f"オブジェクト {obj.object_id!r} が存在しないメッシュ {obj.data_id!r} を参照しています。",
                    code="MISSING_MESH_REFERENCE",
                )

        parts: list[str] = [self._header(diagnostics)]
        restore_material_data = materials_restorable(scene)
        parts.append("import bpy\nfrom mathutils import Matrix\n")
        if restore_material_data:
            parts[-1] += MATERIAL_IMPORTS
        parts.append(f"COLLECTION_NAME = {py_str(self.collection_name)}\n")

        diag_lines = ["STATIC_DIAGNOSTICS = ["]
        for item in diagnostics:
            diag_lines.extend(_diagnostic_literal(item, 1))
        diag_lines.append("]")
        if not diagnostics:
            diag_lines = ["STATIC_DIAGNOSTICS = []"]
        parts.append("\n".join(diag_lines) + "\n")

        parts.append(_RUNTIME.lstrip("\n"))
        parts.append(OBJECT_RUNTIME.lstrip("\n"))
        parts.append(HIERARCHY_RUNTIME.lstrip("\n"))
        parts.append(TRANSFORM_RUNTIME.lstrip("\n"))
        parts.append(SURFACE_RUNTIME.lstrip("\n"))

        for index, mesh in enumerate(scene.meshes):
            parts.append(
                self.mesh_generator.generate_function(
                    mesh,
                    index,
                    keep_unused=mesh.mesh_id not in referenced,
                )
            )

        create_meshes = [
            "def create_meshes():",
            f"{INDENT}meshes = {{}}",
        ]
        for index in range(len(scene.meshes)):
            create_meshes.append(f"{INDENT}{mesh_function_name(index)}(meshes)")
        create_meshes.append(f"{INDENT}return meshes")
        parts.append("\n".join(create_meshes) + "\n")

        parts.append(self.uv_generator.generate(scene))
        parts.append(self.normal_generator.generate(scene))
        parts.append(self.color_generator.generate(scene))

        create_objects = [
            "def create_objects(meshes, collection=None, diagnostics=None):",
            f"{INDENT}if collection is None:",
            f"{INDENT}{INDENT}collection = create_collection()",
            f"{INDENT}if diagnostics is None:",
            f"{INDENT}{INDENT}diagnostics = []",
            f"{INDENT}objects = {{}}",
        ]
        object_blocks = []
        for obj in scene.objects:
            plan = plans[obj.object_id]
            if plan.action == ARMATURE:
                object_blocks.append(self.object_generator.generate(obj, armature=True))
            elif plan.action == SUBSTITUTE:
                object_blocks.append(self.object_generator.generate(obj, substitute=True, reason=plan.reason))
            else:
                object_blocks.append(self.object_generator.generate(obj))
        objects_text = "\n".join(create_objects) + "\n"
        if object_blocks:
            objects_text += "\n".join(block.rstrip("\n") for block in object_blocks) + "\n"
        objects_text += f"{INDENT}return objects\n"
        parts.append(objects_text)

        parts.append(
            "def create_collection():\n"
            f"{INDENT}# 既存コレクションは再利用せず、常に新しい専用コレクションを作る。\n"
            f"{INDENT}collection = bpy.data.collections.new(COLLECTION_NAME)\n"
            f"{INDENT}bpy.context.scene.collection.children.link(collection)\n"
            f"{INDENT}collection['fbx_to_blender_collection'] = True\n"
            f"{INDENT}return collection\n"
        )
        parts.append(self.hierarchy_generator.generate(scene, plans))
        parts.append(self.transform_generator.generate(scene, plans))
        parts.append(self.transform_generator.generate_verification(scene, plans))
        restore_armature_data = scene_has_armatures(scene)
        if restore_material_data:
            parts.append(self.material_generator.generate(scene))
            extensions = _EXTENSIONS_WITHOUT_MATERIALS
        else:
            extensions = _EXTENSIONS
        if restore_armature_data:
            extensions = extensions.replace(
                '''def create_armatures(objects, collection, diagnostics):
    """アーマチュア生成の拡張ポイント。現在は何もしない。"""
    return None


''',
                "",
            )
            parts.append(self.armature_generator.generate(scene, plans))
        restore_weight_data = scene_has_weights(scene)
        if restore_weight_data:
            extensions = extensions.replace(
                '''def apply_weights(objects, diagnostics):
    """ウェイト設定の拡張ポイント。現在は何もしない。"""
    return None


def enable_armature_modifiers(objects, diagnostics):
    """ウェイト情報がない場合は Armature Modifier を無効のままにする。"""
    return None


''',
                "",
            )
            parts.append(self.weight_generator.generate(scene, plans))
        parts.append(extensions.lstrip("\n"))
        armature_calls = ""
        if restore_armature_data:
            armature_calls = (
                f"{INDENT}# Pose Bone はボーン親子付けされたオブジェクトの評価より前に復元する。\n"
                f"{INDENT}restore_pose_bones(objects, diagnostics)\n"
            )
        armature_calls += (
            f"{INDENT}# 頂点グループ -> ウェイト -> Armature Modifier -> 評価の再有効化。\n"
            f"{INDENT}apply_weights(objects, diagnostics)\n"
        )
        if restore_armature_data:
            armature_calls += f"{INDENT}restore_armature_modifiers(objects, diagnostics)\n"
        armature_calls += f"{INDENT}enable_armature_modifiers(objects, diagnostics)\n"
        parts.append(
            "def main():\n"
            f"{INDENT}diagnostics = [dict(item) for item in STATIC_DIAGNOSTICS]\n"
            f"{INDENT}collection = create_collection()\n"
            f"{INDENT}meshes = create_meshes()\n"
            "\n"
            f"{INDENT}# 表面情報はメッシュデータブロック単位で復元する。\n"
            f"{INDENT}# カスタム法線はスムーズフラグとシャープエッジの後に設定する。\n"
            f"{INDENT}restore_uv_layers(meshes, diagnostics)\n"
            f"{INDENT}restore_normals(meshes, diagnostics)\n"
            f"{INDENT}restore_color_attributes(meshes, diagnostics)\n"
            "\n"
            f"{INDENT}objects = create_objects(meshes, collection, diagnostics)\n"
            "\n"
            f"{INDENT}# アーマチュア生成の拡張ポイント。親子関係の設定より前に置く。\n"
            f"{INDENT}create_armatures(objects, collection, diagnostics)\n"
            f"{INDENT}# 親子関係 -> matrix_parent_inverse -> ローカル Transform の順に復元する。\n"
            f"{INDENT}restore_hierarchy(objects, diagnostics)\n"
            f"{INDENT}restore_transforms(objects, diagnostics)\n"
            f"{armature_calls}"
            f"{INDENT}# 画像 -> マテリアル -> スロットの順に復元する。\n"
            f"{INDENT}restore_materials(meshes, objects, diagnostics)\n"
            f"{INDENT}# 後続 Issue の拡張ポイント。\n"
            f"{INDENT}create_shape_keys(meshes, diagnostics)\n"
            "\n"
            f"{INDENT}bpy.context.view_layer.update()\n"
            f"{INDENT}verify_transforms(objects, diagnostics)\n"
            "\n"
            f"{INDENT}report_diagnostics(diagnostics)\n"
            f"{INDENT}print(\n"
            f"{INDENT}{INDENT}f\"reconstructed: collection={{collection.name}} \"\n"
            f"{INDENT}{INDENT}f\"meshes={{len(meshes)}} objects={{len(objects)}}\"\n"
            f"{INDENT})\n"
            f"{INDENT}return objects\n"
        )
        parts.append('if __name__ == "__main__":\n' f"{INDENT}main()\n")
        return "\n\n\n".join(part.rstrip("\n") for part in parts) + "\n"

    def _header(self, diagnostics: list[ScriptDiagnostic]) -> str:
        lines = [
            "# -*- coding: utf-8 -*-",
            '"""Blender メッシュ再構築スクリプト。',
            "",
            "このスクリプトは bpy と mathutils だけを使い、Blender 内で単独実行できる。",
            "元の FBX ファイル、IR JSON、変換ツールは必要ない。",
            "",
            "既存のオブジェクト、マテリアル、ユーザー設定は削除・変更しない。",
            "生成したモデルは新しい専用コレクションへまとめる。",
            "",
            "このスクリプトに含まれるモデルデータには、元モデルの利用規約が引き続き適用される。",
            "変換ツール本体の MIT ライセンスは、このモデルデータには適用されない。",
            "",
            "復元範囲: メッシュ形状（頂点、辺、面）、スムーズシェーディング、UV レイヤー、UV シーム、",
            "シャープエッジ、カスタム法線、カラー属性、MESH / EMPTY オブジェクト、",
            "Transform（位置、回転、スケール、matrix_parent_inverse）、親子関係、",
            "マテリアル、対応するシェーダーノード、マテリアルスロット、埋め込みテクスチャ画像、",
            "アーマチュア、ボーンのレスト状態、ボーンコレクション、Pose Bone、ボーン親子付け、Armature Modifier、",
            "頂点グループ、スキニングウェイト。",
        ]
        if any(item.code == "PARTIAL_SCENE_RECONSTRUCTION" for item in diagnostics):
            lines.extend(
                [
                    "",
                    "注意: 未対応オブジェクト、代替オブジェクト、または未対応の Transform / 親子関係があります。",
                    "詳細は診断情報を確認してください。完全なシーン再現ではありません。",
                ]
            )
        lines.append('"""')
        return "\n".join(lines) + "\n"


def load_scene_json(text: str) -> SceneData:
    try:
        return scene_from_json(text)
    except SerializationError as exc:
        raise GenerationError(f"IR JSON を読み込めません: {exc}", code=exc.code) from exc


def load_scene_json_file(path: str | os.PathLike[str]) -> SceneData:
    file_path = Path(path)
    try:
        text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise GenerationError(f"IR JSON を開けません: {file_path}: {exc}", code="IR_NOT_READABLE") from exc
    except UnicodeDecodeError as exc:
        raise GenerationError(f"IR JSON が UTF-8 ではありません: {file_path}", code="IR_NOT_READABLE") from exc
    return load_scene_json(text)


def generate_script(scene: SceneData, **kwargs: object) -> str:
    """互換用の関数形式。"""
    collection_name = kwargs.get("collection_name", DEFAULT_COLLECTION_NAME)
    return PythonScriptGenerator(collection_name=str(collection_name)).generate(scene)


__all__ = [
    "DEFAULT_COLLECTION_NAME",
    "PythonScriptGenerator",
    "ScriptDiagnostic",
    "collect_diagnostics",
    "generate_script",
    "load_scene_json",
    "load_scene_json_file",
    "transform_is_default",
]
