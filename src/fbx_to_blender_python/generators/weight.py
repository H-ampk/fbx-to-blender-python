"""頂点グループとウェイトの再構築コード生成。bpy には依存しない。"""

from __future__ import annotations

import math
from typing import Any

from fbx_to_blender_python.generators.bone import literal
from fbx_to_blender_python.generators.helpers import INDENT, comment_token, py_bool, py_float, py_index, py_str
from fbx_to_blender_python.schema import MeshData, ObjectData, SceneData
from fbx_to_blender_python.weight_validator import (
    PENDING_MODIFIER_PROPERTY,
    group_signature,
    ordered_groups,
    shared_mesh_owner,
    shared_mesh_users,
    weight_signature,
    weights_payload,
    weights_restorable,
)

WEIGHT_RUNTIME = r'''
_PENDING_MODIFIERS = 'fbx_to_blender_pending_armature_modifiers'
_SKIN_STATUS = {}
_SKIN_MESH_STATUS = {}
_SKIN_PENDING_BACKUP = {}


def _skin_has_property(obj, key):
    try:
        return key in obj
    except TypeError:
        return obj.get(key) is not None


def _skin_plain(value):
    if hasattr(value, 'to_dict'):
        return {str(key): _skin_plain(item) for key, item in value.to_dict().items()}
    if hasattr(value, 'to_list'):
        return [_skin_plain(item) for item in value.to_list()]
    if isinstance(value, dict):
        return {str(key): _skin_plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_skin_plain(item) for item in value]
    return value


def _skin_remember_pending(obj, object_id, original):
    if object_id in _SKIN_PENDING_BACKUP:
        return
    if original is not None:
        _SKIN_PENDING_BACKUP[object_id] = original
    elif _skin_has_property(obj, _PENDING_MODIFIERS):
        _SKIN_PENDING_BACKUP[object_id] = {'present': True, 'value': _skin_plain(obj[_PENDING_MODIFIERS])}
    else:
        _SKIN_PENDING_BACKUP[object_id] = {'present': False}


def _skin_fail(object_id, mesh_id):
    _SKIN_STATUS[object_id] = 'FAILED'
    _SKIN_MESH_STATUS[mesh_id] = 'FAILED'


def _restore_group_definitions(objects, diagnostics, *, object_id, mesh_id, groups, active):
    obj = objects.get(object_id)
    if obj is None or getattr(obj, 'type', None) != 'MESH':
        _diagnose(
            diagnostics, 'ERROR', 'VERTEX_GROUP_RESTORE_FAILED',
            f"メッシュオブジェクト {object_id} が見つからないため頂点グループを復元できません。",
            object_id=object_id,
        )
        _skin_fail(object_id, mesh_id)
        return False
    collection = obj.vertex_groups
    try:
        existing = [group.name for group in collection]
        expected = [record[1] for record in groups]
        if existing and existing != expected:
            _diagnose(
                diagnostics, 'ERROR', 'VERTEX_GROUP_RESTORE_FAILED',
                f"オブジェクト {object_id} には別の頂点グループが既にあるため、重複生成を避けて復元しません。",
                object_id=object_id,
            )
            _skin_fail(object_id, mesh_id)
            return False
        if not existing:
            for group_id, name, _lock in groups:
                created = collection.new(name=name)
                if created.name != name:
                    _diagnose(
                        diagnostics, 'ERROR', 'VERTEX_GROUP_RESTORE_FAILED',
                        f"頂点グループ {name!r} は {created.name!r} として生成されました。",
                        object_id=object_id, group_id=group_id,
                    )
                    _skin_fail(object_id, mesh_id)
                    return False
        actual = [group.name for group in collection]
        if actual != expected:
            _diagnose(
                diagnostics, 'ERROR', 'VERTEX_GROUP_RESTORE_FAILED',
                f"オブジェクト {object_id} の頂点グループ順序を復元できません。",
                object_id=object_id,
            )
            _skin_fail(object_id, mesh_id)
            return False
    except Exception as error:
        _diagnose(
            diagnostics, 'ERROR', 'VERTEX_GROUP_RESTORE_FAILED',
            f"オブジェクト {object_id} の頂点グループを復元できません: {error}",
            object_id=object_id,
        )
        _skin_fail(object_id, mesh_id)
        return False
    _SKIN_STATUS.setdefault(object_id, 'GROUPS')
    return True


def _check_shared_groups(objects, diagnostics, *, object_id, mesh_id, groups):
    obj = objects.get(object_id)
    if obj is None:
        _skin_fail(object_id, mesh_id)
        return
    actual = [group.name for group in obj.vertex_groups]
    expected = [record[1] for record in groups]
    if actual != expected:
        _diagnose(
            diagnostics, 'ERROR', 'VERTEX_WEIGHT_SHARED_MESH_CONFLICT',
            f"共有メッシュ {mesh_id} のオブジェクト {object_id} で頂点グループが一致しません。ウェイトは再書き込みしません。",
            object_id=object_id, mesh_id=mesh_id,
        )
        _skin_fail(object_id, mesh_id)
        return
    _SKIN_STATUS.setdefault(object_id, 'GROUPS')


def _restore_weight_batches(objects, diagnostics, *, object_id, mesh_id, batches, groups, active, valid):
    obj = objects.get(object_id)
    if obj is None or _SKIN_STATUS.get(object_id) == 'FAILED' or _SKIN_MESH_STATUS.get(mesh_id) == 'FAILED':
        _skin_fail(object_id, mesh_id)
        return False
    if _SKIN_MESH_STATUS.get(mesh_id) == 'OK':
        _SKIN_STATUS[object_id] = 'OK'
        return True
    if not valid:
        _diagnose(
            diagnostics, 'ERROR', 'VERTEX_WEIGHT_RESTORE_FAILED',
            f"オブジェクト {object_id} のウェイトは Blender で保持できない値を含むため復元しません。",
            object_id=object_id,
        )
        _skin_fail(object_id, mesh_id)
        return False
    collection = obj.vertex_groups
    try:
        for group_index, weight, vertices in batches:
            collection[group_index].add(vertices, weight, 'REPLACE')
    except Exception as error:
        _diagnose(
            diagnostics, 'ERROR', 'VERTEX_WEIGHT_RESTORE_FAILED',
            f"オブジェクト {object_id} のウェイトを復元できません: {error}",
            object_id=object_id,
        )
        _skin_fail(object_id, mesh_id)
        return False
    if not _verify_weights(obj, batches, diagnostics, object_id):
        _skin_fail(object_id, mesh_id)
        return False
    # ウェイト設定後にロック状態とアクティブグループを戻す。
    try:
        for index, (_group_id, _name, lock) in enumerate(groups):
            if lock:
                collection[index].lock_weight = True
        if active is not None:
            collection.active_index = active
    except Exception as error:
        _diagnose(
            diagnostics, 'WARNING', 'VERTEX_GROUP_RESTORE_FAILED',
            f"オブジェクト {object_id} のロック状態またはアクティブグループを復元できません: {error}",
            object_id=object_id,
        )
    _SKIN_MESH_STATUS[mesh_id] = 'OK'
    _SKIN_STATUS[object_id] = 'OK'
    return True


def _verify_weights(obj, batches, diagnostics, object_id):
    vertices = obj.data.vertices
    if not len(vertices) or not hasattr(vertices[0], 'groups'):
        return True
    expected = {}
    for group_index, weight, members in batches:
        for vertex_index in members:
            expected[(vertex_index, group_index)] = weight
    found = 0
    mismatch = 0
    for vertex_index, vertex in enumerate(vertices):
        for membership in vertex.groups:
            key = (vertex_index, membership.group)
            wanted = expected.get(key)
            if wanted is None:
                mismatch += 1
                continue
            found += 1
            if abs(float(membership.weight) - wanted) > 1e-6:
                mismatch += 1
    if mismatch or found != len(expected):
        _diagnose(
            diagnostics, 'ERROR', 'VERTEX_WEIGHT_RESTORE_FAILED',
            f"オブジェクト {object_id} の復元後ウェイトが IR と一致しません。",
            object_id=object_id, mismatches=mismatch + (len(expected) - found),
        )
        return False
    return True


def _share_weight_status(object_id, mesh_id):
    if _SKIN_STATUS.get(object_id) == 'FAILED':
        return
    _SKIN_STATUS[object_id] = _SKIN_MESH_STATUS.get(mesh_id, 'LEGACY')


def _enable_object_modifiers(objects, diagnostics, object_id, status):
    obj = objects.get(object_id)
    if obj is None:
        return
    pending = obj.get(_PENDING_MODIFIERS)
    if pending is None:
        return
    pending = _skin_plain(pending)
    backup = _SKIN_PENDING_BACKUP.get(object_id, {'present': False})
    # 元モデルの同名プロパティを内部管理用と取り違えない。
    if not isinstance(pending, dict) or not all(isinstance(item, dict) and 'show_viewport' in item for item in pending.values()):
        return
    modifiers = {modifier.name: modifier for modifier in obj.modifiers if getattr(modifier, 'type', None) == 'ARMATURE'}
    failed = False
    for name, saved in pending.items():
        modifier = modifiers.get(name)
        if modifier is None:
            failed = True
            _diagnose(
                diagnostics, 'WARNING', 'ARMATURE_MODIFIER_ENABLE_FAILED',
                f"Armature Modifier {name!r} が見つからないため表示設定を戻せません。",
                object_id=object_id, modifier_name=name,
            )
            continue
        envelope_only = not bool(getattr(modifier, 'use_vertex_groups', True)) and bool(getattr(modifier, 'use_bone_envelopes', False))
        if status != 'OK' and not (status == 'LEGACY' and envelope_only):
            modifier.show_viewport = False
            modifier.show_render = False
            failed = True
            if status == 'FAILED':
                _diagnose(
                    diagnostics, 'WARNING', 'ARMATURE_MODIFIER_DISABLED_DUE_TO_WEIGHT_ERROR',
                    f"ウェイトを復元できなかったため、Armature Modifier {name!r} は無効のままにします。",
                    object_id=object_id, modifier_name=name,
                )
            continue
        if saved.get('target_missing'):
            modifier.show_viewport = False
            modifier.show_render = False
            failed = True
            _diagnose(
                diagnostics, 'WARNING', 'ARMATURE_MODIFIER_ENABLE_FAILED',
                f"Armature Modifier {name!r} の対象アーマチュアがないため無効のままにします。",
                object_id=object_id, modifier_name=name,
            )
            continue
        try:
            for key in ('show_in_editmode', 'show_on_cage', 'show_expanded', 'show_viewport', 'show_render'):
                if key in saved and hasattr(modifier, key):
                    setattr(modifier, key, bool(saved[key]))
            if modifier.show_viewport != bool(saved.get('show_viewport', True)) or modifier.show_render != bool(saved.get('show_render', True)):
                raise RuntimeError('表示設定が反映されません')
        except Exception as error:
            modifier.show_viewport = False
            modifier.show_render = False
            failed = True
            _diagnose(
                diagnostics, 'WARNING', 'ARMATURE_MODIFIER_ENABLE_FAILED',
                f"Armature Modifier {name!r} の表示設定を戻せません: {error}",
                object_id=object_id, modifier_name=name,
            )
    if failed:
        return
    try:
        del obj[_PENDING_MODIFIERS]
        if backup.get('present') and 'value' in backup:
            obj[_PENDING_MODIFIERS] = backup['value']
    except Exception as error:
        _diagnose(
            diagnostics, 'WARNING', 'ARMATURE_MODIFIER_ENABLE_FAILED',
            f"内部管理用プロパティを整理できません: {error}",
            object_id=object_id,
        )
'''


