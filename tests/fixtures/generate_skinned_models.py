"""スキニングテスト用の独自モデルを Blender 内で生成する。第三者モデルは使わない。"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy


KINDS = [
    "single_bone",
    "two_bones",
    "bone_chain",
    "multiple_influences",
    "empty_group",
    "zero_weight",
    "unassigned",
    "unnormalized",
    "tiny_weight",
    "non_deform",
    "non_bone_group",
    "locked_group",
    "shared_mesh",
    "multiple_armatures",
    "multiple_modifiers",
    "preserve_volume",
    "bone_envelopes",
    "mixed",
    "disabled_modifier",
    "transformed_armature",
    "humanoid",
    "membership_order",
    "pending_collision",
    "unsupported_modifier",
    "standalone",
]


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def link(obj):
    bpy.context.scene.collection.objects.link(obj)
    return obj


def strip_mesh(name: str, rings: int = 9, radius: float = 0.25):
    """Z 軸方向の筒。頂点順序はリングごと。"""
    vertices = []
    for ring in range(rings):
        z = ring * 0.25
        for corner in range(4):
            angle = corner * math.pi / 2
            vertices.append((radius * math.cos(angle), radius * math.sin(angle), z))
    faces = []
    for ring in range(rings - 1):
        for corner in range(4):
            a = ring * 4 + corner
            b = ring * 4 + (corner + 1) % 4
            faces.append((a, b, b + 4, a + 4))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    return mesh


def mesh_object(name: str, mesh=None):
    return link(bpy.data.objects.new(name, mesh or strip_mesh(f"{name}Mesh")))


def armature(name: str, specs):
    """specs: (name, head, tail, parent)"""
    data = bpy.data.armatures.new(f"{name}Data")
    obj = link(bpy.data.objects.new(name, data))
    bpy.context.view_layer.objects.active = obj
    obj.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    edits = {}
    for bone_name, head, tail, parent in specs:
        edit = data.edit_bones.new(bone_name)
        edit.head = head
        edit.tail = tail
        edits[bone_name] = edit
    for bone_name, _head, _tail, parent in specs:
        if parent is not None:
            edits[bone_name].parent = edits[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    obj.select_set(False)
    bpy.context.view_layer.objects.active = None
    for pose in obj.pose.bones:
        pose.rotation_mode = "XYZ"
    return obj


def chain(count: int, prefix: str = "Bone"):
    specs = []
    for index in range(count):
        head = (0.0, 0.0, index * 0.5)
        tail = (0.0, 0.0, (index + 1) * 0.5)
        specs.append((f"{prefix}{index}", head, tail, f"{prefix}{index - 1}" if index else None))
    return specs


def add_modifier(obj, rig, name: str = "Armature", **settings):
    modifier = obj.modifiers.new(name, "ARMATURE")
    modifier.object = rig
    for key, value in settings.items():
        setattr(modifier, key, value)
    return modifier


def ring_vertices(obj, ring: int) -> list[int]:
    return [ring * 4 + corner for corner in range(4)]


def rings_of(obj) -> int:
    return len(obj.data.vertices) // 4


def smooth_chain(obj, names: list[str]) -> None:
    groups = [obj.vertex_groups.new(name=name) for name in names]
    count = rings_of(obj)
    for ring in range(count):
        position = ring / max(1, count - 1) * (len(groups) - 1)
        lower = min(int(math.floor(position)), len(groups) - 1)
        upper = min(lower + 1, len(groups) - 1)
        fraction = position - lower
        members = ring_vertices(obj, ring)
        if upper == lower:
            groups[lower].add(members, 1.0, "REPLACE")
            continue
        groups[lower].add(members, 1.0 - fraction, "REPLACE")
        groups[upper].add(members, fraction, "REPLACE")


def _single_bone():
    rig = armature("SingleRig", chain(1))
    body = mesh_object("Body")
    body.vertex_groups.new(name="Bone0").add(list(range(len(body.data.vertices))), 1.0, "REPLACE")
    add_modifier(body, rig)


def _two_bones():
    rig = armature("TwoRig", chain(2))
    body = mesh_object("Body")
    smooth_chain(body, ["Bone0", "Bone1"])
    add_modifier(body, rig)


def _bone_chain():
    rig = armature("ChainRig", chain(4))
    body = mesh_object("Body")
    smooth_chain(body, [f"Bone{i}" for i in range(4)])
    add_modifier(body, rig)


def _multiple_influences():
    specs = chain(4) + [
        ("Side0", (0.3, 0.0, 0.0), (0.3, 0.0, 1.0), "Bone0"),
        ("Side1", (-0.3, 0.0, 0.5), (-0.3, 0.0, 1.5), "Bone1"),
    ]
    rig = armature("MultiRig", specs)
    body = mesh_object("Body")
    groups = [body.vertex_groups.new(name=spec[0]) for spec in specs]
    for vertex in body.data.vertices:
        index = vertex.index
        weights = [0.31, 0.22, 0.17, 0.13, 0.1, 0.07]
        for offset, group in enumerate(groups):
            value = weights[(offset + index) % len(weights)]
            group.add([index], value, "REPLACE")
    add_modifier(body, rig)


def _empty_group():
    rig = armature("EmptyRig", chain(2))
    body = mesh_object("Body")
    body.vertex_groups.new(name="EmptyFirst")
    smooth_chain(body, ["Bone0", "Bone1"])
    body.vertex_groups.new(name="EmptyLast")
    body.vertex_groups.active_index = 2
    add_modifier(body, rig)


def _zero_weight():
    rig = armature("ZeroRig", chain(2))
    body = mesh_object("Body")
    first = body.vertex_groups.new(name="Bone0")
    second = body.vertex_groups.new(name="Bone1")
    all_vertices = list(range(len(body.data.vertices)))
    first.add(all_vertices, 1.0, "REPLACE")
    second.add(all_vertices[:8], 0.0, "REPLACE")
    second.add(all_vertices[8:], 0.4, "REPLACE")
    add_modifier(body, rig)


def _unassigned():
    rig = armature("UnassignedRig", chain(2))
    body = mesh_object("Body")
    group = body.vertex_groups.new(name="Bone1")
    group.add(list(range(12, len(body.data.vertices))), 0.8, "REPLACE")
    add_modifier(body, rig)


def _unnormalized():
    rig = armature("UnnormalizedRig", chain(2))
    body = mesh_object("Body")
    first = body.vertex_groups.new(name="Bone0")
    second = body.vertex_groups.new(name="Bone1")
    first.add([0], 0.2, "REPLACE")
    second.add([0], 0.3, "REPLACE")
    first.add([1], 0.8, "REPLACE")
    second.add([1], 0.8, "REPLACE")
    rest = list(range(2, len(body.data.vertices)))
    first.add(rest, 0.6, "REPLACE")
    second.add(rest, 0.7, "REPLACE")
    add_modifier(body, rig)


def _tiny_weight():
    rig = armature("TinyRig", chain(2))
    body = mesh_object("Body")
    first = body.vertex_groups.new(name="Bone0")
    second = body.vertex_groups.new(name="Bone1")
    all_vertices = list(range(len(body.data.vertices)))
    first.add(all_vertices, 1.0, "REPLACE")
    second.add(all_vertices[:10], 1e-7, "REPLACE")
    second.add(all_vertices[10:20], 1e-12, "REPLACE")
    second.add(all_vertices[20:], 3.5e-5, "REPLACE")
    add_modifier(body, rig)


def _non_deform():
    rig = armature("NonDeformRig", chain(2))
    rig.data.bones["Bone1"].use_deform = False
    body = mesh_object("Body")
    smooth_chain(body, ["Bone0", "Bone1"])
    add_modifier(body, rig)


def _non_bone_group():
    rig = armature("NonBoneRig", chain(2))
    body = mesh_object("Body")
    mask = body.vertex_groups.new(name="Mask")
    mask.add(list(range(0, 20)), 0.5, "REPLACE")
    smooth_chain(body, ["Bone0", "Bone1"])
    add_modifier(body, rig, vertex_group="Mask", invert_vertex_group=True)


def _locked_group():
    rig = armature("LockedRig", chain(2))
    body = mesh_object("Body")
    smooth_chain(body, ["Bone0", "Bone1"])
    body.vertex_groups["Bone0"].lock_weight = True
    body.vertex_groups.active_index = 0
    add_modifier(body, rig)


def _shared_mesh():
    rig_a = armature("SharedRigA", chain(2))
    rig_b = armature("SharedRigB", chain(2))
    rig_b.location = (2.0, 0.0, 0.0)
    mesh = strip_mesh("SharedMesh")
    first = mesh_object("SharedA", mesh)
    smooth_chain(first, ["Bone0", "Bone1"])
    first.vertex_groups["Bone1"].lock_weight = True
    second = mesh_object("SharedB", mesh)
    second.location = (2.0, 0.0, 0.0)
    add_modifier(first, rig_a)
    add_modifier(second, rig_b, use_deform_preserve_volume=True, show_render=False)


def _multiple_armatures():
    rig_a = armature("RigA", chain(2))
    rig_b = armature("RigB", chain(2))
    rig_b.location = (0.0, 1.5, 0.0)
    body_a = mesh_object("BodyA")
    body_b = mesh_object("BodyB")
    body_b.location = (0.0, 1.5, 0.0)
    smooth_chain(body_a, ["Bone0", "Bone1"])
    smooth_chain(body_b, ["Bone1", "Bone0"])
    add_modifier(body_a, rig_a)
    add_modifier(body_b, rig_b)


def _multiple_modifiers():
    rig_a = armature("StackRigA", chain(2))
    rig_b = armature("StackRigB", chain(2))
    body = mesh_object("Body")
    smooth_chain(body, ["Bone0", "Bone1"])
    body.vertex_groups.new(name="Blend").add(list(range(len(body.data.vertices))), 0.5, "REPLACE")
    add_modifier(body, rig_a, "First")
    add_modifier(body, rig_b, "Second", use_multi_modifier=True, vertex_group="Blend")


def _preserve_volume():
    rig = armature("VolumeRig", chain(3))
    body = mesh_object("Body")
    smooth_chain(body, ["Bone0", "Bone1", "Bone2"])
    add_modifier(body, rig, use_deform_preserve_volume=True)
    other = mesh_object("LinearBody")
    other.location = (1.0, 0.0, 0.0)
    smooth_chain(other, ["Bone0", "Bone1", "Bone2"])
    add_modifier(other, rig, use_deform_preserve_volume=False)


def _envelopes(rig) -> None:
    for bone in rig.data.bones:
        bone.head_radius = 0.3
        bone.tail_radius = 0.3
        bone.envelope_distance = 0.4
        bone.envelope_weight = 0.8


def _bone_envelopes():
    rig = armature("EnvelopeRig", chain(3))
    _envelopes(rig)
    body = mesh_object("Body")
    add_modifier(body, rig, use_vertex_groups=False, use_bone_envelopes=True)


def _mixed():
    rig = armature("MixedRig", chain(3))
    _envelopes(rig)
    body = mesh_object("Body")
    smooth_chain(body, ["Bone0", "Bone1", "Bone2"])
    add_modifier(body, rig, use_vertex_groups=True, use_bone_envelopes=True)


def _disabled_modifier():
    rig = armature("DisabledRig", chain(2))
    body = mesh_object("Body")
    smooth_chain(body, ["Bone0", "Bone1"])
    add_modifier(
        body,
        rig,
        show_viewport=False,
        show_render=False,
        show_in_editmode=False,
        show_on_cage=False,
    )
    second = mesh_object("RenderOnly")
    second.location = (1.0, 0.0, 0.0)
    smooth_chain(second, ["Bone0", "Bone1"])
    add_modifier(second, rig, show_viewport=False, show_render=True, show_on_cage=True)


def _transformed_armature():
    rig = armature("TransformedRig", chain(3))
    rig.location = (1.0, -0.5, 0.25)
    rig.rotation_euler = (0.2, -0.3, 0.4)
    rig.scale = (1.2, 0.8, 1.1)
    body = mesh_object("Body")
    body.parent = rig
    smooth_chain(body, ["Bone0", "Bone1", "Bone2"])
    add_modifier(body, rig)


def _humanoid():
    specs = [
        ("Hips", (0.0, 0.0, 1.0), (0.0, 0.0, 1.2), None),
        ("Spine", (0.0, 0.0, 1.2), (0.0, 0.0, 1.6), "Hips"),
        ("Head", (0.0, 0.0, 1.6), (0.0, 0.0, 1.9), "Spine"),
        ("Arm.L", (0.1, 0.0, 1.5), (0.6, 0.0, 1.5), "Spine"),
        ("Arm.R", (-0.1, 0.0, 1.5), (-0.6, 0.0, 1.5), "Spine"),
        ("Leg.L", (0.1, 0.0, 1.0), (0.1, 0.0, 0.0), "Hips"),
        ("Leg.R", (-0.1, 0.0, 1.0), (-0.1, 0.0, 0.0), "Hips"),
    ]
    rig = armature("HumanoidRig", specs)
    vertices = []
    owners = []
    for bone_name, head, tail, _parent in specs:
        for step in range(3):
            t = step / 2
            base = tuple(head[i] + (tail[i] - head[i]) * t for i in range(3))
            for dx, dy in ((0.05, 0.0), (-0.05, 0.0), (0.0, 0.05)):
                vertices.append((base[0] + dx, base[1] + dy, base[2]))
                owners.append(bone_name)
    mesh = bpy.data.meshes.new("HumanoidMesh")
    faces = []
    for start in range(0, len(vertices) - 2, 3):
        faces.append((start, start + 1, start + 2))
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    body = mesh_object("Humanoid", mesh)
    groups = {name: body.vertex_groups.new(name=name) for name, *_ in specs}
    for index, owner in enumerate(owners):
        groups[owner].add([index], 0.85, "REPLACE")
        if owner != "Hips":
            groups["Hips"].add([index], 0.15, "REPLACE")
    add_modifier(body, rig, use_deform_preserve_volume=True)


def _membership_order():
    rig = armature("OrderRig", chain(3))
    body = mesh_object("Body")
    groups = [body.vertex_groups.new(name=f"Bone{i}") for i in range(3)]
    all_vertices = list(range(len(body.data.vertices)))
    groups[2].add(all_vertices, 0.2, "REPLACE")
    groups[0].add(all_vertices, 0.5, "REPLACE")
    groups[1].add(all_vertices, 0.3, "REPLACE")
    add_modifier(body, rig)


def _pending_collision():
    rig = armature("CollisionRig", chain(2))
    body = mesh_object("Body")
    smooth_chain(body, ["Bone0", "Bone1"])
    body["fbx_to_blender_pending_armature_modifiers"] = {"user_note": "keep", "count": 3}
    add_modifier(body, rig)


def _unsupported_modifier():
    rig = armature("UnsupportedRig", chain(2))
    body = mesh_object("Body")
    smooth_chain(body, ["Bone0", "Bone1"])
    subsurf = body.modifiers.new("Subsurf", "SUBSURF")
    subsurf.levels = 1
    add_modifier(body, rig)


def _standalone():
    rig = armature("StandaloneRig", chain(3))
    rig.location = (0.3, 0.1, 0.0)
    body = mesh_object("StandaloneBody")
    body.parent = rig
    smooth_chain(body, ["Bone0", "Bone1", "Bone2"])
    body.vertex_groups.new(name="Unused")
    body.vertex_groups["Bone2"].lock_weight = True
    add_modifier(body, rig, use_deform_preserve_volume=True)
    mesh = body.data
    uv = mesh.uv_layers.new(name="UVMap")
    for index, loop in enumerate(uv.data):
        loop.uv = ((index % 4) / 4.0, (index // 4) / 16.0)
    color = mesh.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    for item in color.data:
        item.color = (0.2, 0.4, 0.6, 1.0)
    image = bpy.data.images.new("StandaloneImage", width=4, height=4)
    image.pixels = [0.8, 0.3, 0.1, 1.0] * 16
    image.pack()
    material = bpy.data.materials.new("StandaloneMaterial")
    material.use_nodes = True
    nodes = material.node_tree.nodes
    bsdf = next(node for node in nodes if node.type == "BSDF_PRINCIPLED")
    tex = nodes.new("ShaderNodeTexImage")
    tex.image = image
    material.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    mesh.materials.append(material)
    attached = link(bpy.data.objects.new("StandaloneAttachment", None))
    attached.parent = rig
    attached.parent_type = "BONE"
    attached.parent_bone = "Bone2"


def build_perf(vertex_count: int, influences: int) -> None:
    bone_count = max(influences, 8)
    rig = armature("PerfRig", chain(bone_count))
    mesh = bpy.data.meshes.new("PerfMesh")
    vertices = [((index % 100) * 0.01, (index // 100) * 0.01, (index % 7) * 0.1) for index in range(vertex_count)]
    mesh.from_pydata(vertices, [], [])
    mesh.update()
    body = link(bpy.data.objects.new("PerfBody", mesh))
    groups = [body.vertex_groups.new(name=f"Bone{i}") for i in range(bone_count)]
    # 影響数を一定にし、値は数種類に分ける。
    for slot in range(influences):
        buckets: dict[tuple[int, float], list[int]] = {}
        for index in range(vertex_count):
            group_index = (index + slot) % bone_count
            value = round(0.1 + 0.05 * ((index + slot) % 6), 2)
            buckets.setdefault((group_index, value), []).append(index)
        for (group_index, value), members in buckets.items():
            groups[group_index].add(members, value, "REPLACE")
    add_modifier(body, rig)
    bpy.context.view_layer.update()


def build_kind(kind: str) -> None:
    builders = {name: globals()[f"_{name}"] for name in KINDS}
    builders[kind]()
    bpy.context.view_layer.update()


def export_fbx(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    result = bpy.ops.export_scene.fbx(
        filepath=str(path),
        use_selection=False,
        object_types={"MESH", "ARMATURE", "EMPTY"},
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
    parsed = parser.parse_args(blender_args())
    clear_scene()
    build_kind(parsed.kind)
    if parsed.output:
        export_fbx(Path(parsed.output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
