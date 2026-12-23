"""Transform と親子関係のテスト用の独自モデルを Blender 内で生成する。

第三者モデルは使わない。生成した FBX は一時ディレクトリへ書き出す。
"""

from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path

import bpy
from mathutils import Euler, Matrix, Quaternion


KINDS = ["transforms", "hierarchy", "unsupported_hierarchy", "special_parenting"]
EULER_MODES = ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX")


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", required=True, choices=KINDS)
    parser.add_argument("--output")
    parser.add_argument("--keep-scene", action="store_true")
    return parser.parse_args(blender_args())


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def link_object(obj: bpy.types.Object) -> bpy.types.Object:
    bpy.context.collection.objects.link(obj)
    return obj


def tetra_mesh(name: str) -> bpy.types.Mesh:
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(
        [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)],
        [],
        [(0, 2, 1), (0, 1, 3), (1, 2, 3), (2, 0, 3)],
    )
    mesh.update()
    return mesh


def add_mesh(name: str, mesh: bpy.types.Mesh | None = None) -> bpy.types.Object:
    return link_object(bpy.data.objects.new(name, mesh or tetra_mesh(f"{name}Mesh")))


def add_empty(name: str) -> bpy.types.Object:
    return link_object(bpy.data.objects.new(name, None))


def add_armature(name: str) -> bpy.types.Object:
    data = bpy.data.armatures.new(f"{name}Data")
    obj = link_object(bpy.data.objects.new(name, data))
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    bone = data.edit_bones.new("Root")
    bone.head = (0.0, 0.0, 0.0)
    bone.tail = (0.0, 0.0, 1.0)
    bpy.ops.object.mode_set(mode="OBJECT")
    return obj


def set_euler(obj, mode: str, values) -> None:
    obj.rotation_mode = mode
    obj.rotation_euler = Euler(values, mode)


def parent(child, owner, inverse: Matrix | None = None) -> None:
    child.parent = owner
    if inverse is not None:
        child.matrix_parent_inverse = inverse


def _build_transforms() -> None:
    add_mesh("Origin")

    moved = add_mesh("Moved")
    moved.location = (1.25, -2.5, 0.75)

    euler = add_mesh("EulerXYZ")
    set_euler(euler, "XYZ", (0.3, -0.4, 0.5))

    for index, mode in enumerate(EULER_MODES):
        obj = add_mesh(f"Euler_{mode}")
        obj.location = (index * 1.5, 3.0, 0.0)
        set_euler(obj, mode, (0.7, 0.2, -1.1))
        obj.scale = (1.0, 1.5, 0.8)

    quat = add_mesh("Quaternion")
    quat.rotation_mode = "QUATERNION"
    quat.rotation_quaternion = Quaternion((0.8, 0.2, -0.4, 0.4)).normalized()
    quat.location = (-2.0, 0.0, 1.0)

    negated = add_mesh("QuaternionNegated")
    negated.rotation_mode = "QUATERNION"
    q = Quaternion((0.6, -0.3, 0.5, 0.2)).normalized()
    negated.rotation_quaternion = (-q.w, -q.x, -q.y, -q.z)

    axis = add_mesh("AxisAngle")
    axis.rotation_mode = "AXIS_ANGLE"
    axis.rotation_axis_angle = (1.3, 0.3, -0.5, 0.8)
    axis.location = (0.0, -3.0, 0.0)

    uniform = add_mesh("UniformScale")
    uniform.scale = (2.5, 2.5, 2.5)

    nonuniform = add_mesh("NonUniformScale")
    nonuniform.scale = (2.0, 0.5, 1.25)
    set_euler(nonuniform, "ZXY", (0.1, 0.9, 0.3))

    negative = add_mesh("NegativeScale")
    negative.scale = (-1.0, 1.0, -2.0)
    negative.location = (4.0, -1.0, 0.5)


