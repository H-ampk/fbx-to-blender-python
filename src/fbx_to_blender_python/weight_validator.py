"""頂点グループとウェイトの IR 検証。IR は変更しない。"""

from __future__ import annotations

import math
from typing import Any

from fbx_to_blender_python.schema import ObjectData, SceneData, VertexGroupData

PENDING_MODIFIER_PROPERTY = "fbx_to_blender_pending_armature_modifiers"
# Blender 5.3.1 の頂点グループ名は UTF-8 で 63 バイトまで。
MAX_GROUP_NAME_BYTES = 63
_SUM_TOLERANCE = 1e-5


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def weights_payload(obj: ObjectData) -> dict[str, Any]:
    payload = obj.unsupported.get("weights")
    return payload if isinstance(payload, dict) else {}


def weights_extracted(obj: ObjectData) -> bool:
    """抽出済みとして記録されているか。"""
    return weights_payload(obj).get("status") == "EXTRACTED"


def weights_restorable(obj: ObjectData) -> bool:
    """頂点グループとウェイトを復元できる IR かどうか。

    旧 IR でも vertex_groups が入っていれば復元する。
    抽出済みでグループが 0 件の場合も、復元対象として扱う。
    """
    if obj.object_type != "MESH" or obj.data_id is None:
        return False
    payload = weights_payload(obj)
    if payload.get("status") == "EXTRACTED":
        return payload.get("complete", True) is not False
    if payload.get("complete") is False:
        return False
    return bool(obj.vertex_groups)


def group_index(group: VertexGroupData, position: int) -> int:
    return group.index if _is_int(group.index) else position


def ordered_groups(obj: ObjectData) -> list[VertexGroupData]:
    """元のグループ順序。index が不正な場合はリスト順を保つ。"""
    groups = list(obj.vertex_groups)
    indices = [group_index(group, position) for position, group in enumerate(groups)]
    if sorted(indices) != list(range(len(groups))):
        return groups
    return [group for _index, group in sorted(zip(indices, groups), key=lambda item: item[0])]


def group_signature(obj: ObjectData) -> tuple:
    """共有メッシュ間で比較するグループ定義。"""
    return (
        tuple((group.group_name, bool(group.lock_weight)) for group in ordered_groups(obj)),
        obj.active_vertex_group,
    )


def weight_signature(obj: ObjectData) -> tuple:
    """共有メッシュ間で比較する所属情報。グループ index 単位。"""
    result = []
    for index, group in enumerate(ordered_groups(obj)):
        entries = tuple(sorted((item.vertex_index, float(item.weight)) for item in group.weights))
        result.append((index, entries))
    return tuple(result)


def shared_mesh_users(scene: SceneData) -> dict[str, list[ObjectData]]:
    users: dict[str, list[ObjectData]] = {}
    for obj in scene.objects:
        if obj.object_type == "MESH" and obj.data_id is not None:
            users.setdefault(obj.data_id, []).append(obj)
    return users


def shared_mesh_owner(users: list[ObjectData]) -> ObjectData | None:
    """共有メッシュのウェイトを書き込む代表オブジェクト。"""
    for obj in users:
        if weights_restorable(obj):
            return obj
    return None