def _batch_literal(group_index: int, weight: float, vertices: list[int]) -> str:
    members = ",".join(py_index(index) for index in vertices)
    if len(vertices) == 1:
        members += ","
    return f"({group_index},{py_float(weight)},({members}))"


def weight_batches(obj: ObjectData, mesh: MeshData | None) -> tuple[list[tuple[int, float, list[int]]], bool]:
    """同一グループ・同一ウェイトの頂点をまとめる。値は丸めない。

    戻り値の bool は、すべてのウェイトを Blender へそのまま渡せるかどうか。
    """
    groups = ordered_groups(obj)
    valid = True
    # vertex -> group -> weight
    per_vertex: dict[int, dict[int, float]] = {}
    for index, group in enumerate(groups):
        for item in group.weights:
            value = float(item.weight)
            if not math.isfinite(value) or value < 0.0 or value > 1.0:
                valid = False
                continue
            slot = per_vertex.setdefault(item.vertex_index, {})
            if index in slot:
                if slot[index] != value:
                    valid = False
                continue
            slot[index] = value
    order = mesh.weight_membership_order if mesh is not None else None
    batches: list[tuple[int, float, list[int]]] = []

    def emit(pairs: list[tuple[int, int, float]]) -> None:
        buckets: dict[tuple[int, float], list[int]] = {}
        for vertex_index, group_index, value in pairs:
            buckets.setdefault((group_index, value), []).append(vertex_index)
        for (group_index, value), members in buckets.items():
            batches.append((group_index, value, members))

    if order is None:
        for index in range(len(groups)):
            emit(
                [
                    (vertex_index, index, slot[index])
                    for vertex_index, slot in sorted(per_vertex.items())
                    if index in slot
                ]
            )
        return batches, valid

    depth = max((len(item) for item in order), default=0)
    for layer in range(depth):
        pairs = []
        for vertex_index, recorded in enumerate(order):
            if layer >= len(recorded):
                continue
            group_index = recorded[layer]
            slot = per_vertex.get(vertex_index, {})
            if group_index in slot:
                pairs.append((vertex_index, group_index, slot[group_index]))
        emit(pairs)
    return batches, valid


