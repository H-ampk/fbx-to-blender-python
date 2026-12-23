"""中間データの参照整合性検証と、将来のモデル比較の入口。

検証は元データを自動修正しない。エラーと警告を区別する。
元モデルと再構築モデルの比較は Issue M で実装する。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from fbx_to_blender_python.schema import (
    SCHEMA_VERSION,
    SUPPORTED_OBJECT_CATEGORIES,
    ArmatureData,
    MeshData,
    ObjectData,
    SceneData,
)


@dataclass
class ValidationIssue:
    """検証で見つかった 1 件の問題。"""

    severity: str
    code: str
    message: str
    context: dict[str, object] = field(default_factory=dict)


@dataclass
class ValidationResult:
    """検証結果。errors が空なら再構築可能な最低条件を満たす。"""

    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "ERROR"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "WARNING"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def add(
        self,
        severity: str,
        code: str,
        message: str,
        **context: object,
    ) -> None:
        self.issues.append(
            ValidationIssue(severity=severity, code=code, message=message, context=dict(context))
        )


def compare_scenes(*args: object, **kwargs: object) -> None:
    raise NotImplementedError("モデル比較は未実装です（Issue M）。")


def _finite(value: float) -> bool:
    return math.isfinite(value)


def _loop_count(mesh: MeshData) -> int:
    return sum(len(face) for face in mesh.faces)


def _collect_duplicate_ids(ids: list[str]) -> list[str]:
    seen: set[str] = set()
    duplicates: list[str] = []
    for item in ids:
        if item in seen and item not in duplicates:
            duplicates.append(item)
        seen.add(item)
    return duplicates


def _detect_cycles(parents: dict[str, str | None]) -> list[list[str]]:
    cycles: list[list[str]] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def walk(node: str, stack: list[str]) -> None:
        if node in visited:
            return
        if node in visiting:
            if node in stack:
                start = stack.index(node)
                cycles.append(stack[start:] + [node])
            return
        visiting.add(node)
        stack.append(node)
        parent = parents.get(node)
        if parent is not None and parent in parents:
            walk(parent, stack)
        stack.pop()
        visiting.remove(node)
        visited.add(node)

    for node in parents:
        walk(node, [])
    return cycles


MAX_UV_LAYERS = 8
SUPPORTED_COLOR_TYPES = ("FLOAT_COLOR", "BYTE_COLOR")
SUPPORTED_COLOR_DOMAINS = ("POINT", "CORNER")
NORMAL_DOMAINS = ("VERTEX", "LOOP", "FACE")
INT16_MIN = -32768
INT16_MAX = 32767


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_vector(
    result: ValidationResult,
    vector: object,
    size: int,
    *,
    dimension_code: str,
    finite_code: str,
    label: str,
    context: dict[str, object],
) -> None:
    try:
        length = len(vector)  # type: ignore[arg-type]
    except TypeError:
        length = -1
    if length != size:
        result.add("ERROR", dimension_code, f"{label} は {size} 成分である必要があります。", **context)
        return
    for component in vector:  # type: ignore[union-attr]
        if not _is_number(component) or not _finite(float(component)):
            result.add("ERROR", finite_code, f"{label} に非有限値または数値以外の値があります。", **context)
            return


def _check_names(result: ValidationResult, mesh: MeshData, names: list[str], code: str, label: str) -> None:
    for duplicate in _collect_duplicate_ids(names):
        result.add(
            "ERROR",
            code,
            f"メッシュ {mesh.mesh_id} の {label} 名が重複しています: {duplicate}",
            mesh_id=mesh.mesh_id,
            name=duplicate,
        )
    for name in names:
        if not isinstance(name, str) or not name:
            result.add(
                "ERROR",
                "INVALID_ATTRIBUTE_NAME",
                f"メッシュ {mesh.mesh_id} の {label} 名が空または文字列ではありません。",
                mesh_id=mesh.mesh_id,
            )


def _check_selection(
    result: ValidationResult,
    mesh: MeshData,
    flags: list[bool],
    code: str,
    label: str,
) -> None:
    count = sum(1 for flag in flags if flag)
    if count > 1:
        result.add(
            "ERROR",
            code,
            f"メッシュ {mesh.mesh_id} の {label} が複数指定されています。",
            mesh_id=mesh.mesh_id,
            count=count,
        )


def _check_edge_pairs(
    result: ValidationResult,
    mesh: MeshData,
    pairs: list[tuple[int, int]] | None,
    known: set[tuple[int, int]],
    code: str,
    label: str,
) -> None:
    if pairs is None:
        return
    vertex_count = len(mesh.vertices)
    for pair_index, pair in enumerate(pairs):
        if len(pair) != 2:
            result.add(
                "ERROR",
                code,
                f"メッシュ {mesh.mesh_id} の {label} {pair_index} は 2 頂点である必要があります。",
                mesh_id=mesh.mesh_id,
                pair_index=pair_index,
            )
            continue
        a, b = pair
        if any(isinstance(index, bool) or not isinstance(index, int) or index < 0 or index >= vertex_count for index in (a, b)):
            result.add(
                "ERROR",
                code,
                f"メッシュ {mesh.mesh_id} の {label} {pair_index} が不正な頂点を参照しています。",
                mesh_id=mesh.mesh_id,
                pair_index=pair_index,
            )
            continue
        key = (a, b) if a <= b else (b, a)
        if key not in known:
            result.add(
                "WARNING",
                code,
                f"メッシュ {mesh.mesh_id} の {label} {pair_index} に対応する辺がありません。",
                mesh_id=mesh.mesh_id,
                pair_index=pair_index,
            )


def _validate_surface(result: ValidationResult, mesh: MeshData) -> None:
    """UV、法線、カラー属性を検証する。値は修正しない。"""
    vertex_count = len(mesh.vertices)
    loop_count = _loop_count(mesh)

    _check_names(result, mesh, [layer.name for layer in mesh.uv_layers], "DUPLICATE_UV_LAYER_NAME", "UV レイヤー")
    if len(mesh.uv_layers) > MAX_UV_LAYERS:
        result.add(
            "WARNING",
            "UV_LAYER_LIMIT_EXCEEDED",
            f"メッシュ {mesh.mesh_id} の UV レイヤー数 {len(mesh.uv_layers)} は Blender の上限 {MAX_UV_LAYERS} を超えています。",
            mesh_id=mesh.mesh_id,
        )
    for layer in mesh.uv_layers:
        if len(layer.coordinates) != loop_count:
            result.add(
                "ERROR",
                "UV_LOOP_COUNT_MISMATCH",
                f"メッシュ {mesh.mesh_id} の UV レイヤー {layer.name} の座標数と面コーナー数が一致しません。",
                mesh_id=mesh.mesh_id,
                uv_layer=layer.name,
                expected=loop_count,
                actual=len(layer.coordinates),
            )
        for corner_index, coordinate in enumerate(layer.coordinates):
            _check_vector(
                result,
                coordinate,
                2,
                dimension_code="INVALID_UV_DIMENSION",
                finite_code="NON_FINITE_UV",
                label=f"メッシュ {mesh.mesh_id} の UV レイヤー {layer.name} のコーナー {corner_index}",
                context={"mesh_id": mesh.mesh_id, "uv_layer": layer.name, "corner_index": corner_index},
            )
    _check_selection(result, mesh, [layer.active for layer in mesh.uv_layers], "MULTIPLE_ACTIVE_UV_LAYERS", "アクティブ UV レイヤー")
    _check_selection(
        result,
        mesh,
        [layer.active_render for layer in mesh.uv_layers],
        "MULTIPLE_RENDER_UV_LAYERS",
        "レンダリング用 UV レイヤー",
    )

    known_edges: set[tuple[int, int]] = set()
    for edge in mesh.edges:
        if len(edge) == 2:
            a, b = edge
            known_edges.add((a, b) if a <= b else (b, a))
    for face in mesh.faces:
        for position in range(len(face)):
            a, b = face[position], face[(position + 1) % len(face)]
            known_edges.add((a, b) if a <= b else (b, a))
    _check_edge_pairs(result, mesh, mesh.sharp_edges, known_edges, "INVALID_SHARP_EDGE", "シャープエッジ")
    _check_edge_pairs(result, mesh, mesh.seam_edges, known_edges, "INVALID_SEAM_EDGE", "UV シーム")

    normals = mesh.normals
    if normals is not None:
        expected = {
            "VERTEX": vertex_count,
            "LOOP": loop_count,
            "FACE": len(mesh.faces),
        }.get(normals.domain)
        if expected is None:
            result.add(
                "WARNING",
                "UNKNOWN_NORMAL_DOMAIN",
                f"メッシュ {mesh.mesh_id} の法線 domain が未知です: {normals.domain}",
                mesh_id=mesh.mesh_id,
            )
        elif len(normals.vectors) != expected:
            result.add(
                "ERROR",
                "NORMAL_COUNT_MISMATCH",
                f"メッシュ {mesh.mesh_id} の法線数が domain {normals.domain} と一致しません。",
                mesh_id=mesh.mesh_id,
                expected=expected,
                actual=len(normals.vectors),
            )
        for normal_index, vector in enumerate(normals.vectors):
            _check_vector(
                result,
                vector,
                3,
                dimension_code="INVALID_NORMAL_DIMENSION",
                finite_code="NON_FINITE_NORMAL",
                label=f"メッシュ {mesh.mesh_id} の法線 {normal_index}",
                context={"mesh_id": mesh.mesh_id, "normal_index": normal_index},
            )
        if normals.custom is not None and not isinstance(normals.custom, bool):
            result.add(
                "ERROR",
                "INVALID_NORMAL_CUSTOM_FLAG",
                f"メッシュ {mesh.mesh_id} の法線 custom は真偽値である必要があります。",
                mesh_id=mesh.mesh_id,
            )
        encoded = normals.encoded_custom_normals
        if encoded is not None:
            if normals.custom is not True:
                result.add(
                    "ERROR",
                    "UNEXPECTED_CUSTOM_NORMAL_ENCODING",
                    f"メッシュ {mesh.mesh_id} はカスタム法線ではないのに、カスタム法線の内部表現を持っています。",
                    mesh_id=mesh.mesh_id,
                )
            if len(encoded) != loop_count:
                result.add(
                    "ERROR",
                    "CUSTOM_NORMAL_ENCODING_COUNT_MISMATCH",
                    f"メッシュ {mesh.mesh_id} のカスタム法線内部表現の数と面コーナー数が一致しません。",
                    mesh_id=mesh.mesh_id,
                    expected=loop_count,
                    actual=len(encoded),
                )
            for encoded_index, pair in enumerate(encoded):
                valid = len(pair) == 2 and all(
                    isinstance(value, int) and not isinstance(value, bool) and INT16_MIN <= value <= INT16_MAX
                    for value in pair
                )
                if not valid:
                    result.add(
                        "ERROR",
                        "INVALID_CUSTOM_NORMAL_ENCODING",
                        f"メッシュ {mesh.mesh_id} のカスタム法線内部表現 {encoded_index} が不正です。",
                        mesh_id=mesh.mesh_id,
                        encoded_index=encoded_index,
                    )
                    break
        if normals.custom is True and encoded is None:
            zero = [
                index
                for index, vector in enumerate(normals.vectors)
                if len(vector) == 3 and all(_is_number(c) and float(c) == 0.0 for c in vector)
            ]
            if zero:
                result.add(
                    "WARNING",
                    "ZERO_CUSTOM_NORMAL",
                    f"メッシュ {mesh.mesh_id} のカスタム法線に長さ 0 のベクトルがあります。"
                    "Blender は長さ 0 を自動計算の法線として扱います。",
                    mesh_id=mesh.mesh_id,
                    count=len(zero),
                )

    color_names = [attribute.name for attribute in mesh.color_attributes]
    _check_names(result, mesh, color_names, "DUPLICATE_COLOR_ATTRIBUTE_NAME", "カラー属性")
    uv_names = {layer.name for layer in mesh.uv_layers}
    for attribute in mesh.color_attributes:
        if attribute.name in uv_names:
            result.add(
                "WARNING",
                "ATTRIBUTE_NAME_CONFLICT",
                f"メッシュ {mesh.mesh_id} のカラー属性 {attribute.name} は UV レイヤーと同名です。"
                "Blender では名前が変更されます。",
                mesh_id=mesh.mesh_id,
                attribute=attribute.name,
            )
        if attribute.data_type not in SUPPORTED_COLOR_TYPES:
            result.add(
                "WARNING",
                "UNSUPPORTED_COLOR_TYPE",
                f"メッシュ {mesh.mesh_id} のカラー属性 {attribute.name} のデータ型 {attribute.data_type} は未対応です。",
                mesh_id=mesh.mesh_id,
                attribute=attribute.name,
                data_type=attribute.data_type,
            )
        expected = vertex_count if attribute.domain == "POINT" else loop_count
        if attribute.domain not in SUPPORTED_COLOR_DOMAINS:
            result.add(
                "WARNING",
                "UNKNOWN_COLOR_DOMAIN",
                f"メッシュ {mesh.mesh_id} のカラー属性 {attribute.name} の domain が未知です。",
                mesh_id=mesh.mesh_id,
                attribute=attribute.name,
                domain=attribute.domain,
            )
        elif len(attribute.colors) != expected:
            result.add(
                "ERROR",
                "COLOR_COUNT_MISMATCH",
                f"メッシュ {mesh.mesh_id} のカラー属性 {attribute.name} の要素数が一致しません。",
                mesh_id=mesh.mesh_id,
                attribute=attribute.name,
                expected=expected,
                actual=len(attribute.colors),
            )
        for color_index, color in enumerate(attribute.colors):
            _check_vector(
                result,
                color,
                4,
                dimension_code="INVALID_COLOR_DIMENSION",
                finite_code="NON_FINITE_COLOR",
                label=f"メッシュ {mesh.mesh_id} のカラー属性 {attribute.name} の要素 {color_index}",
                context={"mesh_id": mesh.mesh_id, "attribute": attribute.name, "color_index": color_index},
            )
    _check_selection(
        result,
        mesh,
        [attribute.active for attribute in mesh.color_attributes],
        "MULTIPLE_ACTIVE_COLOR_ATTRIBUTES",
        "アクティブカラー属性",
    )
    _check_selection(
        result,
        mesh,
        [attribute.active_render for attribute in mesh.color_attributes],
        "MULTIPLE_RENDER_COLOR_ATTRIBUTES",
        "レンダリング用カラー属性",
    )


def _validate_mesh_geometry(result: ValidationResult, mesh: MeshData) -> None:
    vertex_count = len(mesh.vertices)
    for vertex_index, vertex in enumerate(mesh.vertices):
        if not all(_finite(component) for component in vertex):
            result.add(
                "ERROR",
                "NON_FINITE_VERTEX",
                f"メッシュ {mesh.mesh_id} の頂点 {vertex_index} に非有限値があります。",
                mesh_id=mesh.mesh_id,
                vertex_index=vertex_index,
            )

    for edge_index, edge in enumerate(mesh.edges):
        for vertex_index in edge:
            if vertex_index < 0 or vertex_index >= vertex_count:
                result.add(
                    "ERROR",
                    "INVALID_VERTEX_INDEX",
                    f"メッシュ {mesh.mesh_id} の辺 {edge_index} が不正な頂点 {vertex_index} を参照しています。",
                    mesh_id=mesh.mesh_id,
                    edge_index=edge_index,
                    vertex_index=vertex_index,
                )

    for face_index, face in enumerate(mesh.faces):
        if len(face) < 3:
            result.add(
                "ERROR",
                "INVALID_FACE",
                f"メッシュ {mesh.mesh_id} の面 {face_index} の頂点数は 3 以上である必要があります。",
                mesh_id=mesh.mesh_id,
                face_index=face_index,
            )
        for vertex_index in face:
            if vertex_index < 0 or vertex_index >= vertex_count:
                result.add(
                    "ERROR",
                    "INVALID_VERTEX_INDEX",
                    f"メッシュ {mesh.mesh_id} の面 {face_index} が不正な頂点 {vertex_index} を参照しています。",
                    mesh_id=mesh.mesh_id,
                    face_index=face_index,
                    vertex_index=vertex_index,
                )

    if mesh.material_indices and len(mesh.material_indices) != len(mesh.faces):
        result.add(
            "ERROR",
            "MATERIAL_INDEX_COUNT_MISMATCH",
            f"メッシュ {mesh.mesh_id} のマテリアルインデックス数と面数が一致しません。",
            mesh_id=mesh.mesh_id,
        )
    for face_index, material_index in enumerate(mesh.material_indices):
        if material_index < 0:
            result.add(
                "ERROR",
                "INVALID_MATERIAL_INDEX",
                f"メッシュ {mesh.mesh_id} の面 {face_index} のマテリアルインデックスが不正です。",
                mesh_id=mesh.mesh_id,
                face_index=face_index,
                material_index=material_index,
            )

    if mesh.smooth_flags and len(mesh.smooth_flags) != len(mesh.faces):
        result.add(
            "ERROR",
            "SMOOTH_FLAG_COUNT_MISMATCH",
            f"メッシュ {mesh.mesh_id} のスムーズフラグ数と面数が一致しません。",
            mesh_id=mesh.mesh_id,
        )

    _validate_surface(result, mesh)

    shape_ids = [shape.shape_key_id for shape in mesh.shape_keys]
    for duplicate in _collect_duplicate_ids(shape_ids):
        result.add(
            "ERROR",
            "DUPLICATE_ID",
            f"シェイプキー識別子が重複しています: {duplicate}",
            mesh_id=mesh.mesh_id,
            shape_key_id=duplicate,
        )
    shape_id_set = set(shape_ids)
    for shape in mesh.shape_keys:
        if len(shape.coordinates) != vertex_count:
            result.add(
                "ERROR",
                "SHAPE_KEY_VERTEX_COUNT_MISMATCH",
                f"シェイプキー {shape.name} の頂点数とメッシュ {mesh.mesh_id} が一致しません。",
                mesh_id=mesh.mesh_id,
                shape_key_id=shape.shape_key_id,
                expected=vertex_count,
                actual=len(shape.coordinates),
            )
        if shape.relative_key_id is not None and shape.relative_key_id not in shape_id_set:
            result.add(
                "ERROR",
                "MISSING_RELATIVE_SHAPE_KEY",
                f"シェイプキー {shape.name} が存在しない相対キー {shape.relative_key_id} を参照しています。",
                mesh_id=mesh.mesh_id,
                shape_key_id=shape.shape_key_id,
            )
        if not shape.relative:
            result.add(
                "WARNING",
                "ABSOLUTE_SHAPE_KEY",
                f"絶対シェイプキー {shape.name} は後続実装が必要です。",
                mesh_id=mesh.mesh_id,
                shape_key_id=shape.shape_key_id,
            )


def _validate_armature(
    result: ValidationResult,
    armature: ArmatureData,
    bone_owner: dict[str, str] | None = None,
) -> None:
    bone_owner = bone_owner or {}
    bone_ids = [bone.bone_id for bone in armature.bones]
    for duplicate in _collect_duplicate_ids(bone_ids):
        result.add(
            "ERROR",
            "DUPLICATE_ID",
            f"ボーン識別子が重複しています: {duplicate}",
            armature_id=armature.armature_id,
            bone_id=duplicate,
        )
    bone_id_set = set(bone_ids)
    parents: dict[str, str | None] = {}
    for bone in armature.bones:
        parents[bone.bone_id] = bone.parent_id
        if bone.parent_id is not None and bone.parent_id not in bone_id_set:
            owner = bone_owner.get(bone.parent_id)
            if owner is not None and owner != armature.armature_id:
                # 別アーマチュアのボーンへの参照は armature_validator が報告する。
                continue
            result.add(
                "ERROR",
                "MISSING_PARENT_BONE",
                f"ボーン {bone.name} が存在しない親ボーン {bone.parent_id} を参照しています。",
                armature_id=armature.armature_id,
                bone_id=bone.bone_id,
                parent_id=bone.parent_id,
            )
        if bone.parent_id == bone.bone_id:
            result.add(
                "ERROR",
                "BONE_HIERARCHY_CYCLE",
                f"ボーン {bone.name} が自分自身を親にしています。",
                armature_id=armature.armature_id,
                bone_id=bone.bone_id,
            )
    for cycle in _detect_cycles(parents):
        result.add(
            "ERROR",
            "BONE_HIERARCHY_CYCLE",
            f"アーマチュア {armature.armature_id} のボーン階層が循環しています: {' -> '.join(cycle)}",
            armature_id=armature.armature_id,
        )


def _validate_object_weights(
    result: ValidationResult,
    obj: ObjectData,
    mesh: MeshData | None,
) -> None:
    group_ids = [group.group_id for group in obj.vertex_groups]
    for duplicate in _collect_duplicate_ids(group_ids):
        result.add(
            "ERROR",
            "DUPLICATE_ID",
            f"頂点グループ識別子が重複しています: {duplicate}",
            object_id=obj.object_id,
            group_id=duplicate,
        )
    vertex_count = len(mesh.vertices) if mesh is not None else None
    for group in obj.vertex_groups:
        seen_vertices: set[int] = set()
        for weight in group.weights:
            if vertex_count is not None and (weight.vertex_index < 0 or weight.vertex_index >= vertex_count):
                result.add(
                    "ERROR",
                    "INVALID_VERTEX_INDEX",
                    f"頂点グループ {group.group_name} が不正な頂点 {weight.vertex_index} を参照しています。",
                    object_id=obj.object_id,
                    group_id=group.group_id,
                    vertex_index=weight.vertex_index,
                )
            if weight.vertex_index in seen_vertices:
                result.add(
                    "WARNING",
                    "DUPLICATE_WEIGHT_ENTRY",
                    f"頂点グループ {group.group_name} に頂点 {weight.vertex_index} のウェイトが重複しています。",
                    object_id=obj.object_id,
                    group_id=group.group_id,
                    vertex_index=weight.vertex_index,
                )
            seen_vertices.add(weight.vertex_index)
            if not _finite(weight.weight) or weight.weight < 0.0:
                result.add(
                    "ERROR",
                    "INVALID_WEIGHT",
                    f"頂点グループ {group.group_name} のウェイト値が不正です。",
                    object_id=obj.object_id,
                    group_id=group.group_id,
                    vertex_index=weight.vertex_index,
                    weight=weight.weight,
                )
            elif weight.weight > 1.0:
                result.add(
                    "WARNING",
                    "WEIGHT_OUT_OF_UNIT_RANGE",
                    f"頂点グループ {group.group_name} のウェイトが 1 を超えています。正規化はしません。",
                    object_id=obj.object_id,
                    group_id=group.group_id,
                    vertex_index=weight.vertex_index,
                    weight=weight.weight,
                )


def validate_scene(scene: SceneData) -> ValidationResult:
    """中間データの参照整合性を検証する。データは変更しない。"""
    result = ValidationResult()

    if scene.metadata.schema_version != SCHEMA_VERSION:
        result.add(
            "ERROR",
            "UNSUPPORTED_SCHEMA_VERSION",
            f"未対応のスキーマバージョンです: {scene.metadata.schema_version}",
            schema_version=scene.metadata.schema_version,
        )

    object_ids = [obj.object_id for obj in scene.objects]
    mesh_ids = [mesh.mesh_id for mesh in scene.meshes]
    material_ids = [material.material_id for material in scene.materials]
    texture_ids = [texture.texture_id for texture in scene.textures]
    armature_ids = [armature.armature_id for armature in scene.armatures]
    action_curve_keys = [
        (animation.action_id, animation.target_id, animation.data_path, animation.array_index)
        for animation in scene.animations
    ]
    if len(action_curve_keys) != len(set(action_curve_keys)):
        result.add(
            "ERROR",
            "DUPLICATE_ID",
            "アニメーションカーブの識別組み合わせが重複しています。",
        )

    group_ids = [group.group_id for obj in scene.objects for group in obj.vertex_groups]
    shape_ids = [shape.shape_key_id for mesh in scene.meshes for shape in mesh.shape_keys]
    bone_ids = [bone.bone_id for armature in scene.armatures for bone in armature.bones]

    for label, ids in (
        ("object", object_ids),
        ("mesh", mesh_ids),
        ("material", material_ids),
        ("texture", texture_ids),
        ("armature", armature_ids),
        ("vertex_group", group_ids),
        ("shape_key", shape_ids),
        ("bone", bone_ids),
    ):
        for duplicate in _collect_duplicate_ids(ids):
            result.add(
                "ERROR",
                "DUPLICATE_ID",
                f"{label} 識別子が重複しています: {duplicate}",
                kind=label,
                identifier=duplicate,
            )

    objects_by_id = {obj.object_id: obj for obj in scene.objects}
    meshes_by_id = {mesh.mesh_id: mesh for mesh in scene.meshes}
    materials_by_id = {material.material_id: material for material in scene.materials}
    textures_by_id = {texture.texture_id: texture for texture in scene.textures}
    armatures_by_id = {armature.armature_id: armature for armature in scene.armatures}

    parent_map = {obj.object_id: obj.parent_id for obj in scene.objects}
    for obj in scene.objects:
        if obj.object_type not in SUPPORTED_OBJECT_CATEGORIES:
            result.add(
                "WARNING",
                "UNKNOWN_OBJECT_TYPE",
                f"オブジェクト {obj.name} の分類が未知です: {obj.object_type}",
                object_id=obj.object_id,
            )
        if obj.object_type == "OTHER":
            result.add(
                "WARNING",
                "UNSUPPORTED_OBJECT_TYPE",
                f"未対応タイプのオブジェクトを保持しています: {obj.name} ({obj.original_type or obj.object_type})",
                object_id=obj.object_id,
            )
        if obj.parent_id is not None and obj.parent_id not in objects_by_id:
            result.add(
                "ERROR",
                "MISSING_PARENT_OBJECT",
                f"オブジェクト {obj.name} が存在しない親 {obj.parent_id} を参照しています。",
                object_id=obj.object_id,
                parent_id=obj.parent_id,
            )
        if obj.parent_id == obj.object_id:
            result.add(
                "ERROR",
                "OBJECT_HIERARCHY_CYCLE",
                f"オブジェクト {obj.name} が自分自身を親にしています。",
                object_id=obj.object_id,
            )
        if obj.object_type == "MESH":
            if obj.data_id is None:
                result.add(
                    "ERROR",
                    "MISSING_MESH_REFERENCE",
                    f"メッシュオブジェクト {obj.name} に data_id がありません。",
                    object_id=obj.object_id,
                )
            elif obj.data_id not in meshes_by_id:
                result.add(
                    "ERROR",
                    "MISSING_MESH_REFERENCE",
                    f"オブジェクト {obj.name} が存在しないメッシュ {obj.data_id} を参照しています。",
                    object_id=obj.object_id,
                    data_id=obj.data_id,
                )
        if obj.object_type == "ARMATURE":
            if obj.data_id is None:
                result.add(
                    "ERROR",
                    "MISSING_ARMATURE_REFERENCE",
                    f"アーマチュアオブジェクト {obj.name} に data_id がありません。",
                    object_id=obj.object_id,
                )
            elif obj.data_id not in armatures_by_id:
                result.add(
                    "ERROR",
                    "MISSING_ARMATURE_REFERENCE",
                    f"オブジェクト {obj.name} が存在しないアーマチュア {obj.data_id} を参照しています。",
                    object_id=obj.object_id,
                    data_id=obj.data_id,
                )
        for slot_index, material_id in enumerate(obj.material_slots):
            if material_id not in materials_by_id:
                result.add(
                    "ERROR",
                    "MISSING_MATERIAL_REFERENCE",
                    f"オブジェクト {obj.name} のスロット {slot_index} が存在しないマテリアル {material_id} を参照しています。",
                    object_id=obj.object_id,
                    material_id=material_id,
                )
        mesh = meshes_by_id.get(obj.data_id) if obj.data_id is not None else None
        if mesh is not None and mesh.material_indices:
            slot_count = len(obj.material_slots)
            if mesh.material_slots is not None:
                slot_count = len(mesh.material_slots)
            for face_index, material_index in enumerate(mesh.material_indices):
                out_of_range = (
                    material_index > 0 if slot_count == 0 else material_index >= slot_count
                )
                if out_of_range:
                    result.add(
                        "ERROR",
                        "INVALID_MATERIAL_INDEX",
                        f"オブジェクト {obj.name} の面 {face_index} のマテリアルインデックスがスロット数を超えています。",
                        object_id=obj.object_id,
                        mesh_id=mesh.mesh_id,
                        face_index=face_index,
                        material_index=material_index,
                    )
        _validate_object_weights(result, obj, mesh)

        transform_values = (
            list(obj.transform.location)
            + list(obj.transform.rotation_euler)
            + list(obj.transform.rotation_quaternion)
            + list(obj.transform.rotation_axis_angle)
            + list(obj.transform.scale)
        )
        if not all(_finite(value) for value in transform_values):
            result.add(
                "ERROR",
                "NON_FINITE_TRANSFORM",
                f"オブジェクト {obj.name} の Transform に非有限値があります。",
                object_id=obj.object_id,
            )

    for cycle in _detect_cycles(parent_map):
        result.add(
            "ERROR",
            "OBJECT_HIERARCHY_CYCLE",
            f"オブジェクトの親子関係が循環しています: {' -> '.join(cycle)}",
        )

    for obj in scene.objects:
        if obj.object_type == "MESH" and obj.vertex_groups and obj.data_id not in meshes_by_id:
            result.add(
                "ERROR",
                "MISSING_MESH_REFERENCE",
                f"頂点グループを持つオブジェクト {obj.name} のメッシュがありません。",
                object_id=obj.object_id,
            )

    for mesh in scene.meshes:
        _validate_mesh_geometry(result, mesh)

    for material in scene.materials:
        for reference in material.texture_references:
            if reference.texture_id not in textures_by_id:
                result.add(
                    "ERROR",
                    "MISSING_TEXTURE_REFERENCE",
                    f"マテリアル {material.name} が存在しないテクスチャ {reference.texture_id} を参照しています。",
                    material_id=material.material_id,
                    texture_id=reference.texture_id,
                )

    bone_owner: dict[str, str] = {}
    for armature in scene.armatures:
        for bone in armature.bones:
            bone_owner.setdefault(bone.bone_id, armature.armature_id)
    bone_names_by_armature: dict[str, set[str]] = {}
    for armature in scene.armatures:
        _validate_armature(result, armature, bone_owner)
        bone_names_by_armature[armature.armature_id] = {bone.name for bone in armature.bones}

    armature_by_object = {
        obj.object_id: obj.data_id
        for obj in scene.objects
        if obj.object_type == "ARMATURE" and obj.data_id is not None
    }
    for obj in scene.objects:
        armature_id = None
        if obj.parent_id and obj.parent_id in armature_by_object:
            armature_id = armature_by_object[obj.parent_id]
        for modifier in obj.modifiers:
            target = modifier.properties.get("object_id")
            if isinstance(target, str) and target in armature_by_object:
                armature_id = armature_by_object[target]
        if armature_id is None:
            continue
        bone_names = bone_names_by_armature.get(armature_id, set())
        for group in obj.vertex_groups:
            mapped = group.bone_name or group.group_name
            if mapped not in bone_names:
                result.add(
                    "WARNING",
                    "UNMAPPED_VERTEX_GROUP",
                    f"頂点グループ {group.group_name} に対応するボーンがありません。",
                    object_id=obj.object_id,
                    group_name=group.group_name,
                    bone_name=mapped,
                )

    known_targets = set(object_ids) | set(armature_ids)
    for animation in scene.animations:
        if animation.target_id not in known_targets and animation.target_id not in {
            bone.bone_id for armature in scene.armatures for bone in armature.bones
        }:
            result.add(
                "ERROR",
                "MISSING_ANIMATION_TARGET",
                f"アニメーション {animation.action_id} が存在しない対象 {animation.target_id} を参照しています。",
                action_id=animation.action_id,
                target_id=animation.target_id,
            )

    from fbx_to_blender_python.material_validator import validate_materials

    validate_materials(result, scene)

    from fbx_to_blender_python.armature_validator import validate_armatures

    validate_armatures(result, scene)

    from fbx_to_blender_python.weight_validator import validate_weights

    validate_weights(result, scene)
    return result
