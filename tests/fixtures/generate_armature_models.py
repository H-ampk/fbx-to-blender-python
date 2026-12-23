"""アーマチュアテスト用の独自モデルを Blender 内で生成する。

第三者モデルは使わない。人型骨格もこのファイルで定義した簡易骨格。
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Euler, Matrix, Quaternion


KINDS = [
    "single",
    "chain",
    "branching",
    "multi_root",
    "connected",
    "disconnected",
    "roll",
    "symmetric",
    "asymmetric",
    "humanoid",
    "transformed",
    "shared",
    "collections",
    "bone_parenting",
    "modifier",
    "pose",
    "unsupported",
    "standalone",
    "perf_chain",
    "perf_branch",
]


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def link_object(obj):
    bpy.context.collection.objects.link(obj)
    return obj


def tetra_mesh(name: str):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(
        [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)],
        [],
        [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)],
    )
    mesh.update()
    return mesh


def add_mesh(name: str):
    return link_object(bpy.data.objects.new(name, tetra_mesh(f"{name}Mesh")))


def add_empty(name: str):
    return link_object(bpy.data.objects.new(name, None))


def new_armature(name: str):
    data = bpy.data.armatures.new(f"{name}Data")
    obj = link_object(bpy.data.objects.new(name, data))
    return obj


def build_bones(obj, specs) -> None:
    """specs: (name, head, tail, roll, parent, connect)"""
    previous = bpy.context.view_layer.objects.active
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    edits = {}
    for name, head, tail, roll, parent, connect in specs:
        edit = obj.data.edit_bones.new(name)
        edit.head = head
        edit.tail = tail
        edit.roll = roll
        edits[name] = edit
    for name, head, tail, roll, parent, connect in specs:
        if parent is not None:
            edits[name].parent = edits[parent]
            edits[name].use_connect = connect
    bpy.ops.object.mode_set(mode="OBJECT")
    obj.select_set(False)
    bpy.context.view_layer.objects.active = previous


def chain_specs(count: int, prefix: str = "Bone"):
    specs = []
    for index in range(count):
        head = (0.0, 0.0, index * 0.5)
        tail = (0.1 * (index % 3), 0.05 * (index % 2), (index + 1) * 0.5)
        parent = f"{prefix}{index - 1}" if index else None
        if parent is not None:
            head = specs[-1][2]
        specs.append((f"{prefix}{index}", head, tail, 0.15 * index, parent, parent is not None))
    return specs


def _single() -> None:
    obj = new_armature("Single")
    build_bones(obj, [("Root", (0.2, -0.3, 0.4), (0.5, 0.7, 1.2), 0.6, None, False)])
    bone = obj.data.bones["Root"]
    bone.use_deform = False
    bone.head_radius = 0.12
    bone.tail_radius = 0.07
    bone.envelope_distance = 0.3
    bone.envelope_weight = 0.8
    obj.data.display_type = "STICK"
    obj.data.show_names = True
    obj.show_in_front = True
    obj.data["rig_version"] = 3
    obj.data["rig_label"] = "単一ボーン"
    bone["weight_hint"] = 0.25


def _chain() -> None:
    obj = new_armature("Chain")
    build_bones(obj, chain_specs(6))
    bones = obj.data.bones
    bones["Bone1"].use_inherit_rotation = False
    bones["Bone2"].inherit_scale = "NONE"
    bones["Bone3"].inherit_scale = "FIX_SHEAR"
    bones["Bone4"].use_local_location = False
    bones["Bone5"].inherit_scale = "ALIGNED"


def _branching() -> None:
    obj = new_armature("Branching")
    build_bones(
        obj,
        [
            ("Root", (0, 0, 0), (0, 0, 1), 0.0, None, False),
            ("Left", (0, 0, 1), (1, 0, 1.5), 0.3, "Root", True),
            ("Right", (0, 0, 1), (-1, 0, 1.5), -0.3, "Root", True),
            ("Front", (0, 0, 0.5), (0, -1, 0.8), 1.2, "Root", False),
            ("LeftTip", (1, 0, 1.5), (1.6, 0.2, 2.0), 0.1, "Left", True),
        ],
    )


def _multi_root() -> None:
    obj = new_armature("MultiRoot")
    build_bones(
        obj,
        [
            ("RootA", (0, 0, 0), (0, 1, 0), 0.2, None, False),
            ("RootB", (2, 0, 0), (2, 0, 1), -0.4, None, False),
            ("ChildB", (2, 0, 1), (2.5, 0.5, 1.5), 0.0, "RootB", True),
            ("RootC", (-2, 1, 0), (-2.5, 1.5, 0.5), math.pi, None, False),
        ],
    )


def _connected() -> None:
    obj = new_armature("Connected")
    build_bones(
        obj,
        [
            ("A", (0, 0, 0), (0.3, 0.8, 0.2), 0.4, None, False),
            ("B", (0.3, 0.8, 0.2), (0.9, 1.1, 0.7), -1.0, "A", True),
            ("C", (0.9, 1.1, 0.7), (1.0, 1.8, 0.4), 2.0, "B", True),
        ],
    )


def _disconnected() -> None:
    obj = new_armature("Disconnected")
    build_bones(
        obj,
        [
            ("A", (0, 0, 0), (0, 1, 0), 0.0, None, False),
            ("B", (0.4, 1.3, 0.1), (0.8, 2.0, 0.3), 0.7, "A", False),
            ("C", (0.0, 0.5, 0.5), (0.0, 0.5, 1.5), -0.5, "A", False),
            ("D", (1.0, 2.2, 0.0), (1.2, 2.8, 0.2), 1.5, "B", False),
        ],
    )


def _roll() -> None:
    obj = new_armature("Roll")
    specs = [
        ("Arbitrary", (0.1, 0.2, 0.3), (0.7, -0.4, 1.1), 0.83, None, False),
        ("NearPi", (1, 0, 0), (1.2, 0.9, 0.3), math.pi - 1e-4, None, False),
        ("Pi", (2, 0, 0), (2.0, 0.0, 1.0), math.pi, None, False),
        ("NegPi", (3, 0, 0), (3.4, -0.2, -0.6), -math.pi + 2e-3, None, False),
        ("Diagonal", (0, 2, 0), (0.8, 2.8, 0.8), -2.4, None, False),
        ("DownY", (1, 2, 0), (1, 1, 0), 1.1, None, False),
        ("UpZ", (2, 2, 0), (2, 2, 1), -0.9, None, False),
        ("DownZ", (3, 2, 0), (3, 2, -1), 2.7, None, False),
        ("MinusX", (4, 2, 0), (3.2, 2, 0), 0.35, None, False),
        ("Short", (0, 4, 0), (0.0004, 4.0003, 0.0002), 1.9, None, False),
        ("VeryShort", (1, 4, 0), (1.0, 4.00002, 0.0), -1.3, None, False),
    ]
    build_bones(obj, specs)


def _symmetric() -> None:
    obj = new_armature("Symmetric")
    specs = [("Spine", (0, 0, 0), (0, 0, 1), 0.0, None, False)]
    for side, sign in (("L", 1.0), ("R", -1.0)):
        specs.append((f"Upper.{side}", (0.1 * sign, 0, 0.8), (0.7 * sign, 0.1, 0.6), 0.4 * sign, "Spine", False))
        specs.append((f"Lower.{side}", (0.7 * sign, 0.1, 0.6), (1.2 * sign, 0.0, 0.3), -0.6 * sign, f"Upper.{side}", True))
    build_bones(obj, specs)


def _asymmetric() -> None:
    obj = new_armature("Asymmetric")
    build_bones(
        obj,
        [
            ("Base", (0.3, -0.1, 0.2), (0.5, 0.6, 0.9), 0.25, None, False),
            ("Wing.L", (0.5, 0.6, 0.9), (1.3, 0.2, 1.4), 1.7, "Base", True),
            ("Stub.R", (0.4, 0.2, 0.5), (-0.2, 0.4, 0.1), -2.9, "Base", False),
            ("Tail", (0.3, -0.1, 0.2), (0.1, -0.9, -0.2), 0.05, "Base", False),
        ],
    )


def humanoid_specs():
    specs = [
        ("Hips", (0, 0, 1.0), (0, 0, 1.15), 0.0, None, False),
        ("Spine", (0, 0, 1.15), (0, 0.02, 1.4), 0.0, "Hips", True),
        ("Chest", (0, 0.02, 1.4), (0, 0, 1.65), 0.0, "Spine", True),
        ("Neck", (0, 0, 1.65), (0, 0, 1.75), 0.0, "Chest", True),
        ("Head", (0, 0, 1.75), (0, -0.02, 1.95), 0.0, "Neck", True),
    ]
    for side, sign in (("L", 1.0), ("R", -1.0)):
        specs += [
            (f"Shoulder.{side}", (0.05 * sign, 0, 1.6), (0.2 * sign, 0, 1.6), 0.0, "Chest", False),
            (f"UpperArm.{side}", (0.2 * sign, 0, 1.6), (0.48 * sign, 0, 1.55), 0.3 * sign, f"Shoulder.{side}", True),
            (f"ForeArm.{side}", (0.48 * sign, 0, 1.55), (0.72 * sign, -0.03, 1.5), 0.1 * sign, f"UpperArm.{side}", True),
            (f"Hand.{side}", (0.72 * sign, -0.03, 1.5), (0.82 * sign, -0.03, 1.48), 0.0, f"ForeArm.{side}", True),
            (f"UpLeg.{side}", (0.1 * sign, 0, 1.0), (0.12 * sign, -0.02, 0.55), 0.0, "Hips", False),
            (f"Leg.{side}", (0.12 * sign, -0.02, 0.55), (0.12 * sign, 0, 0.1), 0.0, f"UpLeg.{side}", True),
            (f"Foot.{side}", (0.12 * sign, 0, 0.1), (0.12 * sign, -0.15, 0.02), 0.0, f"Leg.{side}", True),
        ]
    return specs


def _humanoid() -> None:
    obj = new_armature("Humanoid")
    build_bones(obj, humanoid_specs())


def _transformed() -> None:
    moved = new_armature("Moved")
    build_bones(moved, chain_specs(3))
    moved.location = (2.0, -1.5, 0.75)

    rotated = new_armature("Rotated")
    build_bones(rotated, chain_specs(3))
    rotated.rotation_mode = "XYZ"
    rotated.rotation_euler = Euler((0.4, -0.7, 1.1), "XYZ")

    nonuniform = new_armature("NonUniform")
    build_bones(nonuniform, chain_specs(3))
    nonuniform.scale = (2.0, 0.5, 1.25)
    nonuniform.rotation_mode = "QUATERNION"
    nonuniform.rotation_quaternion = Quaternion((0.9, 0.2, 0.1, -0.3)).normalized()

    negative = new_armature("Negative")
    build_bones(negative, chain_specs(3))
    negative.scale = (-1.0, 1.5, -0.8)
    negative.location = (-3.0, 0.0, 0.0)

    holder = add_empty("Holder")
    holder.location = (0.0, 4.0, 1.0)
    holder.rotation_euler = Euler((0.2, 0.3, -0.5), "XYZ")
    holder.scale = (1.5, 1.5, 0.75)
    parented = new_armature("Parented")
    build_bones(parented, chain_specs(4))
    parented.parent = holder
    parented.matrix_parent_inverse = Matrix.Translation((0.5, -0.25, 0.0))
    parented.location = (0.3, 0.2, 0.1)
    parented.rotation_euler = Euler((0.0, 0.6, 0.0), "XYZ")


def _shared() -> None:
    first = new_armature("SharedA")
    build_bones(first, chain_specs(4))
    second = link_object(bpy.data.objects.new("SharedB", first.data))
    second.location = (3.0, 0.0, 0.0)
    second.rotation_euler = Euler((0.0, 0.0, 0.8), "XYZ")
    bpy.context.view_layer.update()
    pose_a = first.pose.bones["Bone1"]
    pose_a.rotation_mode = "XYZ"
    pose_a.rotation_euler = (0.3, 0.0, 0.2)
    pose_b = second.pose.bones["Bone2"]
    pose_b.rotation_mode = "QUATERNION"
    pose_b.rotation_quaternion = Quaternion((0.8, 0.0, 0.6, 0.0)).normalized()


def _collections() -> None:
    obj = new_armature("Collections")
    build_bones(obj, chain_specs(5))
    data = obj.data
    root_b = data.collections.new("Body")
    root_a = data.collections.new("Controls")
    child = data.collections.new("Fingers", parent=root_b)
    grand = data.collections.new("Tips", parent=child)
    hidden = data.collections.new("Hidden")
    # 兄弟の順序を作成順と変える。
    data.collections.move(root_a.index, root_b.index)
    bones = data.bones
    root_b.assign(bones["Bone0"])
    root_b.assign(bones["Bone1"])
    root_a.assign(bones["Bone1"])
    child.assign(bones["Bone2"])
    grand.assign(bones["Bone3"])
    hidden.assign(bones["Bone4"])
    hidden.is_visible = False
    child.is_expanded = False
    root_a.is_solo = True
    data.collections.active = child
    bones["Bone0"].color.palette = "THEME03"
    bones["Bone2"].color.palette = "CUSTOM"
    bones["Bone2"].color.custom.normal = (0.8, 0.2, 0.1)
    bones["Bone2"].color.custom.select = (0.1, 0.7, 0.3)
    bones["Bone2"].color.custom.active = (0.2, 0.3, 0.9)
    bones["Bone3"].bbone_segments = 4
    bones["Bone3"].bbone_x = 0.2
    bones["Bone3"].bbone_easein = 0.5
    bones["Bone3"].bbone_handle_type_start = "ABSOLUTE"
    bones["Bone3"].bbone_custom_handle_start = bones["Bone1"]
    bones["Bone4"].display_type = "BBONE"
    bones["Bone4"].hide = True


def _bone_parenting() -> None:
    obj = new_armature("ParentRig")
    build_bones(obj, chain_specs(3))
    obj.location = (1.0, 2.0, 0.0)
    obj.rotation_euler = Euler((0.3, 0.0, 0.5), "XYZ")
    pose = obj.pose.bones["Bone1"]
    pose.rotation_mode = "XYZ"
    pose.rotation_euler = (0.0, 0.4, 0.3)

    tail_child = add_mesh("TailChild")
    tail_child.parent = obj
    tail_child.parent_type = "BONE"
    tail_child.parent_bone = "Bone1"
    tail_child.parent_bone_head_tail_factor = 1.0
    tail_child.location = (0.2, 0.1, -0.3)
    tail_child.matrix_parent_inverse = Matrix.Translation((0.1, 0.0, 0.2))

    head_child = add_empty("HeadChild")
    head_child.parent = obj
    head_child.parent_type = "BONE"
    head_child.parent_bone = "Bone2"
    head_child.parent_bone_head_tail_factor = 0.0
    head_child.location = (0.0, 0.5, 0.0)
    head_child.rotation_euler = Euler((0.1, 0.2, 0.3), "XYZ")

    mid_child = add_mesh("MidChild")
    mid_child.parent = obj
    mid_child.parent_type = "BONE"
    mid_child.parent_bone = "Bone0"
    mid_child.parent_bone_head_tail_factor = 0.5
    mid_child.scale = (1.0, 2.0, 0.5)

    object_child = add_mesh("ObjectChild")
    object_child.parent = obj
    object_child.location = (0.0, 0.0, 2.0)


def _modifier() -> None:
    obj = new_armature("SkinRig")
    build_bones(obj, chain_specs(3))
    mesh = add_mesh("Skin")
    mesh.parent = obj
    group_a = mesh.vertex_groups.new(name="Bone0")
    group_a.add([0, 1], 1.0, "REPLACE")
    group_b = mesh.vertex_groups.new(name="Bone1")
    group_b.add([2, 3], 0.5, "REPLACE")
    group_b.lock_weight = True
    mesh.vertex_groups.new(name="Unmapped")
    subsurf = mesh.modifiers.new("Subsurf", "SUBSURF")
    subsurf.levels = 1
    modifier = mesh.modifiers.new("Armature", "ARMATURE")
    modifier.object = obj
    modifier.use_vertex_groups = True
    modifier.use_bone_envelopes = True
    modifier.use_deform_preserve_volume = True
    modifier.vertex_group = "Bone0"
    modifier.invert_vertex_group = True
    modifier.show_in_editmode = False
    second = mesh.modifiers.new("Armature2", "ARMATURE")
    second.object = obj
    second.use_multi_modifier = True
    second.show_viewport = False
    pose = obj.pose.bones["Bone0"]
    pose.rotation_mode = "XYZ"
    pose.rotation_euler = (0.5, 0.0, 0.0)


def _pose() -> None:
    obj = new_armature("PoseRig")
    build_bones(obj, chain_specs(5))
    obj.data.pose_position = "POSE"
    bones = obj.pose.bones
    a = bones["Bone0"]
    a.location = (0.1, 0.2, 0.3)
    a.rotation_mode = "XYZ"
    a.rotation_euler = (0.2, -0.3, 0.4)
    a.scale = (1.0, 1.2, 0.9)
    b = bones["Bone1"]
    b.rotation_mode = "QUATERNION"
    b.rotation_quaternion = Quaternion((-0.9, 0.1, 0.3, 0.2)).normalized()
    c = bones["Bone2"]
    c.rotation_mode = "AXIS_ANGLE"
    c.rotation_axis_angle = (0.8, 0.2, 1.0, 0.3)
    d = bones["Bone3"]
    d.rotation_mode = "ZYX"
    d.rotation_euler = (0.5, 0.1, -0.2)
    d.lock_location = (True, False, True)
    d.lock_rotation = (False, True, False)
    d.lock_rotation_w = True
    d.lock_scale = (True, True, False)
    d.lock_ik_x = True
    d.use_ik_limit_y = True
    d.ik_min_y = -0.5
    d.ik_max_y = 0.7
    d.ik_stiffness_z = 0.3
    e = bones["Bone4"]
    e.rotation_mode = "XZY"
    e.rotation_euler = (-0.1, 0.6, 0.0)
    e["pose_tag"] = "tip"
    e.color.palette = "THEME07"
    obj.pose.ik_solver = "ITASC"


def _unsupported() -> None:
    obj = new_armature("UnsupportedRig")
    build_bones(obj, chain_specs(3))
    target = add_empty("Target")
    target.location = (1.0, 1.0, 1.0)
    shape = add_mesh("Shape")
    pose = obj.pose.bones["Bone1"]
    constraint = pose.constraints.new("COPY_LOCATION")
    constraint.target = target
    pose.custom_shape = shape
    driven = obj.pose.bones["Bone2"]
    curve = driven.driver_add("location", 0)
    curve.driver.expression = "0.5"
    obj.data["object_ref"] = target
    obj.data.bones["Bone0"]["nested"] = {"ok": [1, 2, 3]}


def _standalone() -> None:
    obj = new_armature("StandaloneRig")
    build_bones(obj, humanoid_specs())
    obj.location = (0.5, 0.0, 0.0)
    mesh = add_mesh("StandaloneBody")
    mesh.parent = obj
    mesh.vertex_groups.new(name="Hips").add([0, 1, 2, 3], 1.0, "REPLACE")
    modifier = mesh.modifiers.new("Armature", "ARMATURE")
    modifier.object = obj
    image = bpy.data.images.new("StandaloneImage", width=4, height=4)
    image.pixels = [0.2, 0.6, 0.9, 1.0] * 16
    image.pack()
    material = bpy.data.materials.new("StandaloneMaterial")
    material.use_nodes = True
    nodes = material.node_tree.nodes
    bsdf = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    material.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    mesh.data.materials.append(material)
    uv = mesh.data.uv_layers.new(name="UVMap")
    for loop in uv.data:
        loop.uv = (0.5, 0.5)
    attached = add_empty("StandaloneAttachment")
    attached.parent = obj
    attached.parent_type = "BONE"
    attached.parent_bone = "Hand.L"
    collection = obj.data.collections.new("Main")
    for bone in obj.data.bones:
        collection.assign(bone)


def _perf(kind: str, count: int) -> None:
    obj = new_armature("Perf")
    specs = []
    if kind == "perf_chain":
        specs = chain_specs(count)
    else:
        for index in range(count):
            parent = f"B{(index - 1) // 2}" if index else None
            depth = int(math.log2(index + 1))
            head = (index * 0.01, 0.0, depth * 0.2)
            tail = (index * 0.01 + 0.05, 0.1, depth * 0.2 + 0.2)
            specs.append((f"B{index}", head, tail, 0.01 * index, parent, False))
    build_bones(obj, specs)


def build_kind(kind: str, count: int = 10) -> None:
    builders = {
        "single": _single,
        "chain": _chain,
        "branching": _branching,
        "multi_root": _multi_root,
        "connected": _connected,
        "disconnected": _disconnected,
        "roll": _roll,
        "symmetric": _symmetric,
        "asymmetric": _asymmetric,
        "humanoid": _humanoid,
        "transformed": _transformed,
        "shared": _shared,
        "collections": _collections,
        "bone_parenting": _bone_parenting,
        "modifier": _modifier,
        "pose": _pose,
        "unsupported": _unsupported,
        "standalone": _standalone,
    }
    if kind.startswith("perf_"):
        _perf(kind, count)
    else:
        builders[kind]()
    bpy.context.view_layer.update()


def export_fbx(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    object_types = {obj.type for obj in bpy.data.objects}
    result = bpy.ops.export_scene.fbx(
        filepath=str(path),
        use_selection=False,
        object_types=object_types or {"MESH"},
        add_leaf_bones=False,
        bake_space_transform=False,
        axis_forward="-Z",
        axis_up="Y",
        use_mesh_modifiers=False,
        mesh_smooth_type="FACE",
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"FBX export failed: {result}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", required=True, choices=KINDS)
    parser.add_argument("--output")
    parser.add_argument("--count", type=int, default=10)
    parsed = parser.parse_args(blender_args())
    clear_scene()
    build_kind(parsed.kind, parsed.count)
    if parsed.output:
        export_fbx(Path(parsed.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