def _validate_groups(result: Any, obj: ObjectData, vertex_count: int | None) -> None:
    names: set[str] = set()
    indices: set[int] = set()
    count = len(obj.vertex_groups)
    sums: dict[int, float] = {}
    for position, group in enumerate(obj.vertex_groups):
        context = {"object_id": obj.object_id, "group_id": group.group_id}
        if group.group_name in names:
            result.add(
                "ERROR",
                "DUPLICATE_VERTEX_GROUP_NAME",
                f"オブジェクト {obj.name} の頂点グループ名 {group.group_name!r} が重複しています。",
                group_name=group.group_name,
                **context,
            )
        names.add(group.group_name)
        if not group.group_name or len(group.group_name.encode("utf-8", "surrogatepass")) > MAX_GROUP_NAME_BYTES:
            result.add(
                "ERROR",
                "VERTEX_GROUP_REFERENCE_INVALID",
                f"頂点グループ名 {group.group_name!r} は Blender でそのまま保持できません。",
                group_name=group.group_name,
                **context,
            )
        index = group_index(group, position)
        if group.index is not None and (not _is_int(group.index) or group.index < 0 or group.index >= count):
            result.add(
                "ERROR",
                "INVALID_VERTEX_GROUP_INDEX",
                f"頂点グループ {group.group_name!r} の index {group.index!r} が不正です。",
                index=group.index,
                **context,
            )
        elif index in indices:
            result.add(
                "ERROR",
                "INVALID_VERTEX_GROUP_INDEX",
                f"頂点グループ {group.group_name!r} の index {index} が重複しています。",
                index=index,
                **context,
            )
        indices.add(index)
        seen: set[int] = set()
        for item in group.weights:
            weight_context = {**context, "vertex_index": item.vertex_index}
            if not _is_int(item.vertex_index):
                result.add("ERROR", "INVALID_VERTEX_INDEX", "ウェイトの頂点インデックスが整数ではありません。", **weight_context)
                continue
            if item.vertex_index in seen:
                result.add(
                    "WARNING",
                    "VERTEX_WEIGHT_DUPLICATE",
                    f"頂点グループ {group.group_name!r} の頂点 {item.vertex_index} にウェイトが重複しています。",
                    **weight_context,
                )
            seen.add(item.vertex_index)
            if not _is_number(item.weight):
                result.add("ERROR", "VERTEX_WEIGHT_OUT_OF_RANGE", "ウェイト値が数値ではありません。", **weight_context)
                continue
            value = float(item.weight)
            if not math.isfinite(value) or value < 0.0 or value > 1.0:
                severity = "WARNING" if math.isfinite(value) and value > 1.0 else "ERROR"
                result.add(
                    severity,
                    "VERTEX_WEIGHT_OUT_OF_RANGE",
                    f"頂点グループ {group.group_name!r} のウェイト {value!r} は Blender の保持範囲 0〜1 の外です。",
                    weight=value,
                    **weight_context,
                )
                continue
            if vertex_count is None or 0 <= item.vertex_index < vertex_count:
                sums[item.vertex_index] = sums.get(item.vertex_index, 0.0) + value
    active = obj.active_vertex_group
    if active is not None and (not _is_int(active) or active < -1 or active >= count):
        result.add(
            "ERROR",
            "INVALID_VERTEX_GROUP_INDEX",
            f"オブジェクト {obj.name} のアクティブ頂点グループ {active!r} が不正です。",
            object_id=obj.object_id,
            index=active,
        )
    unnormalized = sum(1 for total in sums.values() if abs(total - 1.0) > _SUM_TOLERANCE)
    if unnormalized:
        result.add(
            "WARNING",
            "VERTEX_WEIGHT_SUM_NOT_NORMALIZED",
            f"オブジェクト {obj.name} の {unnormalized} 頂点はウェイト合計が 1 ではありません。値は変更しません。",
            object_id=obj.object_id,
            vertex_count=unnormalized,
        )


def _validate_references(result: Any, scene: SceneData, obj: ObjectData) -> None:
    objects = {item.object_id: item for item in scene.objects}
    armatures = {item.armature_id: item for item in scene.armatures}
    groups_by_id = {group.group_id: group for group in obj.vertex_groups}
    groups_by_name = {group.group_name: group for group in obj.vertex_groups}
    modifier_names = {modifier.name for modifier in obj.modifiers}
    armature_modifiers = [modifier for modifier in obj.modifiers if modifier.armature is not None]

    for modifier in armature_modifiers:
        detail = modifier.armature
        context = {"object_id": obj.object_id, "modifier_name": modifier.name}
        if detail.vertex_group_id is not None:
            group = groups_by_id.get(detail.vertex_group_id)
            if group is None:
                result.add(
                    "ERROR",
                    "VERTEX_GROUP_REFERENCE_INVALID",
                    f"Armature Modifier {modifier.name!r} が存在しない頂点グループ {detail.vertex_group_id} を参照しています。",
                    group_id=detail.vertex_group_id,
                    **context,
                )
            elif detail.vertex_group and group.group_name != detail.vertex_group:
                result.add(
                    "ERROR",
                    "VERTEX_GROUP_REFERENCE_INVALID",
                    f"Armature Modifier {modifier.name!r} の頂点グループ ID と名前が一致しません。",
                    group_id=detail.vertex_group_id,
                    **context,
                )
        elif detail.vertex_group and weights_restorable(obj) and detail.vertex_group not in groups_by_name:
            result.add(
                "WARNING",
                "VERTEX_GROUP_REFERENCE_INVALID",
                f"Armature Modifier {modifier.name!r} の頂点グループ {detail.vertex_group!r} は IR にありません。",
                group_name=detail.vertex_group,
                **context,
            )

    references = obj.skinning_references or []
    if armature_modifiers and weights_extracted(obj):
        referenced = {item.modifier_name for item in references if item.relation == "MODIFIER"}
        for modifier in armature_modifiers:
            if modifier.armature.armature_object_id is not None and modifier.name not in referenced:
                result.add(
                    "WARNING",
                    "SKINNING_REFERENCE_NOT_FOUND",
                    f"Armature Modifier {modifier.name!r} に対応する skinning_references がありません。",
                    object_id=obj.object_id,
                    modifier_name=modifier.name,
                )
    for reference in references:
        context = {"object_id": obj.object_id, "modifier_name": reference.modifier_name}
        if reference.relation == "MODIFIER" and reference.modifier_name is not None:
            if reference.modifier_name not in modifier_names:
                result.add(
                    "ERROR",
                    "INVALID_SKINNING_MODIFIER",
                    f"スキニング参照の Modifier {reference.modifier_name!r} が存在しません。",
                    **context,
                )
        target = objects.get(reference.armature_object_id or "")
        if target is not None and reference.armature_id is not None and target.data_id != reference.armature_id:
            result.add(
                "ERROR",
                "INVALID_SKINNING_REFERENCE",
                f"スキニング参照のアーマチュアオブジェクトとデータブロックが一致しません。",
                **context,
            )
        armature = armatures.get(reference.armature_id or "")
        bones = {bone.bone_id: bone for bone in armature.bones} if armature is not None else {}
        for item in reference.vertex_groups:
            if item.group_id is not None:
                group = groups_by_id.get(item.group_id)
                if group is None:
                    result.add(
                        "ERROR",
                        "VERTEX_GROUP_REFERENCE_INVALID",
                        f"スキニング参照が存在しない頂点グループ {item.group_id} を参照しています。",
                        group_id=item.group_id,
                        **context,
                    )
                elif group.group_name != item.group_name:
                    result.add(
                        "ERROR",
                        "VERTEX_GROUP_REFERENCE_INVALID",
                        f"スキニング参照の頂点グループ ID と名前が一致しません。",
                        group_id=item.group_id,
                        **context,
                    )
            if item.bone_id is not None and item.bone_id in bones:
                bone = bones[item.bone_id]
                if item.bone_name is not None and item.bone_name != bone.name:
                    result.add(
                        "ERROR",
                        "INVALID_SKINNING_REFERENCE",
                        f"スキニング参照のボーン ID と名前が一致しません。",
                        bone_id=item.bone_id,
                        **context,
                    )