def scene_has_weights(scene: SceneData) -> bool:
    for obj in scene.objects:
        if obj.object_type != "MESH":
            continue
        if obj.vertex_groups or weights_restorable(obj):
            return True
        if any(modifier.armature is not None for modifier in obj.modifiers):
            return True
    return False


def _group_records(obj: ObjectData) -> str:
    items = [
        f"({py_str(group.group_id)}, {py_str(group.group_name)}, {py_bool(bool(group.lock_weight))})"
        for group in ordered_groups(obj)
    ]
    return "(" + ", ".join(items) + ("," if len(items) == 1 else "") + ")"


class WeightCodeGenerator:
    """SceneData から頂点グループ、ウェイト、Modifier 再有効化の関数を生成する。"""

    def generate(self, scene: SceneData, plans: dict[str, Any]) -> str:
        pad = INDENT
        meshes = {mesh.mesh_id: mesh for mesh in scene.meshes}
        parts: list[str] = [WEIGHT_RUNTIME.lstrip("\n")]
        groups_fn = [
            "def restore_vertex_groups(objects, diagnostics):",
            f'{pad}"""頂点グループを元の順序で復元する。共有メッシュは代表オブジェクトで 1 回だけ作る。"""',
        ]
        weights_fn = [
            "def restore_vertex_weights(objects, diagnostics):",
            f'{pad}"""ウェイトを元の値のまま復元する。共有メッシュへは 1 回だけ書き込む。"""',
        ]
        enable_fn = [
            "def enable_armature_modifiers(objects, diagnostics):",
            f'{pad}"""ウェイト復元後に Armature Modifier を元の表示設定へ戻す。"""',
        ]
        counter = 0
        for mesh_id, users in shared_mesh_users(scene).items():
            generated = [obj for obj in users if plans[obj.object_id].generated and plans[obj.object_id].action != "SUBSTITUTE"]
            if not generated:
                continue
            owner = shared_mesh_owner(generated)
            for obj in generated:
                original = weights_payload(obj).get("pending_property")
                original_literal = literal(original) if isinstance(original, dict) else "None"
                groups_fn.append(
                    f"{pad}if {py_str(obj.object_id)} in objects:"
                )
                groups_fn.append(
                    f"{pad}{pad}_skin_remember_pending(objects[{py_str(obj.object_id)}], {py_str(obj.object_id)}, {original_literal})"
                )
            if owner is not None:
                name = f"_SKIN_{counter:04d}"
                counter += 1
                batches, valid = weight_batches(owner, meshes.get(mesh_id))
                lines = [f"# skin: {comment_token(mesh_id)}", f"{name} = ["]
                lines.extend(f"{pad}{_batch_literal(index, weight, members)}," for index, weight, members in batches)
                lines.append("]")
                parts.append("\n".join(lines) + "\n")
                records = _group_records(owner)
                active = "None" if owner.active_vertex_group is None else str(int(owner.active_vertex_group))
                groups_fn.append(
                    f"{pad}_restore_group_definitions(objects, diagnostics, object_id={py_str(owner.object_id)}, "
                    f"mesh_id={py_str(mesh_id)}, groups={records}, active={active})"
                )
                owner_groups = group_signature(owner)
                owner_weights = weight_signature(owner)
                for obj in generated:
                    if obj is owner:
                        continue
                    if weights_restorable(obj) and (group_signature(obj) != owner_groups or weight_signature(obj) != owner_weights):
                        groups_fn.append(
                            f"{pad}_diagnose(diagnostics, 'ERROR', 'VERTEX_WEIGHT_SHARED_MESH_CONFLICT', "
                            f"{py_str(f'共有メッシュ {mesh_id} のウェイトが矛盾しているため再書き込みしません。')}, "
                            f"object_id={py_str(obj.object_id)}, mesh_id={py_str(mesh_id)})"
                        )
                        groups_fn.append(f"{pad}_skin_fail({py_str(obj.object_id)}, {py_str(mesh_id)})")
                        continue
                    groups_fn.append(
                        f"{pad}_check_shared_groups(objects, diagnostics, object_id={py_str(obj.object_id)}, "
                        f"mesh_id={py_str(mesh_id)}, groups={records})"
                    )
                weights_fn.append(
                    f"{pad}_restore_weight_batches(objects, diagnostics, object_id={py_str(owner.object_id)}, "
                    f"mesh_id={py_str(mesh_id)}, batches={name}, groups={records}, active={active}, valid={py_bool(valid)})"
                )
                for obj in generated:
                    if obj is not owner:
                        weights_fn.append(f"{pad}_share_weight_status({py_str(obj.object_id)}, {py_str(mesh_id)})")
            for obj in generated:
                if any(modifier.armature is not None for modifier in obj.modifiers):
                    enable_fn.append(
                        f"{pad}_enable_object_modifiers(objects, diagnostics, {py_str(obj.object_id)}, "
                        f"_SKIN_STATUS.get({py_str(obj.object_id)}, 'LEGACY'))"
                    )
        for fn in (groups_fn, weights_fn, enable_fn):
            if len(fn) == 2:
                fn.append(f"{pad}return None")
        enable_fn.append(f"{pad}bpy.context.view_layer.update()")
        apply_fn = [
            "def apply_weights(objects, diagnostics):",
            f'{pad}"""頂点グループとウェイトを復元する。"""',
            f"{pad}restore_vertex_groups(objects, diagnostics)",
            f"{pad}restore_vertex_weights(objects, diagnostics)",
        ]
        parts.extend("\n".join(fn) + "\n" for fn in (groups_fn, weights_fn, apply_fn, enable_fn))
        return "\n\n\n".join(part.rstrip("\n") for part in parts) + "\n"
