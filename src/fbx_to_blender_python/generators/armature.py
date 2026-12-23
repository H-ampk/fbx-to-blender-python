"""アーマチュア再構築コード生成。bpy には依存しない。

データブロックは armature_id ごとに 1 回だけ作る。ボーンは bone_id で管理し、
Edit Mode はデータブロックごとに 1 回だけ使う。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.armature_validator import armature_restorable
from fbx_to_blender_python.generators.bone import bone_record, literal
from fbx_to_blender_python.generators.helpers import INDENT, comment_token, py_str
from fbx_to_blender_python.generators.pose_bone import pose_record
from fbx_to_blender_python.schema import ArmatureData, SceneData

ARMATURE_RUNTIME = r'''
_BONE_TOLERANCE = 1e-4
_POSE_EULER_MODES = ('XYZ', 'XZY', 'YXZ', 'YZX', 'ZXY', 'ZYX')
_BONE_NAMES = {}
_ARMATURES = {}
_ARMATURE_OWNERS = {}
_POSE_SETTINGS = {}


def _assign_custom_properties(owner, props):
    # 値はリテラルとして埋め込まれている。式として評価しない。
    for key, value in props.items():
        owner[key] = value


def _restore_bone_color(owner, color):
    if not color:
        return
    target = owner.color
    palette = color.get('palette', 'DEFAULT')
    target.palette = palette
    if palette == 'CUSTOM':
        custom = target.custom
        for key in ('normal', 'select', 'active'):
            if key in color:
                setattr(custom, key, color[key])
        if 'show_colored_constraints' in color:
            custom.show_colored_constraints = color['show_colored_constraints']


def _distance(left, right):
    return sum((float(left[i]) - float(right[i])) ** 2 for i in range(3)) ** 0.5


def _bone_matrix_error(actual, expected):
    error = 0.0
    for row in range(4):
        for col in range(4):
            error = max(error, abs(float(actual[row][col]) - float(expected[row][col])))
    return error


class _ArmatureEditMode:
    """Edit Mode へ入り、終了時に元のアクティブ・選択・モードへ戻す。"""

    def __init__(self, obj):
        self.obj = obj
        self.view_layer = bpy.context.view_layer
        self.active = None
        self.mode = 'OBJECT'
        self.selected = []
        self.hidden = False
        self.entered = False

    def _set_mode(self, obj, mode):
        override = getattr(bpy.context, 'temp_override', None)
        if callable(override):
            with override(active_object=obj, object=obj, selected_objects=[obj], selected_editable_objects=[obj]):
                bpy.ops.object.mode_set(mode=mode)
        else:
            bpy.ops.object.mode_set(mode=mode)

    def __enter__(self):
        self.active = self.view_layer.objects.active
        if self.active is not None:
            self.mode = getattr(self.active, 'mode', 'OBJECT') or 'OBJECT'
        for item in self.view_layer.objects:
            try:
                if item.select_get():
                    self.selected.append(item)
            except RuntimeError:
                pass
        try:
            if self.active is not None and self.mode != 'OBJECT':
                self._set_mode(self.active, 'OBJECT')
            for item in self.selected:
                item.select_set(False)
            hide_get = getattr(self.obj, 'hide_get', None)
            if callable(hide_get) and hide_get():
                self.hidden = True
                self.obj.hide_set(False)
            self.obj.select_set(True)
            self.view_layer.objects.active = self.obj
            self._set_mode(self.obj, 'EDIT')
            self.entered = True
        except BaseException:
            self._restore()
            raise
        return self

    def _restore(self):
        try:
            if getattr(self.obj, 'mode', 'OBJECT') != 'OBJECT':
                self.view_layer.objects.active = self.obj
                self._set_mode(self.obj, 'OBJECT')
        except Exception:
            pass
        try:
            self.obj.select_set(False)
            if self.hidden:
                self.obj.hide_set(True)
            for item in self.selected:
                try:
                    item.select_set(True)
                except Exception:
                    pass
            self.view_layer.objects.active = self.active
            if self.active is not None and self.mode != 'OBJECT':
                self._set_mode(self.active, self.mode)
        except Exception:
            pass

    def __exit__(self, exc_type, exc, tb):
        self._restore()
        return False


def _create_armature_data(armature_id, name, settings, diagnostics):
    armature = bpy.data.armatures.new(name)
    if armature.name != name:
        _diagnose(
            diagnostics,
            'INFO',
            'ARMATURE_RENAMED',
            f"同名アーマチュアデータが既に存在するため、{name!r} は {armature.name!r} として生成しました。",
            armature_id=armature_id,
        )
    for key, value in settings.items():
        if key == 'custom_properties':
            _assign_custom_properties(armature, value)
        elif hasattr(armature, key):
            setattr(armature, key, value)
    _ARMATURES[armature_id] = armature
    _BONE_NAMES[armature_id] = {}
    return armature


def _create_armature_object(objects, collection, diagnostics, *, object_id, name, armature_id, settings):
    armature = _ARMATURES[armature_id]
    obj = bpy.data.objects.new(name, armature)
    collection.objects.link(obj)
    obj['fbx_to_blender_object_id'] = object_id
    obj['fbx_to_blender_armature_id'] = armature_id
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
    pose_settings = {}
    for key, value in settings.items():
        if key == 'custom_properties':
            _assign_custom_properties(obj, value)
        elif key in ('ik_solver', 'use_mirror_x', 'use_mirror_relative', 'use_auto_ik'):
            pose_settings[key] = value
        elif hasattr(obj, key):
            setattr(obj, key, value)
    objects[object_id] = obj
    _ARMATURE_OWNERS.setdefault(armature_id, obj)
    _POSE_SETTINGS[object_id] = pose_settings
    return obj


def _apply_pose_settings(objects):
    # Pose はボーン生成後に評価されるまで存在しないことがある。
    bpy.context.view_layer.update()
    for object_id, pose_settings in _POSE_SETTINGS.items():
        obj = objects.get(object_id)
        pose = getattr(obj, 'pose', None) if obj is not None else None
        if pose is None:
            continue
        for key, value in pose_settings.items():
            if hasattr(pose, key):
                setattr(pose, key, value)


def _edit_owner(armature_id, collection):
    owner = _ARMATURE_OWNERS.get(armature_id)
    if owner is not None:
        return owner, False
    owner = bpy.data.objects.new('fbx_to_blender_armature_edit', _ARMATURES[armature_id])
    collection.objects.link(owner)
    return owner, True


def restore_armature_bones(armature_id, records, collection, diagnostics):
    """Edit Mode でボーンのレスト状態と階層を復元する。"""
    armature = _ARMATURES[armature_id]
    names = _BONE_NAMES[armature_id]
    owner, temporary = _edit_owner(armature_id, collection)
    ok = True
    try:
        with _ArmatureEditMode(owner):
            edit_bones = armature.edit_bones
            edits = {}
            for record in records:
                bone_id, name = record[0], record[1]
                edit = edit_bones.new(name)
                edits[bone_id] = edit
                names[bone_id] = edit.name
                if edit.name != name:
                    _diagnose(
                        diagnostics,
                        'WARNING',
                        'BONE_RENAMED',
                        f"ボーン {name!r} は {edit.name!r} として生成しました。",
                        armature_id=armature_id,
                        bone_id=bone_id,
                    )
            for record in records:
                edit = edits[record[0]]
                edit.head = record[3]
                edit.tail = record[4]
                edit.roll = record[5]
            for record in records:
                parent_id = record[2]
                if parent_id is None:
                    continue
                parent = edits.get(parent_id)
                if parent is None:
                    _diagnose(
                        diagnostics,
                        'WARNING',
                        'BONE_PARENT_NOT_FOUND',
                        f"ボーン {record[1]!r} の親 {parent_id} が見つかりません。",
                        armature_id=armature_id,
                        bone_id=record[0],
                    )
                    continue
                edits[record[0]].parent = parent
            for record in records:
                if not record[7] or record[2] is None or record[2] not in edits:
                    continue
                edit = edits[record[0]]
                edit.use_connect = True
                if _distance(edit.head, record[3]) > _BONE_TOLERANCE:
                    _diagnose(
                        diagnostics,
                        'WARNING',
                        'BONE_CONNECT_HEAD_CHANGED',
                        f"ボーン {record[1]!r} は use_connect により Head が親の Tail へ移動しました。",
                        armature_id=armature_id,
                        bone_id=record[0],
                    )
                    edit.tail = record[4]
            for record in records:
                matrix = record[6]
                edit = edits[record[0]]
                edit.roll = record[5]
                if matrix is not None:
                    # レスト行列の Z 軸へ Roll を合わせる。
                    edit.align_roll((matrix[0][2], matrix[1][2], matrix[2][2]))
    except Exception as error:
        ok = False
        _diagnose(
            diagnostics,
            'ERROR',
            'ARMATURE_RESTORE_FAILED',
            f"アーマチュア {armature_id} のボーンを復元できません: {error}",
            armature_id=armature_id,
        )
    finally:
        if temporary:
            bpy.data.objects.remove(owner)
    if not ok:
        return False
    _restore_bone_settings(armature_id, records, diagnostics)
    return True


def _restore_bone_settings(armature_id, records, diagnostics):
    armature = _ARMATURES[armature_id]
    names = _BONE_NAMES[armature_id]
    bones = armature.bones
    max_error = 0.0
    for record in records:
        bone_id = record[0]
        bone = bones.get(names.get(bone_id, record[1]))
        if bone is None:
            _diagnose(
                diagnostics,
                'ERROR',
                'BONE_RESTORE_FAILED',
                f"ボーン {record[1]!r} が生成されていません。",
                armature_id=armature_id,
                bone_id=bone_id,
            )
            continue
        try:
            bone.use_deform = record[8]
            extras = record[9]
            for key in (
                'use_inherit_rotation',
                'inherit_scale',
                'use_local_location',
                'head_radius',
                'tail_radius',
                'envelope_distance',
                'envelope_weight',
            ):
                if key in extras:
                    setattr(bone, key, extras[key])
            for key, value in extras.get('settings', {}).items():
                if hasattr(bone, key):
                    setattr(bone, key, value)
            for key, value in extras.get('bbone', {}).items():
                if key in ('bbone_custom_handle_start', 'bbone_custom_handle_end'):
                    handle_name = names.get(value)
                    if handle_name is not None:
                        setattr(bone, key, bones.get(handle_name))
                elif hasattr(bone, key):
                    setattr(bone, key, value)
            _restore_bone_color(bone, extras.get('color'))
            _assign_custom_properties(bone, extras.get('custom_properties', {}))
        except Exception as error:
            _diagnose(
                diagnostics,
                'WARNING',
                'BONE_RESTORE_FAILED',
                f"ボーン {record[1]!r} の設定を復元できません: {error}",
                armature_id=armature_id,
                bone_id=bone_id,
            )
        error = max(_distance(bone.head_local, record[3]), _distance(bone.tail_local, record[4]))
        if record[6] is not None:
            error = max(error, _bone_matrix_error(bone.matrix_local, record[6]))
        max_error = max(max_error, error)
        if error > _BONE_TOLERANCE:
            _diagnose(
                diagnostics,
                'WARNING',
                'BONE_REST_MATRIX_MISMATCH',
                f"ボーン {record[1]!r} のレスト状態が IR と異なります。誤差 {error:.6g}",
                armature_id=armature_id,
                bone_id=bone_id,
                error=error,
            )
    return max_error


def restore_bone_collections(armature_id, collections, active_id, diagnostics):
    """Bone Collection の階層、順序、所属、表示状態を復元する。"""
    armature = _ARMATURES[armature_id]
    names = _BONE_NAMES[armature_id]
    created = {}
    try:
        roots = armature.collections
        for collection_id, name, parent_id, bone_ids, visible, solo, expanded in collections:
            parent = created.get(parent_id) if parent_id is not None else None
            if parent_id is not None and parent is None:
                _diagnose(
                    diagnostics,
                    'WARNING',
                    'BONE_COLLECTION_NOT_RESTORED',
                    f"ボーンコレクション {name!r} の親 {parent_id} が見つかりません。",
                    armature_id=armature_id,
                )
            item = roots.new(name, parent=parent) if parent is not None else roots.new(name)
            created[collection_id] = item
            for bone_id in bone_ids:
                bone = armature.bones.get(names.get(bone_id, ''))
                if bone is None:
                    _diagnose(
                        diagnostics,
                        'WARNING',
                        'BONE_COLLECTION_NOT_RESTORED',
                        f"ボーンコレクション {name!r} のボーン {bone_id} が見つかりません。",
                        armature_id=armature_id,
                    )
                    continue
                item.assign(bone)
            item.is_visible = visible
            item.is_expanded = expanded
        for collection_id, name, parent_id, bone_ids, visible, solo, expanded in collections:
            if solo:
                created[collection_id].is_solo = True
        if active_id is not None and active_id in created:
            roots.active = created[active_id]
    except Exception as error:
        _diagnose(
            diagnostics,
            'WARNING',
            'BONE_COLLECTION_NOT_RESTORED',
            f"アーマチュア {armature_id} のボーンコレクションを復元できません: {error}",
            armature_id=armature_id,
        )


def _set_bone_parent(objects, diagnostics, *, child_id, parent_id, bone_id, head_tail_factor):
    child = objects.get(child_id)
    parent = objects.get(parent_id)
    armature_id = parent.get('fbx_to_blender_armature_id') if parent is not None else None
    bone_name = _BONE_NAMES.get(armature_id, {}).get(bone_id) if armature_id else None
    if child is None or parent is None or bone_name is None:
        _diagnose(
            diagnostics,
            'WARNING',
            'BONE_PARENTING_NOT_RESTORED',
            f"ボーン親子付け {child_id} -> {parent_id} / {bone_id} を復元できません。",
            object_id=child_id,
            parent_id=parent_id,
        )
        if child is not None and parent is not None:
            child.parent = parent
            child.parent_type = 'OBJECT'
        return False
    child.parent = parent
    child.parent_type = 'BONE'
    child.parent_bone = bone_name
    if hasattr(child, 'parent_bone_head_tail_factor'):
        child.parent_bone_head_tail_factor = head_tail_factor
    if child.parent is not parent or child.parent_type != 'BONE' or child.parent_bone != bone_name:
        _diagnose(
            diagnostics,
            'WARNING',
            'BONE_PARENTING_NOT_RESTORED',
            f"ボーン親子付け {child_id} -> {parent_id} / {bone_id} を復元できません。",
            object_id=child_id,
            parent_id=parent_id,
        )
        return False
    return True


def _restore_pose_bone(pose, record):
    bone_id, location, mode, euler, quaternion, axis_angle, scale, basis, evaluated, hide, driven, extras = record
    if mode in _POSE_EULER_MODES or mode in ('QUATERNION', 'AXIS_ANGLE'):
        pose.rotation_mode = mode
    pose.location = location
    # 回転モードを先に設定し、有効な回転値を最後に代入する。
    if mode == 'QUATERNION':
        if euler != (0.0, 0.0, 0.0):
            pose.rotation_euler = euler
        if axis_angle != (0.0, 0.0, 1.0, 0.0):
            pose.rotation_axis_angle = axis_angle
        pose.rotation_quaternion = quaternion
    elif mode == 'AXIS_ANGLE':
        if euler != (0.0, 0.0, 0.0):
            pose.rotation_euler = euler
        if quaternion != (1.0, 0.0, 0.0, 0.0):
            pose.rotation_quaternion = quaternion
        pose.rotation_axis_angle = axis_angle
    else:
        if quaternion != (1.0, 0.0, 0.0, 0.0):
            pose.rotation_quaternion = quaternion
        if axis_angle != (0.0, 0.0, 1.0, 0.0):
            pose.rotation_axis_angle = axis_angle
        pose.rotation_euler = euler
    pose.scale = scale
    if not extras:
        if hide:
            pose.hide = True
        return
    for key in ('lock_location', 'lock_rotation', 'lock_rotation_w', 'lock_rotations_4d', 'lock_scale'):
        if key in extras:
            setattr(pose, key, extras[key])
    for key, value in extras.get('ik', {}).items():
        if hasattr(pose, key):
            setattr(pose, key, value)
    for key, value in extras.get('bbone', {}).items():
        if hasattr(pose, key):
            setattr(pose, key, value)
    _restore_bone_color(pose, extras.get('color'))
    _assign_custom_properties(pose, extras.get('custom_properties', {}))
    if hide:
        pose.hide = True


def _restore_pose_bones(objects, diagnostics, object_id, records):
    obj = objects.get(object_id)
    if obj is not None and getattr(obj, 'pose', None) is None:
        # 共有アーマチュアの 2 つ目以降は評価まで Pose が作られないことがある。
        bpy.context.view_layer.update()
    if obj is None or getattr(obj, 'pose', None) is None:
        _diagnose(
            diagnostics,
            'WARNING',
            'POSE_BONE_PARTIAL_RECONSTRUCTION',
            f"アーマチュアオブジェクト {object_id} が見つからないため Pose Bone を復元できません。",
            object_id=object_id,
        )
        return
    armature_id = obj.get('fbx_to_blender_armature_id')
    names = _BONE_NAMES.get(armature_id, {})
    pose_bones = obj.pose.bones
    restored = []
    for record in records:
        pose = pose_bones.get(names.get(record[0], ''))
        if pose is None:
            _diagnose(
                diagnostics,
                'WARNING',
                'POSE_BONE_PARTIAL_RECONSTRUCTION',
                f"Pose Bone {record[0]} が見つかりません。",
                object_id=object_id,
            )
            continue
        try:
            _restore_pose_bone(pose, record)
            restored.append((pose, record))
        except Exception as error:
            _diagnose(
                diagnostics,
                'WARNING',
                'POSE_BONE_PARTIAL_RECONSTRUCTION',
                f"Pose Bone {record[0]} を復元できません: {error}",
                object_id=object_id,
            )
    bpy.context.view_layer.update()
    mismatched = []
    for pose, record in restored:
        basis_error = _bone_matrix_error(pose.matrix_basis, record[7])
        evaluated_error = _bone_matrix_error(pose.matrix, record[8])
        if basis_error > _BONE_TOLERANCE or (evaluated_error > _BONE_TOLERANCE and not record[10]):
            mismatched.append(record[0])
    if mismatched:
        _diagnose(
            diagnostics,
            'WARNING',
            'POSE_BONE_PARTIAL_RECONSTRUCTION',
            f"アーマチュアオブジェクト {object_id} の Pose Bone 行列が IR と異なります。",
            object_id=object_id,
            bone_ids=mismatched,
        )


def _restore_armature_modifier(objects, diagnostics, *, object_id, name, armature_object_id, settings):
    obj = objects.get(object_id)
    target = objects.get(armature_object_id) if armature_object_id is not None else None
    if obj is None or (armature_object_id is not None and (target is None or target.type != 'ARMATURE')):
        _diagnose(
            diagnostics,
            'WARNING',
            'ARMATURE_MODIFIER_NOT_RESTORED',
            f"Armature Modifier {name!r} を復元できません。対象が見つかりません。",
            object_id=object_id,
        )
        return None
    modifier = obj.modifiers.new(name, 'ARMATURE')
    modifier.object = target
    group_name = settings.get('vertex_group') or ''
    groups = getattr(obj, 'vertex_groups', None)
    skin_status = globals().get('_SKIN_STATUS', {}).get(object_id)
    if group_name and groups is not None and groups.get(group_name) is None:
        if skin_status is not None:
            # 頂点グループ復元済みの場合は、存在しないグループを作らない。
            _diagnose(
                diagnostics,
                'WARNING',
                'VERTEX_GROUP_REFERENCE_INVALID',
                f"Armature Modifier {name!r} の頂点グループ {group_name!r} は存在しません。",
                object_id=object_id,
            )
        else:
            # Blender は存在しない頂点グループ名を受け付けないため、空のグループだけ作る。
            groups.new(name=group_name)
    for key, value in settings.items():
        if key in ('show_viewport', 'show_render', 'index'):
            continue
        if key == 'vertex_group' and group_name and groups is not None and groups.get(group_name) is None:
            continue
        if hasattr(modifier, key):
            setattr(modifier, key, value)
    # ウェイト復元が終わるまでは評価を止める。元の設定は pending に残す。
    modifier.show_viewport = False
    modifier.show_render = False
    remember = globals().get('_skin_remember_pending')
    if callable(remember):
        remember(obj, object_id, None)
    pending = obj.get('fbx_to_blender_pending_armature_modifiers')
    plain = globals().get('_skin_plain')
    pending = (plain(pending) if callable(plain) else dict(pending)) if pending is not None else {}
    if not isinstance(pending, dict) or not all(isinstance(item, dict) and 'show_viewport' in item for item in pending.values()):
        pending = {}
    pending[modifier.name] = {
        'show_viewport': bool(settings.get('show_viewport', True)),
        'show_render': bool(settings.get('show_render', True)),
        'show_in_editmode': bool(settings.get('show_in_editmode', True)),
        'show_on_cage': bool(settings.get('show_on_cage', False)),
        'show_expanded': bool(settings.get('show_expanded', True)),
        'index': int(settings.get('index', 0)),
        'target_missing': armature_object_id is not None and target is None,
    }
    obj['fbx_to_blender_pending_armature_modifiers'] = pending
    return modifier
'''


def _collection_order(armature: ArmatureData) -> list[Any]:
    """親を先に、兄弟は child_number 順に並べる。"""
    collections = list(armature.collections or [])
    children: dict[str | None, list[Any]] = {}
    ids = {item.collection_id for item in collections}
    for item in collections:
        parent = item.parent_id if item.parent_id in ids else None
        children.setdefault(parent, []).append(item)
    for siblings in children.values():
        siblings.sort(key=lambda item: (item.child_number, item.index))
    ordered: list[Any] = []
    stack = list(reversed(children.get(None, [])))
    seen: set[str] = set()
    while stack:
        item = stack.pop()
        if item.collection_id in seen:
            continue
        seen.add(item.collection_id)
        ordered.append(item)
        stack.extend(reversed(children.get(item.collection_id, [])))
    return ordered


def _armature_settings(armature: ArmatureData) -> dict[str, Any]:
    settings: dict[str, Any] = {}
    if armature.display_type is not None:
        settings["display_type"] = armature.display_type
    if armature.show_names is not None:
        settings["show_names"] = armature.show_names
    if armature.pose_position is not None:
        settings["pose_position"] = armature.pose_position
    if armature.settings:
        settings.update(armature.settings)
    if armature.custom_properties:
        settings["custom_properties"] = dict(armature.custom_properties)
    return settings


def scene_has_armatures(scene: SceneData) -> bool:
    return any(armature_restorable(armature) for armature in scene.armatures)


class ArmatureCodeGenerator:
    """SceneData からアーマチュア復元関数を生成する。"""

    def generate(self, scene: SceneData, plans: dict[str, Any]) -> str:
        pad = INDENT
        restorable = [armature for armature in scene.armatures if armature_restorable(armature)]
        parts: list[str] = [ARMATURE_RUNTIME.lstrip("\n")]

        create = [
            "def create_armatures(objects, collection, diagnostics):",
            f'{pad}"""アーマチュアデータブロックとアーマチュアオブジェクトを生成する。"""',
        ]
        bones_fn = [
            "def _restore_all_armature_bones(collection, diagnostics):",
        ]
        collections_fn = [
            "def _restore_all_bone_collections(diagnostics):",
        ]
        for index, armature in enumerate(restorable):
            data_name = f"_ARMATURE_{index:04d}"
            lines = [f"# armature: {comment_token(armature.armature_id)}", f"{data_name} = ["]
            lines.extend(f"{pad}{bone_record(bone)}," for bone in armature.bones)
            lines.append("]")
            parts.append("\n".join(lines) + "\n")
            coll_name = f"_BONE_COLLECTIONS_{index:04d}"
            ordered = _collection_order(armature)
            lines = [f"{coll_name} = ["]
            for item in ordered:
                lines.append(
                    f"{pad}("
                    + ", ".join(
                        [
                            py_str(item.collection_id),
                            py_str(item.name),
                            "None" if item.parent_id is None else py_str(item.parent_id),
                            literal(list(item.bone_ids)),
                            literal(bool(item.is_visible)),
                            literal(bool(item.is_solo)),
                            literal(bool(item.is_expanded)),
                        ]
                    )
                    + "),"
                )
            lines.append("]")
            parts.append("\n".join(lines) + "\n")

            settings = _armature_settings(armature)
            users = [
                obj
                for obj in scene.objects
                if obj.object_type == "ARMATURE"
                and obj.data_id == armature.armature_id
                and plans[obj.object_id].action == "ARMATURE"
            ]
            if not users and not settings.get("use_fake_user"):
                settings["use_fake_user"] = True
            create.append(
                f"{pad}_create_armature_data({py_str(armature.armature_id)}, {py_str(armature.name)}, "
                f"{literal(settings)}, diagnostics)"
            )
            for obj in users:
                object_settings = dict(obj.armature_object or {})
                if obj.custom_properties:
                    object_settings["custom_properties"] = dict(obj.custom_properties)
                create.append(
                    f"{pad}_create_armature_object(objects, collection, diagnostics, "
                    f"object_id={py_str(obj.object_id)}, name={py_str(obj.name)}, "
                    f"armature_id={py_str(armature.armature_id)}, settings={literal(object_settings)})"
                )
            bones_fn.append(
                f"{pad}restore_armature_bones({py_str(armature.armature_id)}, {data_name}, collection, diagnostics)"
            )
            active = "None" if armature.active_collection_id is None else py_str(armature.active_collection_id)
            collections_fn.append(
                f"{pad}restore_bone_collections({py_str(armature.armature_id)}, {coll_name}, {active}, diagnostics)"
            )
        create.append(f"{pad}_restore_all_armature_bones(collection, diagnostics)")
        create.append(f"{pad}_apply_pose_settings(objects)")
        create.append(f"{pad}_restore_all_bone_collections(diagnostics)")
        create.append(f"{pad}return _ARMATURES")
        if len(bones_fn) == 1:
            bones_fn.append(f"{pad}return None")
        if len(collections_fn) == 1:
            collections_fn.append(f"{pad}return None")
        parts.append("\n".join(bones_fn) + "\n")
        parts.append("\n".join(collections_fn) + "\n")
        parts.append("\n".join(create) + "\n")

        pose_fn = [
            "def restore_pose_bones(objects, diagnostics):",
            f'{pad}"""Pose Bone のローカルチャンネルを復元する。評価済み行列は比較だけに使う。"""',
        ]
        pose_count = 0
        for obj in scene.objects:
            if not obj.pose_bones or plans[obj.object_id].action != "ARMATURE":
                continue
            name = f"_POSE_{pose_count:04d}"
            pose_count += 1
            lines = [f"{name} = ["]
            lines.extend(f"{pad}{pose_record(pose)}," for pose in obj.pose_bones)
            lines.append("]")
            parts.append("\n".join(lines) + "\n")
            pose_fn.append(f"{pad}_restore_pose_bones(objects, diagnostics, {py_str(obj.object_id)}, {name})")
        if pose_count == 0:
            pose_fn.append(f"{pad}return None")
        parts.append("\n".join(pose_fn) + "\n")

        modifier_fn = [
            "def restore_armature_modifiers(objects, diagnostics):",
            f'{pad}"""Armature Modifier を復元する。評価はウェイト復元後に enable_armature_modifiers が戻す。"""',
        ]
        modifier_count = 0
        for obj in scene.objects:
            if not plans[obj.object_id].generated:
                continue
            details = [
                (modifier, modifier.armature)
                for modifier in obj.modifiers
                if modifier.armature is not None and modifier.modifier_type == "ARMATURE"
            ]
            details.sort(key=lambda item: item[1].index)
            for modifier, detail in details:
                settings = {
                    "index": detail.index,
                    "vertex_group": detail.vertex_group,
                    "invert_vertex_group": detail.invert_vertex_group,
                    "use_vertex_groups": detail.use_vertex_groups,
                    "use_bone_envelopes": detail.use_bone_envelopes,
                    "use_deform_preserve_volume": detail.use_deform_preserve_volume,
                    "use_multi_modifier": detail.use_multi_modifier,
                    "show_viewport": detail.show_viewport,
                    "show_render": detail.show_render,
                    "show_in_editmode": detail.show_in_editmode,
                    "show_on_cage": detail.show_on_cage,
                    "show_expanded": detail.show_expanded,
                    "is_active": detail.is_active,
                    "use_pin_to_last": detail.use_pin_to_last,
                    "use_apply_on_spline": detail.use_apply_on_spline,
                }
                target = "None" if detail.armature_object_id is None else py_str(detail.armature_object_id)
                modifier_fn.append(
                    f"{pad}_restore_armature_modifier(objects, diagnostics, object_id={py_str(obj.object_id)}, "
                    f"name={py_str(modifier.name)}, armature_object_id={target}, settings={literal(settings)})"
                )
                modifier_count += 1
        if modifier_count == 0:
            modifier_fn.append(f"{pad}return None")
        parts.append("\n".join(modifier_fn) + "\n")
        return "\n\n\n".join(part.rstrip("\n") for part in parts) + "\n"


def generate_armature_code(scene: SceneData, plans: dict[str, Any] | None = None) -> str:
    """互換用の関数形式。"""
    from fbx_to_blender_python.generators.hierarchy import plan_objects

    return ArmatureCodeGenerator().generate(scene, plans or plan_objects(scene))