def _validate_shared(result: Any, scene: SceneData) -> None:
    meshes = {mesh.mesh_id: mesh for mesh in scene.meshes}
    for mesh_id, users in shared_mesh_users(scene).items():
        restored = [obj for obj in users if weights_restorable(obj)]
        if len(restored) > 1:
            owner = restored[0]
            owner_groups = group_signature(owner)
            owner_weights = weight_signature(owner)
            for other in restored[1:]:
                if group_signature(other) != owner_groups or weight_signature(other) != owner_weights:
                    result.add(
                        "ERROR",
                        "VERTEX_WEIGHT_SHARED_MESH_CONFLICT",
                        f"共有メッシュ {mesh_id} を使う {owner.name} と {other.name} の頂点グループまたはウェイトが矛盾しています。"
                        "Blender 5.3.1 では共有メッシュの頂点グループ定義と所属情報は共通です。",
                        mesh_id=mesh_id,
                        object_id=other.object_id,
                        owner_object_id=owner.object_id,
                    )
        mesh = meshes.get(mesh_id)
        if mesh is None or mesh.weight_membership_order is None or not restored:
            continue
        owner = restored[0]
        order = mesh.weight_membership_order
        if len(order) != len(mesh.vertices):
            result.add(
                "ERROR",
                "INVALID_VERTEX_GROUP_INDEX",
                f"メッシュ {mesh.name} の所属順序の件数が頂点数と一致しません。",
                mesh_id=mesh_id,
            )
            continue
        memberships: dict[int, list[int]] = {}
        for index, group in enumerate(ordered_groups(owner)):
            for item in group.weights:
                memberships.setdefault(item.vertex_index, []).append(index)
        for vertex_index, recorded in enumerate(order):
            expected = sorted(memberships.get(vertex_index, []))
            if sorted(recorded) != expected:
                result.add(
                    "ERROR",
                    "VERTEX_GROUP_REFERENCE_INVALID",
                    f"メッシュ {mesh.name} の頂点 {vertex_index} の所属順序がウェイトと一致しません。",
                    mesh_id=mesh_id,
                    vertex_index=vertex_index,
                )
                break


def validate_weights(result: Any, scene: SceneData) -> None:
    meshes = {mesh.mesh_id: mesh for mesh in scene.meshes}
    for obj in scene.objects:
        mesh = meshes.get(obj.data_id or "")
        vertex_count = len(mesh.vertices) if mesh is not None else None
        if obj.vertex_groups or obj.active_vertex_group is not None:
            _validate_groups(result, obj, vertex_count)
        if obj.object_type != "MESH" and obj.vertex_groups and obj.original_type not in {"LATTICE", "CURVE", "SURFACE"}:
            result.add(
                "WARNING",
                "VERTEX_GROUP_REFERENCE_INVALID",
                f"メッシュ以外のオブジェクト {obj.name} に頂点グループがあります。",
                object_id=obj.object_id,
            )
        _validate_references(result, scene, obj)
    _validate_shared(result, scene)
