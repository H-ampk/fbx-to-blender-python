"""アーマチュア状態のスナップショット。変換ツールに依存しない。"""

from __future__ import annotations


def vec(values) -> list[float]:
    return [float(item) for item in values]


def mat(matrix) -> list[list[float]]:
    return [[float(matrix[row][col]) for col in range(4)] for row in range(4)]


def quat(value) -> list[float]:
    return [float(value.w), float(value.x), float(value.y), float(value.z)]


def _color(color) -> dict:
    payload = {"palette": str(color.palette)}
    if payload["palette"] == "CUSTOM":
        payload["normal"] = vec(color.custom.normal)
        payload["select"] = vec(color.custom.select)
        payload["active"] = vec(color.custom.active)
    return payload


def _props(owner) -> dict:
    result = {}
    for key in owner.keys():
        if key in {"_RNA_UI", "cycles"} or key.startswith("fbx_to_blender_"):
            continue
        value = owner[key]
        if isinstance(value, (bool, int, float, str)):
            result[key] = value
        elif hasattr(value, "to_dict"):
            result[key] = value.to_dict()
        elif hasattr(value, "to_list"):
            result[key] = value.to_list()
    return result


def snapshot_armature(data) -> dict:
    bones = []
    for bone in data.bones:
        bones.append(
            {
                "name": bone.name,
                "parent": bone.parent.name if bone.parent is not None else None,
                "head": vec(bone.head_local),
                "tail": vec(bone.tail_local),
                "length": float(bone.length),
                "matrix_local": mat(bone.matrix_local),
                "x_axis": [float(bone.matrix_local[r][0]) for r in range(3)],
                "y_axis": [float(bone.matrix_local[r][1]) for r in range(3)],
                "z_axis": [float(bone.matrix_local[r][2]) for r in range(3)],
                "use_connect": bool(bone.use_connect),
                "use_deform": bool(bone.use_deform),
                "use_inherit_rotation": bool(bone.use_inherit_rotation),
                "inherit_scale": str(bone.inherit_scale),
                "use_local_location": bool(bone.use_local_location),
                "head_radius": float(bone.head_radius),
                "tail_radius": float(bone.tail_radius),
                "envelope_distance": float(bone.envelope_distance),
                "envelope_weight": float(bone.envelope_weight),
                "display_type": str(bone.display_type),
                "hide": bool(bone.hide),
                "bbone_segments": int(bone.bbone_segments),
                "bbone_x": float(bone.bbone_x),
                "bbone_easein": float(bone.bbone_easein),
                "bbone_handle_type_start": str(bone.bbone_handle_type_start),
                "bbone_custom_handle_start": bone.bbone_custom_handle_start.name
                if bone.bbone_custom_handle_start is not None
                else None,
                "color": _color(bone.color),
                "collections": sorted(item.name for item in bone.collections),
                "props": _props(bone),
            }
        )
    collections = []
    for item in data.collections_all:
        collections.append(
            {
                "name": item.name,
                "parent": item.parent.name if item.parent is not None else None,
                "child_number": int(item.child_number),
                "bones": sorted(bone.name for bone in item.bones),
                "is_visible": bool(item.is_visible),
                "is_solo": bool(item.is_solo),
                "is_expanded": bool(item.is_expanded),
            }
        )
    active = data.collections.active
    return {
        "name": data.name,
        "display_type": str(data.display_type),
        "show_names": bool(data.show_names),
        "pose_position": str(data.pose_position),
        "bones": bones,
        "collections": collections,
        "roots": [item.name for item in data.collections],
        "active_collection": active.name if active is not None else None,
        "props": _props(data),
    }


