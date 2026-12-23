"""頂点グループとスキニングウェイトの抽出。

値は変更しない。正規化、丸め、微小ウェイトの削除は行わない。
共有メッシュの所属情報はメッシュデータごとに 1 回だけ読む。
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

from fbx_to_blender_python.extractors.bone import plain_value
from fbx_to_blender_python.extractors.helpers import datablock_key, diagnostic, extracted_payload
from fbx_to_blender_python.schema import (
    MeshData,
    ObjectData,
    VertexGroupData,
    WeightData,
    make_id,
)
from fbx_to_blender_python.weight_validator import PENDING_MODIFIER_PROPERTY


@dataclass
class MeshMemberships:
    """メッシュデータ側の所属情報。"""

    # グループ index -> WeightData の列
    by_group: dict[int, list[WeightData]] = field(default_factory=dict)
    # 頂点ごとの格納順。昇順でない場合だけ保持する。
    order: list[list[int]] | None = None
    orphan_groups: list[int] = field(default_factory=list)
    non_finite: int = 0
    out_of_range: int = 0
    duplicates: int = 0


def _read_memberships(mesh: Any, group_count: int) -> MeshMemberships:
    result = MeshMemberships()
    vertices = getattr(mesh, "vertices", None)
    if vertices is None:
        return result
    order: list[list[int]] = []
    needs_order = False
    orphans: set[int] = set()
    for vertex_index, vertex in enumerate(vertices):
        memberships = getattr(vertex, "groups", None)
        recorded: list[int] = []
        if memberships is None:
            order.append(recorded)
            continue
        seen: set[int] = set()
        previous = -1
        for membership in memberships:
            group_index = int(membership.group)
            weight = float(membership.weight)
            if group_index < 0 or group_index >= group_count:
                orphans.add(group_index)
                continue
            if not math.isfinite(weight):
                result.non_finite += 1
                continue
            if weight < 0.0 or weight > 1.0:
                result.out_of_range += 1
            if group_index in seen:
                result.duplicates += 1
            seen.add(group_index)
            if group_index < previous:
                needs_order = True
            previous = group_index
            recorded.append(group_index)
            result.by_group.setdefault(group_index, []).append(WeightData(vertex_index=vertex_index, weight=weight))
        order.append(recorded)
    result.orphan_groups = sorted(orphans)
    if needs_order:
        result.order = order
    return result


def _pending_property(obj: Any) -> dict[str, Any] | None:
    keys = getattr(obj, "keys", None)
    if not callable(keys):
        return None
    try:
        names = [str(key) for key in keys()]
    except Exception:
        return None
    if PENDING_MODIFIER_PROPERTY not in names:
        return None
    try:
        ok, plain = plain_value(obj[PENDING_MODIFIER_PROPERTY])
    except Exception:
        ok, plain = False, None
    if ok:
        return {"present": True, "value": plain}
    return {"present": True, "serializable": False}


class WeightExtractor:
    """シーン内のメッシュオブジェクトから頂点グループを抽出する。"""

    def __init__(self) -> None:
        self._memberships: dict[int, MeshMemberships] = {}
        self._next_group = 0

    def extract(self, obj: Any, data: ObjectData, mesh_data: MeshData | None, context: Any) -> None:
        if data.object_type != "MESH" or mesh_data is None or getattr(obj, "data", None) is None:
            groups = getattr(obj, "vertex_groups", None)
            if groups is not None and len(groups) and data.original_type != "MESH":
                context.add_diagnostic(
                    diagnostic(
                        "WARNING",
                        "VERTEX_GROUP_RESTORE_FAILED",
                        f"メッシュ以外のオブジェクト {obj.name} の頂点グループは復元対象外です。",
                        object_id=data.object_id,
                        group_count=len(groups),
                    )
                )
            return

        collection = getattr(obj, "vertex_groups", None)
        blender_groups = list(collection) if collection is not None else []
        mesh = obj.data
        key = datablock_key(mesh)
        memberships = self._memberships.get(key)
        if memberships is None:
            memberships = _read_memberships(mesh, len(blender_groups))
            self._memberships[key] = memberships
            if memberships.order is not None:
                mesh_data.weight_membership_order = [list(item) for item in memberships.order]

        mapped_bones: set[str] = set()
        for reference in data.skinning_references or []:
            for item in reference.vertex_groups:
                if item.bone_id is not None:
                    mapped_bones.add(item.group_name)

        groups: list[VertexGroupData] = []
        for position, group in enumerate(blender_groups):
            index = int(getattr(group, "index", position))
            name = str(group.name)
            group_id = make_id("vgroup", self._next_group)
            self._next_group += 1
            weights = [
                WeightData(vertex_index=item.vertex_index, weight=item.weight)
                for item in memberships.by_group.get(index, [])
            ]
            groups.append(
                VertexGroupData(
                    group_id=group_id,
                    group_name=name,
                    bone_name=name if name in mapped_bones else None,
                    weights=weights,
                    index=index,
                    lock_weight=bool(getattr(group, "lock_weight", False)),
                )
            )
        data.vertex_groups = groups
        active = getattr(collection, "active_index", None) if collection is not None else None
        if active is None:
            active = 0 if groups else -1
        data.active_vertex_group = int(active)

        by_index = {group.index: group for group in groups}
        for reference in data.skinning_references or []:
            for item in reference.vertex_groups:
                group = by_index.get(item.index)
                if group is not None and group.group_name == item.group_name:
                    item.group_id = group.group_id
            reference.weights_extracted = True
        by_name = {group.group_name: group for group in groups}
        for modifier in data.modifiers:
            detail = modifier.armature
            if detail is not None and detail.vertex_group:
                group = by_name.get(detail.vertex_group)
                if group is not None:
                    detail.vertex_group_id = group.group_id

        complete = True
        context_ids = {"object_id": data.object_id}
        if str(getattr(obj, "mode", "OBJECT") or "OBJECT") == "EDIT":
            complete = False
            context.add_diagnostic(
                diagnostic(
                    "WARNING",
                    "VERTEX_WEIGHT_RESTORE_FAILED",
                    f"オブジェクト {obj.name} は Edit Mode のため、ウェイトを確実に抽出できません。",
                    **context_ids,
                )
            )
        if memberships.orphan_groups:
            complete = False
            context.add_diagnostic(
                diagnostic(
                    "WARNING",
                    "VERTEX_GROUP_REFERENCE_INVALID",
                    f"オブジェクト {obj.name} の頂点が存在しない頂点グループ index を参照しています。",
                    group_indices=list(memberships.orphan_groups),
                    **context_ids,
                )
            )
        if memberships.non_finite or memberships.out_of_range:
            complete = False
            context.add_diagnostic(
                diagnostic(
                    "WARNING",
                    "VERTEX_WEIGHT_OUT_OF_RANGE",
                    f"オブジェクト {obj.name} に Blender の保持範囲 0〜1 の外のウェイトがあります。"
                    "非有限値は JSON に保存できないため IR には入れていません。",
                    non_finite=memberships.non_finite,
                    out_of_range=memberships.out_of_range,
                    **context_ids,
                )
            )
        if memberships.duplicates:
            context.add_diagnostic(
                diagnostic(
                    "WARNING",
                    "VERTEX_WEIGHT_DUPLICATE",
                    f"オブジェクト {obj.name} に同一頂点・同一グループの重複ウェイトがあります。",
                    count=memberships.duplicates,
                    **context_ids,
                )
            )
        payload = extracted_payload(
            present=bool(groups),
            group_count=len(groups),
            weight_count=sum(len(group.weights) for group in groups),
            complete=complete,
        )
        pending = _pending_property(obj)
        if pending is not None:
            payload["pending_property"] = pending
            if pending.get("serializable") is False:
                context.add_diagnostic(
                    diagnostic(
                        "WARNING",
                        "CUSTOM_PROPERTY_UNSUPPORTED",
                        f"オブジェクト {obj.name} のカスタムプロパティ {PENDING_MODIFIER_PROPERTY} は安全に保存できません。",
                        **context_ids,
                    )
                )
        data.unsupported["weights"] = payload

        others = [modifier.name for modifier in data.modifiers if modifier.armature is None]
        if others and any(modifier.armature is not None for modifier in data.modifiers):
            context.add_diagnostic(
                diagnostic(
                    "WARNING",
                    "UNSUPPORTED_MODIFIER_AFFECTS_SKINNING",
                    f"オブジェクト {obj.name} には Armature 以外の未対応 Modifier があります。"
                    "ウェイトは復元しますが、Modifier スタック全体の変形は保証しません。",
                    modifiers=others,
                    **context_ids,
                )
            )


def extract_weights(obj: Any, data: ObjectData, mesh_data: MeshData | None, context: Any) -> None:
    WeightExtractor().extract(obj, data, mesh_data, context)
