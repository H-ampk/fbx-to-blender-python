"""頂点グループ、ウェイト、ポーズ変形のスナップショット。Blender 内で使う。"""

from __future__ import annotations

import bpy

POSES = ("rest", "single_rotate", "multi_rotate", "large_bend", "translate", "scale", "nonuniform_scale")


def _vec(value):
    return [float(value[0]), float(value[1]), float(value[2])]


def _reset_pose(rig) -> None:
    for pose in rig.pose.bones:
        pose.location = (0.0, 0.0, 0.0)
        pose.rotation_mode = "XYZ"
        pose.rotation_euler = (0.0, 0.0, 0.0)
        pose.scale = (1.0, 1.0, 1.0)


def apply_pose(rigs, case: str) -> None:
    """ボーン名の順序で決まる同一ポーズを適用する。"""
    for rig in rigs:
        _reset_pose(rig)
        bones = sorted(rig.pose.bones, key=lambda item: item.name)
        if not bones:
            continue
        if case == "single_rotate":
            bones[0].rotation_euler = (0.4, 0.0, 0.2)
        elif case == "multi_rotate":
            for index, pose in enumerate(bones):
                pose.rotation_euler = (0.15 * (index % 3), 0.1 * (index % 2), -0.2)
        elif case == "large_bend":
            for index, pose in enumerate(bones[1:], start=1):
                pose.rotation_euler = (1.6 if index % 2 else -1.3, 0.0, 0.0)
        elif case == "translate":
            for index, pose in enumerate(bones):
                pose.location = (0.05 * index, 0.1, -0.03)
        elif case == "scale":
            for pose in bones:
                pose.scale = (1.3, 1.3, 1.3)
        elif case == "nonuniform_scale":
            for index, pose in enumerate(bones):
                pose.scale = (0.7, 1.4, 1.1 + 0.05 * index)
                pose.rotation_euler = (0.2, 0.0, 0.0)
    bpy.context.view_layer.update()


def evaluated(obj) -> dict:
    depsgraph = bpy.context.evaluated_depsgraph_get()
    evaluated_obj = obj.evaluated_get(depsgraph)
    mesh = evaluated_obj.to_mesh()
    try:
        local = [_vec(vertex.co) for vertex in mesh.vertices]
        world = [_vec(evaluated_obj.matrix_world @ vertex.co) for vertex in mesh.vertices]
        polygons = len(mesh.polygons)
    finally:
        evaluated_obj.to_mesh_clear()
    if world:
        low = [min(item[axis] for item in world) for axis in range(3)]
        high = [max(item[axis] for item in world) for axis in range(3)]
    else:
        low = high = [0.0, 0.0, 0.0]
    return {"local": local, "world": world, "polygons": polygons, "bbox": [low, high]}


def _modifier(modifier) -> dict:
    payload = {
        "name": modifier.name,
        "type": modifier.type,
        "show_viewport": bool(modifier.show_viewport),
        "show_render": bool(modifier.show_render),
        "show_in_editmode": bool(modifier.show_in_editmode),
        "show_on_cage": bool(modifier.show_on_cage),
    }
    if modifier.type == "ARMATURE":
        payload.update(
            {
                "object": modifier.object.name if modifier.object is not None else None,
                "vertex_group": str(modifier.vertex_group),
                "invert_vertex_group": bool(modifier.invert_vertex_group),
                "use_vertex_groups": bool(modifier.use_vertex_groups),
                "use_bone_envelopes": bool(modifier.use_bone_envelopes),
                "use_deform_preserve_volume": bool(modifier.use_deform_preserve_volume),
                "use_multi_modifier": bool(modifier.use_multi_modifier),
                "show_expanded": bool(modifier.show_expanded),
            }
        )
    return payload


def _plain(value):
    if hasattr(value, "to_dict"):
        return {str(key): _plain(item) for key, item in value.to_dict().items()}
    if hasattr(value, "to_list"):
        return [_plain(item) for item in value.to_list()]
    return value


def snapshot(objects) -> dict:
    objects = list(objects)
    bpy.context.view_layer.update()
    mesh_ids: dict[int, int] = {}
    rigs = [obj for obj in objects if obj.type == "ARMATURE"]
    payload_objects = []
    for obj in objects:
        item = {
            "name": obj.name,
            "type": obj.type,
            "parent": obj.parent.name if obj.parent is not None else None,
            "parent_type": obj.parent_type,
            "matrix_world": [list(map(float, row)) for row in obj.matrix_world],
        }
        if obj.type == "MESH":
            mesh = obj.data
            item["mesh_group"] = mesh_ids.setdefault(mesh.as_pointer(), len(mesh_ids))
            item["vertex_count"] = len(mesh.vertices)
            item["groups"] = [
                {"name": group.name, "index": int(group.index), "lock_weight": bool(group.lock_weight)}
                for group in obj.vertex_groups
            ]
            item["active_group"] = int(obj.vertex_groups.active_index)
            item["memberships"] = [
                [[int(member.group), float(member.weight)] for member in vertex.groups]
                for vertex in mesh.vertices
            ]
            item["modifiers"] = [_modifier(modifier) for modifier in obj.modifiers]
            pending = obj.get("fbx_to_blender_pending_armature_modifiers")
            item["pending"] = _plain(pending) if pending is not None else None
            item["uv_layers"] = [layer.name for layer in mesh.uv_layers]
            item["color_attributes"] = [attribute.name for attribute in mesh.color_attributes]
            item["materials"] = [slot.material.name if slot.material else None for slot in obj.material_slots]
            item["has_normals"] = len(mesh.corner_normals) == len(mesh.loops) if hasattr(mesh, "corner_normals") else True
        elif obj.type == "ARMATURE":
            item["bones"] = [
                {"name": bone.name, "use_deform": bool(bone.use_deform), "parent": bone.parent.name if bone.parent else None}
                for bone in obj.data.bones
            ]
        payload_objects.append(item)

    deformations: dict[str, dict] = {}
    saved = []
    for rig in rigs:
        for pose in rig.pose.bones:
            saved.append((pose, tuple(pose.location), pose.rotation_mode, tuple(pose.rotation_euler), tuple(pose.scale)))
    for case in POSES:
        apply_pose(rigs, case)
        deformations[case] = {obj.name: evaluated(obj) for obj in objects if obj.type == "MESH"}
    for pose, location, mode, euler, scale in saved:
        pose.location = location
        pose.rotation_mode = mode
        pose.rotation_euler = euler
        pose.scale = scale
    bpy.context.view_layer.update()
    return {
        "objects": payload_objects,
        "deformations": deformations,
        "materials": sorted(material.name for material in bpy.data.materials),
        "images": sorted(image.name for image in bpy.data.images if image.name not in {"Render Result", "Viewer Node"}),
    }
