"""インポーター統合テスト用の独自 FBX を Blender 内で生成する。"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import bpy


def blender_args() -> list[str]:
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1 :]
    return []


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", required=True, choices=["single", "multi", "armature", "materials", "misc"])
    parser.add_argument("--output", required=True)
    return parser.parse_args(blender_args())


def clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def add_cube(name: str, location: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name + "Mesh")
    mesh.from_pydata(
        [
            (-1.0, -1.0, -1.0),
            (1.0, -1.0, -1.0),
            (1.0, 1.0, -1.0),
            (-1.0, 1.0, -1.0),
            (-1.0, -1.0, 1.0),
            (1.0, -1.0, 1.0),
            (1.0, 1.0, 1.0),
            (-1.0, 1.0, 1.0),
        ],
        [],
        [
            (0, 1, 2, 3),
            (4, 7, 6, 5),
            (0, 4, 5, 1),
            (1, 5, 6, 2),
            (2, 6, 7, 3),
            (3, 7, 4, 0),
        ],
    )
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = location
    bpy.context.collection.objects.link(obj)
    return obj


def add_material(obj: bpy.types.Object, name: str) -> None:
    material = bpy.data.materials.new(name=name)
    material.diffuse_color = (0.8, 0.3, 0.2, 1.0)
    obj.data.materials.append(material)


def build_single() -> set[str]:
    add_cube("SingleCube")
    return {"MESH"}


def build_multi() -> set[str]:
    parent = add_cube("ParentCube")
    child = add_cube("ChildCube", location=(0.0, 0.0, 2.0))
    child.parent = parent
    add_cube("SiblingCube", location=(3.0, 0.0, 0.0))
    return {"MESH"}


def build_armature() -> set[str]:
    arm_data = bpy.data.armatures.new("ImportArmatureData")
    arm_obj = bpy.data.objects.new("ImportArmature", arm_data)
    bpy.context.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    bpy.ops.object.mode_set(mode="EDIT")
    root = arm_data.edit_bones.new("RootBone")
    root.head = (0.0, 0.0, 0.0)
    root.tail = (0.0, 0.0, 1.0)
    child = arm_data.edit_bones.new("ChildBone")
    child.head = (0.0, 0.0, 1.0)
    child.tail = (0.0, 0.0, 2.0)
    child.parent = root
    bpy.ops.object.mode_set(mode="OBJECT")
    mesh = add_cube("SkinnedCube")
    mesh.parent = arm_obj
    return {"ARMATURE", "MESH"}


def build_materials() -> set[str]:
    cube = add_cube("MaterialCube")
    add_material(cube, "ImportMat")
    return {"MESH"}


def build_misc() -> set[str]:
    empty = bpy.data.objects.new("ImportEmpty", None)
    bpy.context.collection.objects.link(empty)
    camera = bpy.data.objects.new("ImportCamera", bpy.data.cameras.new("ImportCameraData"))
    bpy.context.collection.objects.link(camera)
    light = bpy.data.objects.new("ImportLight", bpy.data.lights.new("ImportLightData", type="POINT"))
    bpy.context.collection.objects.link(light)
    return {"EMPTY", "CAMERA", "LIGHT"}


def export_fbx(path: Path, object_types: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    result = bpy.ops.export_scene.fbx(
        filepath=str(path),
        use_selection=False,
        object_types=object_types,
        add_leaf_bones=False,
        bake_space_transform=False,
        axis_forward="-Z",
        axis_up="Y",
    )
    if "FINISHED" not in result:
        raise RuntimeError(f"FBX export failed: {result}")


def main() -> int:
    parsed = parse_args()
    clear_scene()
    builders = {
        "single": build_single,
        "multi": build_multi,
        "armature": build_armature,
        "materials": build_materials,
        "misc": build_misc,
    }
    object_types = builders[parsed.kind]()
    export_fbx(Path(parsed.output), object_types)
    print(f"exported {parsed.kind} -> {parsed.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
