"""アーマチュア IR、検証、抽出、生成の単体テスト。"""

from __future__ import annotations

import copy
import math
from types import SimpleNamespace

import pytest
from extraction_fakes import FakeObject
from fake_bpy import run_generated
from ir_builders import armature_hierarchy, mesh_object, triangle_mesh

from fbx_to_blender_python.extractors.bone import roll_from_matrix
from fbx_to_blender_python.extractors.scene import SceneExtractor
from fbx_to_blender_python.generators import PythonScriptGenerator
from fbx_to_blender_python.generators.hierarchy import ARMATURE, plan_objects
from fbx_to_blender_python.generators.script import collect_diagnostics
from fbx_to_blender_python.schema import (
    ArmatureData,
    ArmatureModifierData,
    BoneCollectionData,
    BoneData,
    BoneParentReference,
    ModifierData,
    PoseBoneData,
    SceneData,
    SkinningGroupReference,
    SkinningReference,
)
from fbx_to_blender_python.serialization import scene_from_json, scene_to_json
from fbx_to_blender_python.validator import validate_scene


def _codes(result, severity: str) -> list[str]:
    return [issue.code for issue in result.issues if issue.severity == severity]


def _scene() -> SceneData:
    armature, armature_obj = armature_hierarchy()
    armature.extracted = True
    armature.object_ids = [armature_obj.object_id]
    body = mesh_object(index=1, name="Body", mesh_id="mesh-0000", parent_id=armature_obj.object_id)
    return SceneData(objects=[armature_obj, body], meshes=[triangle_mesh()], armatures=[armature])


def test_armature_ir_roundtrip() -> None:
    scene = _scene()
    armature = scene.armatures[0]
    bone = armature.bones[0]
    bone.length = 1.0
    bone.inherit_scale = "NONE"
    bone.head_radius = 0.2
    bone.settings = {"display_type": "STICK"}
    bone.bbone = {"bbone_segments": 3}
    bone.color = {"palette": "THEME02"}
    bone.custom_properties = {"tag": "root", "values": [1, 2.5]}
    armature.collections = [
        BoneCollectionData(collection_id="bcol-0000", name="Main", bone_ids=[bone.bone_id], is_solo=True)
    ]
    armature.active_collection_id = "bcol-0000"
    armature.display_type = "BBONE"
    armature.pose_position = "REST"
    rig, body = scene.objects
    rig.pose_bones = [PoseBoneData(bone_id=bone.bone_id, rotation_mode="XYZ", lock_location=(True, False, False))]
    rig.armature_object = {"show_in_front": True}
    body.bone_parent = BoneParentReference(
        parent_object_id=rig.object_id, parent_bone_id=bone.bone_id, parent_bone_name=bone.name, head_tail_factor=0.0
    )
    body.modifiers = [
        ModifierData(
            name="Armature",
            modifier_type="ARMATURE",
            armature=ArmatureModifierData(armature_object_id=rig.object_id, armature_id=armature.armature_id),
        )
    ]
    body.skinning_references = [
        SkinningReference(
            armature_object_id=rig.object_id,
            armature_id=armature.armature_id,
            vertex_groups=[SkinningGroupReference(index=0, group_name="Root", bone_id=bone.bone_id)],
        )
    ]
    restored = scene_from_json(scene_to_json(scene))
    assert restored == scene
    assert validate_scene(restored).ok


def test_legacy_armature_json_is_readable() -> None:
    scene = _scene()
    payload = scene_to_json(scene)
    import json

    data = json.loads(payload)
    for armature in data["armatures"]:
        for key in ("extracted", "object_ids", "collections", "display_type", "settings", "custom_properties"):
            armature.pop(key, None)
        for bone in armature["bones"]:
            for key in ("length", "inherit_scale", "settings", "bbone", "color", "custom_properties", "unsupported"):
                bone.pop(key, None)
    for obj in data["objects"]:
        for key in ("bone_parent", "pose_bones", "armature_object", "skinning_references"):
            obj.pop(key, None)
    restored = scene_from_json(json.dumps(data))
    assert restored.armatures[0].extracted is None
    assert restored.armatures[0].bones[0].length is None
    assert restored.objects[0].pose_bones is None
    assert validate_scene(restored).ok


def test_validation_does_not_modify_ir() -> None:
    scene = _scene()
    before = copy.deepcopy(scene)
    validate_scene(scene)
    assert scene == before


def test_duplicate_and_cross_armature_bones() -> None:
    scene = _scene()
    other = ArmatureData(
        armature_id="armature-0001",
        name="Other",
        bones=[BoneData(bone_id="bone-0100", name="X", parent_id=scene.armatures[0].bones[0].bone_id)],
        extracted=True,
    )
    scene.armatures.append(other)
    result = validate_scene(scene)
    assert "CROSS_ARMATURE_BONE_REFERENCE" in _codes(result, "ERROR")

    scene = _scene()
    scene.armatures.append(copy.deepcopy(scene.armatures[0]))
    result = validate_scene(scene)
    duplicates = [issue for issue in result.errors if issue.code == "DUPLICATE_ID"]
    assert duplicates