def _build_hierarchy() -> None:
    shared = tetra_mesh("SharedMesh")

    # 2 階層: MESH を親とする MESH
    mesh_parent = add_mesh("MeshParent")
    mesh_parent.location = (0.0, 0.0, 1.0)
    mesh_child = add_mesh("MeshChild")
    parent(mesh_child, mesh_parent)
    mesh_child.location = (1.0, 0.0, 0.0)

    # 3 階層以上: EMPTY -> EMPTY -> MESH -> MESH
    root = add_empty("RootEmpty")
    root.empty_display_type = "CUBE"
    root.empty_display_size = 1.75
    root.location = (3.0, 2.0, -1.0)
    set_euler(root, "XYZ", (0.0, 0.0, math.pi / 3.0))
    mid = add_empty("MidEmpty")
    parent(mid, root)
    mid.location = (0.0, 1.0, 0.5)
    mid.rotation_mode = "QUATERNION"
    mid.rotation_quaternion = Quaternion((0.9, 0.1, 0.3, -0.2)).normalized()
    branch = add_mesh("BranchMesh", shared)
    parent(branch, mid)
    set_euler(branch, "YZX", (0.4, -0.2, 0.6))
    leaf = add_mesh("LeafMesh", shared)
    parent(leaf, branch)
    leaf.location = (0.2, 0.3, 0.4)
    leaf.scale = (0.5, 0.5, 0.5)

    # 複数の子、回転した親、非均一スケールの親
    scaled = add_empty("ScaledRotatedParent")
    scaled.location = (-4.0, 0.0, 0.0)
    set_euler(scaled, "XZY", (0.5, 0.3, -0.8))
    scaled.scale = (2.0, 0.5, 1.5)
    for index in range(3):
        child = add_mesh(f"ScaledChild{index}", shared)
        parent(child, scaled)
        child.location = (index * 0.7, -0.4 * index, 0.3)
        set_euler(child, "ZYX", (0.2 * index, 0.1, -0.3))
        child.scale = (1.0, -1.0 if index == 1 else 1.0, 1.2)

    # 非単位の matrix_parent_inverse
    inverse_parent = add_empty("InverseParent")
    inverse_parent.location = (0.0, 5.0, 0.0)
    set_euler(inverse_parent, "XYZ", (0.2, 0.0, 0.4))
    inverse_child = add_mesh("InverseChild")
    inverse = Matrix.LocRotScale(
        (-1.5, 0.75, 2.0),
        Euler((0.3, -0.6, 0.1), "XYZ"),
        (1.2, 0.8, 1.0),
    )
    parent(inverse_child, inverse_parent, inverse)
    inverse_child.location = (0.5, 0.5, -0.5)
    inverse_child.rotation_mode = "AXIS_ANGLE"
    inverse_child.rotation_axis_angle = (0.9, 0.0, 1.0, 0.0)
    inverse_grandchild = add_mesh("InverseGrandchild", shared)
    parent(
        inverse_grandchild,
        inverse_child,
        Matrix.Translation((0.25, -0.5, 1.0)) @ Matrix.Rotation(0.4, 4, "Z"),
    )
    inverse_grandchild.scale = (-1.0, 2.0, 1.0)

    # 複数のルート: 共有メッシュを持つ別ルート
    other_root = add_mesh("OtherRoot", shared)
    other_root.location = (6.0, -6.0, 2.0)
    other_root.rotation_mode = "QUATERNION"
    other_root.rotation_quaternion = Quaternion((0.0, 1.0, 0.0, 0.0))
    other_root.scale = (1.0, 3.0, -0.5)


def _build_unsupported_hierarchy() -> None:
    armature = add_armature("Rig")
    armature.location = (1.0, 0.0, 0.0)
    set_euler(armature, "XYZ", (0.0, 0.3, 0.0))
    body = add_mesh("Body")
    parent(body, armature)
    body.location = (0.0, 0.0, 1.0)

    camera = link_object(bpy.data.objects.new("Cam", bpy.data.cameras.new("CamData")))
    parent(camera, body)
    camera.location = (0.0, -2.0, 0.0)
    camera_child = add_mesh("CamChild")
    parent(camera_child, camera)
    camera_child.scale = (2.0, 1.0, 1.0)

    light = link_object(bpy.data.objects.new("Lamp", bpy.data.lights.new("LampData", type="POINT")))
    light.location = (5.0, 5.0, 5.0)


def _build_special_parenting() -> None:
    armature = add_armature("BoneRig")
    bone_child = add_mesh("BoneChild")
    bone_child.parent = armature
    bone_child.parent_type = "BONE"
    bone_child.parent_bone = "Root"
    bone_child.location = (0.5, 0.0, 0.0)

    delta = add_mesh("DeltaObject")
    delta.location = (1.0, 0.0, 0.0)
    delta.delta_location = (0.0, 2.0, 0.0)


def build_kind(kind: str) -> None:
    builders = {
        "transforms": _build_transforms,
        "hierarchy": _build_hierarchy,
        "unsupported_hierarchy": _build_unsupported_hierarchy,
        "special_parenting": _build_special_parenting,
    }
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
    parsed = parse_args()
    if not parsed.keep_scene:
        clear_scene()
    build_kind(parsed.kind)
    if parsed.output:
        export_fbx(Path(parsed.output))
        print(f"exported {parsed.kind} -> {parsed.output}")
    else:
        print(f"built {parsed.kind}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