def snapshot_object(obj, armature_keys: dict) -> dict:
    payload = {
        "name": obj.name,
        "type": obj.type,
        "parent": obj.parent.name if obj.parent is not None else None,
        "parent_type": str(obj.parent_type),
        "parent_bone": str(obj.parent_bone),
        "head_tail_factor": float(getattr(obj, "parent_bone_head_tail_factor", 1.0)),
        "matrix_world": mat(obj.matrix_world),
        "matrix_parent_inverse": mat(obj.matrix_parent_inverse),
        "location": vec(obj.location),
        "scale": vec(obj.scale),
        "modifiers": [],
    }
    for index, modifier in enumerate(obj.modifiers):
        if modifier.type != "ARMATURE":
            continue
        payload["modifiers"].append(
            {
                "name": modifier.name,
                "index": index,
                "object": modifier.object.name if modifier.object is not None else None,
                "vertex_group": str(modifier.vertex_group),
                "invert_vertex_group": bool(modifier.invert_vertex_group),
                "use_vertex_groups": bool(modifier.use_vertex_groups),
                "use_bone_envelopes": bool(modifier.use_bone_envelopes),
                "use_deform_preserve_volume": bool(modifier.use_deform_preserve_volume),
                "use_multi_modifier": bool(modifier.use_multi_modifier),
                "show_viewport": bool(modifier.show_viewport),
                "show_render": bool(modifier.show_render),
                "show_in_editmode": bool(modifier.show_in_editmode),
            }
        )
    pending = obj.get("fbx_to_blender_pending_armature_modifiers")
    if pending is not None:
        payload["pending_modifiers"] = {
            key: {k: pending[key][k] for k in pending[key].keys()} for key in pending.keys()
        }
    if obj.type == "MESH" and obj.data is not None:
        payload["world_vertices"] = [vec(obj.matrix_world @ vertex.co) for vertex in obj.data.vertices]
        depsgraph = __import__("bpy").context.evaluated_depsgraph_get()
        evaluated = obj.evaluated_get(depsgraph)
        payload["evaluated_vertices"] = [vec(vertex.co) for vertex in evaluated.data.vertices]
    if obj.type == "ARMATURE" and obj.data is not None:
        key = obj.data.as_pointer()
        payload["armature_group"] = armature_keys.setdefault(key, len(armature_keys))
        payload["armature"] = snapshot_armature(obj.data)
        payload["show_in_front"] = bool(obj.show_in_front)
        payload["ik_solver"] = str(obj.pose.ik_solver)
        world = obj.matrix_world
        for bone in payload["armature"]["bones"]:
            source = obj.data.bones[bone["name"]]
            bone["world_head"] = vec(world @ source.head_local)
            bone["world_tail"] = vec(world @ source.tail_local)
        poses = []
        for pose in obj.pose.bones:
            poses.append(
                {
                    "name": pose.name,
                    "location": vec(pose.location),
                    "rotation_mode": str(pose.rotation_mode),
                    "rotation_euler": vec(pose.rotation_euler),
                    "rotation_quaternion": quat(pose.rotation_quaternion),
                    "rotation_axis_angle": vec(pose.rotation_axis_angle),
                    "scale": vec(pose.scale),
                    "matrix_basis": mat(pose.matrix_basis),
                    "matrix": mat(pose.matrix),
                    "lock_location": [bool(v) for v in pose.lock_location],
                    "lock_rotation": [bool(v) for v in pose.lock_rotation],
                    "lock_rotation_w": bool(pose.lock_rotation_w),
                    "lock_scale": [bool(v) for v in pose.lock_scale],
                    "lock_ik_x": bool(pose.lock_ik_x),
                    "use_ik_limit_y": bool(pose.use_ik_limit_y),
                    "ik_min_y": float(pose.ik_min_y),
                    "ik_max_y": float(pose.ik_max_y),
                    "ik_stiffness_z": float(pose.ik_stiffness_z),
                    "color": _color(pose.color),
                    "props": _props(pose),
                }
            )
        payload["pose"] = poses
    return payload


def snapshot(objects) -> dict:
    keys: dict = {}
    return {"objects": [snapshot_object(obj, keys) for obj in objects]}