def test_bone_cycle_and_self_reference() -> None:
    scene = _scene()
    bones = scene.armatures[0].bones
    bones[0].parent_id = bones[0].bone_id
    assert "BONE_HIERARCHY_CYCLE" in _codes(validate_scene(scene), "ERROR")
    scene = _scene()
    bones = scene.armatures[0].bones
    bones[0].parent_id = bones[1].bone_id
    bones[1].parent_id = bones[0].bone_id
    assert "BONE_HIERARCHY_CYCLE" in _codes(validate_scene(scene), "ERROR")


def test_bone_geometry_validation() -> None:
    scene = _scene()
    bone = scene.armatures[0].bones[0]
    bone.head = (0.0, 0.0)  # type: ignore[assignment]
    assert "INVALID_BONE_VECTOR" in _codes(validate_scene(scene), "ERROR")

    scene = _scene()
    bone = scene.armatures[0].bones[0]
    bone.tail = (0.0, float("nan"), 0.0)
    assert "NON_FINITE_BONE" in _codes(validate_scene(scene), "ERROR")

    scene = _scene()
    bone = scene.armatures[0].bones[0]
    bone.tail = bone.head
    assert "ZERO_LENGTH_BONE" in _codes(validate_scene(scene), "ERROR")

    scene = _scene()
    bone = scene.armatures[0].bones[0]
    bone.head = (0.0, 0.0, 0.0)
    bone.tail = (0.0, 1.0e-6, 0.0)
    result = validate_scene(scene)
    assert "ZERO_LENGTH_BONE" not in _codes(result, "ERROR")
    assert "BONE_TOO_SHORT" in _codes(result, "WARNING")

    scene = _scene()
    bone = scene.armatures[0].bones[0]
    bone.head = (0.0, 0.0, 0.0)
    bone.tail = (0.0, 1.0e-4, 0.0)
    result = validate_scene(scene)
    assert result.ok
    assert "BONE_TOO_SHORT" not in _codes(result, "WARNING")


def test_invalid_bone_matrix() -> None:
    scene = _scene()
    bone = scene.armatures[0].bones[0]
    bone.matrix_local = (
        (2.0, 0.0, 0.0, 0.0),
        (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    )
    assert "INVALID_BONE_MATRIX" in _codes(validate_scene(scene), "ERROR")

    scene = _scene()
    bone = scene.armatures[0].bones[0]
    bone.matrix_local = (
        (1.0, 0.0, 0.0, 5.0),
        (0.0, 1.0, 0.0, 0.0),
        (0.0, 0.0, 1.0, 0.0),
        (0.0, 0.0, 0.0, 1.0),
    )
    assert "INVALID_BONE_MATRIX" in _codes(validate_scene(scene), "ERROR")


def test_invalid_collection_modifier_and_parenting() -> None:
    scene = _scene()
    armature = scene.armatures[0]
    armature.collections = [
        BoneCollectionData(collection_id="bcol-0000", name="A", parent_id="bcol-0001", bone_ids=["bone-9999"]),
        BoneCollectionData(collection_id="bcol-0001", name="B", parent_id="bcol-0000"),
    ]
    body = scene.objects[1]
    body.modifiers = [
        ModifierData(
            name="Armature",
            modifier_type="ARMATURE",
            armature=ArmatureModifierData(armature_object_id="object-9999", armature_id="armature-9999"),
        )
    ]
    body.bone_parent = BoneParentReference(parent_object_id=scene.objects[0].object_id, parent_bone_id="bone-9999")
    errors = _codes(validate_scene(scene), "ERROR")
    assert "INVALID_BONE_COLLECTION_REFERENCE" in errors
    assert "BONE_COLLECTION_CYCLE" in errors
    assert "MISSING_MODIFIER_ARMATURE" in errors
    assert "MISSING_BONE_PARENT" in errors


def test_generated_armature_restores_bones_and_parenting(capsys) -> None:
    scene = _scene()
    rig, body = scene.objects
    armature = scene.armatures[0]
    armature.collections = [
        BoneCollectionData(
            collection_id="bcol-0000", name="Main", bone_ids=[bone.bone_id for bone in armature.bones]
        )
    ]
    rig.pose_bones = [
        PoseBoneData(bone_id=armature.bones[0].bone_id, rotation_mode="XYZ")
    ]
    body.bone_parent = BoneParentReference(
        parent_object_id=rig.object_id,
        parent_bone_id=armature.bones[1].bone_id,
        parent_bone_name=armature.bones[1].name,
    )
    body.modifiers = [
        ModifierData(
            name="Armature",
            modifier_type="ARMATURE",
            armature=ArmatureModifierData(
                armature_object_id=rig.object_id,
                armature_id=armature.armature_id,
                use_bone_envelopes=True,
            ),
        )
    ]
    plans = plan_objects(scene)
    assert plans[rig.object_id].action == ARMATURE
    codes = [item.code for item in collect_diagnostics(scene)]
    assert "ARMATURES_NOT_RESTORED" not in codes
    assert "SKINNING_WEIGHTS_NOT_RESTORED" in codes
    namespace, fake = run_generated(PythonScriptGenerator().generate(scene))
    objects = {obj["fbx_to_blender_object_id"]: obj for obj in fake.data.objects}
    rebuilt = objects[rig.object_id]
    assert rebuilt.type == "ARMATURE"
    assert [bone.name for bone in rebuilt.data.bones] == [bone.name for bone in armature.bones]
    assert rebuilt.data.bones[1].parent_name == armature.bones[0].name
    assert rebuilt.data.bones[1].use_connect is True
    assert rebuilt.data.collections[0].name == "Main"
    child = objects[body.object_id]
    assert child.parent is rebuilt
    assert child.parent_type == "BONE"
    assert child.parent_bone == armature.bones[1].name
    modifier = child.modifiers[0]
    assert modifier.object is rebuilt
    assert modifier.use_bone_envelopes is True
    assert modifier.show_viewport is False
    assert len(fake.data.armatures) >= 1
    output = capsys.readouterr().out
    assert "ARMATURE_RESTORE_FAILED" not in output


def test_custom_properties_are_embedded_as_literals() -> None:
    scene = _scene()
    scene.armatures[0].custom_properties = {"expr": "__import__('os').system('x')"}
    source = PythonScriptGenerator().generate(scene)
    assert repr("__import__('os').system('x')") in source
    assert "eval(" not in source
    assert "exec(" not in source


def test_roll_from_matrix_fallback() -> None:
    identity = [[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]]
    assert abs(roll_from_matrix(identity)) < 1e-9
    angle = 0.7
    c, s = math.cos(angle), math.sin(angle)
    # +Y 方向のボーンを Y 軸周りに angle 回転した行列。
    rolled = [[c, 0.0, s, 0.0], [0.0, 1.0, 0.0, 0.0], [-s, 0.0, c, 0.0], [0.0, 0.0, 0.0, 1.0]]
    assert abs(roll_from_matrix(rolled) - angle) < 1e-9


class _FakeBone:
    def __init__(self, name, head, tail, parent=None):
        self.name = name
        self.head_local = head
        self.tail_local = tail
        self.parent = parent
        direction = [tail[i] - head[i] for i in range(3)]
        length = math.sqrt(sum(v * v for v in direction))
        y = [v / length for v in direction]
        self.length = length
        self.matrix_local = [
            [1.0, y[0], 0.0, head[0]],
            [0.0, y[1], 0.0, head[1]],
            [0.0, y[2], 1.0, head[2]],
            [0.0, 0.0, 0.0, 1.0],
        ]
        self.use_connect = parent is not None
        self.use_deform = True
        self.inherit_scale = "FULL"

    def keys(self):
        return []


def test_extractor_reads_fake_armature() -> None:
    root = _FakeBone("Root", (0.0, 0.0, 0.0), (0.0, 1.0, 0.0))
    child = _FakeBone("Child", (0.0, 1.0, 0.0), (0.0, 2.0, 0.0), parent=root)
    data = SimpleNamespace(name="RigData", bones=[root, child], display_type="OCTAHEDRAL", show_names=False)
    rig = FakeObject("Rig", "ARMATURE", data=data)
    shared = FakeObject("RigShared", "ARMATURE", data=data)
    body = FakeObject(
        "Body",
        "MESH",
        data=None,
        parent=rig,
        modifiers=[SimpleNamespace(name="Armature", type="ARMATURE", object=rig)],
        vertex_groups=[SimpleNamespace(name="Child", index=0)],
    )
    body.parent_type = "BONE"
    body.parent_bone = "Child"
    scene = SceneExtractor().extract_objects([rig, shared, body])
    assert len(scene.armatures) == 1
    armature = scene.armatures[0]
    assert armature.extracted is True
    assert len(armature.object_ids) == 2
    assert [bone.name for bone in armature.bones] == ["Root", "Child"]
    assert armature.bones[1].parent_id == armature.bones[0].bone_id
    by_name = {obj.name: obj for obj in scene.objects}
    assert by_name["Body"].bone_parent.parent_bone_id == armature.bones[1].bone_id
    assert by_name["Body"].modifiers[0].armature.armature_object_id == by_name["Rig"].object_id
    assert by_name["Body"].skinning_references[0].vertex_groups[0].bone_id == armature.bones[1].bone_id
    assert "ARMATURE_DETAILS_NOT_EXTRACTED" not in {item.code for item in scene.diagnostics}


@pytest.mark.parametrize("legacy", [True])
def test_legacy_stub_is_not_restored(legacy: bool) -> None:
    scene = _scene()
    armature = scene.armatures[0]
    armature.extracted = None
    armature.bones = []
    armature.unsupported = {"bones": {"status": "NOT_EXTRACTED", "present": True}}
    plans = plan_objects(scene)
    assert plans[scene.objects[0].object_id].action != ARMATURE
