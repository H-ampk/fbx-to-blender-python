"""頂点グループとウェイトの IR、検証、抽出、生成の単体テスト。"""

from __future__ import annotations

import copy
import json
import math
from types import SimpleNamespace

import pytest
from extraction_fakes import FakeObject, cube_mesh
from fake_bpy import run_generated
from ir_builders import armature_hierarchy, mesh_object, triangle_mesh

from fbx_to_blender_python.extractors.scene import SceneExtractor
from fbx_to_blender_python.generators import PythonScriptGenerator
from fbx_to_blender_python.generators.helpers import GenerationError
from fbx_to_blender_python.generators.script import collect_diagnostics
from fbx_to_blender_python.generators.weight import weight_batches
from fbx_to_blender_python.schema import (
    ArmatureModifierData,
    ModifierData,
    ObjectData,
    SceneData,
    SkinningGroupReference,
    SkinningReference,
    VertexGroupData,
    WeightData,
)
from fbx_to_blender_python.serialization import scene_from_json, scene_to_json
from fbx_to_blender_python.validator import validate_scene


def _codes(result, severity: str) -> list[str]:
    return [issue.code for issue in result.issues if issue.severity == severity]


def _scene(*, extracted: bool = True) -> SceneData:
    armature, rig = armature_hierarchy()
    armature.extracted = True
    armature.object_ids = [rig.object_id]
    root, tip = armature.bones[0], armature.bones[1]
    body = mesh_object(index=1, name="Body", mesh_id="mesh-0000", parent_id=rig.object_id)
    body.vertex_groups = [
        VertexGroupData(
            group_id="vgroup-0000",
            group_name=root.name,
            bone_name=root.name,
            weights=[WeightData(0, 0.2), WeightData(1, 0.0), WeightData(2, 1e-9)],
            index=0,
            lock_weight=True,
        ),
        VertexGroupData(group_id="vgroup-0001", group_name="Empty", index=1, lock_weight=False),
        VertexGroupData(
            group_id="vgroup-0002",
            group_name=tip.name,
            bone_name=tip.name,
            weights=[WeightData(0, 0.3), WeightData(2, 0.8)],
            index=2,
            lock_weight=False,
        ),
    ]
    body.active_vertex_group = 2
    if extracted:
        body.unsupported["weights"] = {"status": "EXTRACTED", "present": True, "group_count": 3, "complete": True}
    body.modifiers = [
        ModifierData(
            name="Armature",
            modifier_type="ARMATURE",
            armature=ArmatureModifierData(
                armature_object_id=rig.object_id,
                armature_id=armature.armature_id,
                vertex_group="Empty",
                vertex_group_id="vgroup-0001",
                show_viewport=True,
                show_render=False,
                show_in_editmode=False,
            ),
        )
    ]
    body.skinning_references = [
        SkinningReference(
            armature_object_id=rig.object_id,
            armature_id=armature.armature_id,
            modifier_name="Armature",
            vertex_groups=[
                SkinningGroupReference(index=0, group_name=root.name, bone_id=root.bone_id, bone_name=root.name, group_id="vgroup-0000"),
                SkinningGroupReference(index=1, group_name="Empty", group_id="vgroup-0001"),
                SkinningGroupReference(index=2, group_name=tip.name, bone_id=tip.bone_id, bone_name=tip.name, group_id="vgroup-0002"),
            ],
            weights_extracted=extracted,
        )
    ]
    return SceneData(objects=[rig, body], meshes=[triangle_mesh()], armatures=[armature])


def _run(scene: SceneData):
    namespace, fake = run_generated(PythonScriptGenerator().generate(scene))
    objects = {obj["fbx_to_blender_object_id"]: obj for obj in fake.data.objects}
    return namespace, objects


def test_weight_ir_roundtrip_keeps_values() -> None:
    scene = _scene()
    scene.meshes[0].weight_membership_order = [[2, 0], [0], [0, 2]]
    restored = scene_from_json(scene_to_json(scene))
    assert restored == scene
    body = restored.objects[1]
    assert [(item.vertex_index, item.weight) for item in body.vertex_groups[0].weights] == [(0, 0.2), (1, 0.0), (2, 1e-9)]
    assert body.vertex_groups[1].weights == []
    assert body.active_vertex_group == 2


def test_legacy_vertex_group_json_is_readable() -> None:
    scene = _scene()
    payload = json.loads(scene_to_json(scene))
    body = payload["objects"][1]
    body.pop("active_vertex_group")
    for group in body["vertex_groups"]:
        group.pop("index")
        group.pop("lock_weight")
    body["modifiers"][0]["armature"].pop("vertex_group_id")
    for item in body["skinning_references"][0]["vertex_groups"]:
        item.pop("group_id")
    payload["meshes"][0].pop("weight_membership_order")
    restored = scene_from_json(json.dumps(payload))
    assert restored.objects[1].active_vertex_group is None
    assert restored.objects[1].vertex_groups[0].index is None
    assert validate_scene(restored).ok
    _namespace, objects = _run(restored)
    rebuilt = objects[restored.objects[1].object_id]
    assert [group.name for group in rebuilt.vertex_groups] == [group.group_name for group in scene.objects[1].vertex_groups]


def test_validator_reports_invalid_weights_without_mutation() -> None:
    scene = _scene()
    body = scene.objects[1]
    body.vertex_groups[0].weights.append(WeightData(0, 0.5))
    body.vertex_groups[0].weights.append(WeightData(9, 0.5))
    body.vertex_groups[2].weights.append(WeightData(1, math.nan))
    body.vertex_groups[1].group_name = body.vertex_groups[0].group_name
    body.vertex_groups[2].index = 7
    before = copy.deepcopy(scene)
    result = validate_scene(scene)
    errors = _codes(result, "ERROR")
    warnings = _codes(result, "WARNING")
    assert "INVALID_VERTEX_INDEX" in errors
    assert "VERTEX_WEIGHT_OUT_OF_RANGE" in errors
    assert "DUPLICATE_VERTEX_GROUP_NAME" in errors
    assert "INVALID_VERTEX_GROUP_INDEX" in errors
    assert "VERTEX_WEIGHT_DUPLICATE" in warnings
    assert "VERTEX_WEIGHT_SUM_NOT_NORMALIZED" in warnings
    assert repr(scene) == repr(before)


def test_validator_reports_bad_references() -> None:
    scene = _scene()
    body = scene.objects[1]
    body.modifiers[0].armature.vertex_group_id = "vgroup-9999"
    body.skinning_references[0].vertex_groups[0].group_id = "vgroup-9998"
    body.skinning_references[0].modifier_name = "Missing"
    body.skinning_references[0].vertex_groups[2].bone_id = "bone-9999"
    errors = _codes(validate_scene(scene), "ERROR")
    assert errors.count("VERTEX_GROUP_REFERENCE_INVALID") >= 2
    assert "INVALID_SKINNING_MODIFIER" in errors
    assert "INVALID_SKINNING_REFERENCE" in errors


def test_unnormalized_weights_are_only_warnings() -> None:
    scene = _scene()
    result = validate_scene(scene)
    assert result.ok
    assert "VERTEX_WEIGHT_SUM_NOT_NORMALIZED" in _codes(result, "WARNING")
    assert scene.objects[1].vertex_groups[0].weights[0].weight == 0.2


def test_shared_mesh_conflict_is_error() -> None:
    scene = _scene()
    body = scene.objects[1]
    other = copy.deepcopy(body)
    other.object_id = "object-0009"
    other.name = "Other"
    other.modifiers = []
    other.skinning_references = None
    for index, group in enumerate(other.vertex_groups):
        group.group_id = f"vgroup-01{index:02d}"
    scene.objects.append(other)
    assert validate_scene(scene).ok
    other.vertex_groups[0].group_name = "Renamed"
    assert "VERTEX_WEIGHT_SHARED_MESH_CONFLICT" in _codes(validate_scene(scene), "ERROR")
    with pytest.raises(GenerationError):
        PythonScriptGenerator().generate(scene)


def test_batches_group_identical_weights() -> None:
    scene = _scene()
    body = scene.objects[1]
    body.vertex_groups[1].weights = [WeightData(0, 0.25), WeightData(1, 0.25), WeightData(2, 0.25)]
    batches, valid = weight_batches(body, scene.meshes[0])
    assert valid
    assert (1, 0.25, [0, 1, 2]) in batches
    assert (0, 0.0, [1]) in batches
    assert (0, 1e-9, [2]) in batches


def test_membership_order_is_batched_in_layers() -> None:
    scene = _scene()
    body = scene.objects[1]
    mesh = scene.meshes[0]
    mesh.weight_membership_order = [[2, 0], [0], [0, 2]]
    batches, _valid = weight_batches(body, mesh)
    first_layer = [index for index, _weight, members in batches if 0 in members]
    assert first_layer == [2, 0]


def test_generated_script_restores_groups_and_enables_modifier(capsys) -> None:
    scene = _scene()
    body = scene.objects[1]
    codes = [item.code for item in collect_diagnostics(scene)]
    assert "SKINNING_WEIGHTS_NOT_RESTORED" not in codes
    source = PythonScriptGenerator().generate(scene)
    for name in ("restore_vertex_groups", "restore_vertex_weights", "restore_armature_modifiers", "enable_armature_modifiers"):
        assert f"def {name}(" in source
    assert source.index("    apply_weights(objects, diagnostics)") < source.index("    restore_armature_modifiers(objects, diagnostics)")
    assert source.index("    restore_armature_modifiers(objects, diagnostics)") < source.index("    enable_armature_modifiers(objects, diagnostics)")
    _namespace, objects = _run(scene)
    rebuilt = objects[body.object_id]
    assert [group.name for group in rebuilt.vertex_groups] == [group.group_name for group in body.vertex_groups]
    assert rebuilt.vertex_groups[0].lock_weight is True
    assert rebuilt.vertex_groups.active_index == 2
    memberships = rebuilt.data._memberships
    assert sorted(memberships[0]) == [(0, 0.2), (2, 0.3)]
    assert memberships[1] == [(0, 0.0)]
    modifier = rebuilt.modifiers[0]
    assert modifier.vertex_group == "Empty"
    assert modifier.show_viewport is True
    assert modifier.show_render is False
    assert modifier.show_in_editmode is False
    assert "fbx_to_blender_pending_armature_modifiers" not in rebuilt
    output = capsys.readouterr().out
    assert "VERTEX_WEIGHT_RESTORE_FAILED" not in output


def test_out_of_range_weight_keeps_modifier_disabled(capsys) -> None:
    scene = _scene()
    body = scene.objects[1]
    body.vertex_groups[0].weights[0].weight = 1.5
    _namespace, objects = _run(scene)
    rebuilt = objects[body.object_id]
    modifier = rebuilt.modifiers[0]
    assert modifier.show_viewport is False and modifier.show_render is False
    assert rebuilt["fbx_to_blender_pending_armature_modifiers"]["Armature"]["show_viewport"] is True
    output = capsys.readouterr().out
    assert "VERTEX_WEIGHT_RESTORE_FAILED" in output
    assert "ARMATURE_MODIFIER_DISABLED_DUE_TO_WEIGHT_ERROR" in output


def test_original_pending_property_is_preserved() -> None:
    scene = _scene()
    body = scene.objects[1]
    body.unsupported["weights"]["pending_property"] = {"present": True, "value": {"mine": 1}}
    _namespace, objects = _run(scene)
    rebuilt = objects[body.object_id]
    assert rebuilt["fbx_to_blender_pending_armature_modifiers"] == {"mine": 1}


def test_shared_mesh_weights_are_written_once() -> None:
    scene = _scene()
    body = scene.objects[1]
    other = ObjectData(
        object_id="object-0009",
        name="Other",
        object_type="MESH",
        data_id=body.data_id,
        vertex_groups=copy.deepcopy(body.vertex_groups),
        active_vertex_group=body.active_vertex_group,
        unsupported=copy.deepcopy(body.unsupported),
    )
    for index, group in enumerate(other.vertex_groups):
        group.group_id = f"vgroup-02{index:02d}"
    scene.objects.append(other)
    source = PythonScriptGenerator().generate(scene)
    assert source.count("    _restore_weight_batches(objects") == 1
    _namespace, objects = _run(scene)
    assert objects[body.object_id].data is objects[other.object_id].data
    assert len(objects[other.object_id].vertex_groups) == 3


def test_extractor_reads_groups_and_weights() -> None:
    mesh = cube_mesh()
    groups = [
        SimpleNamespace(name="Root", index=0, lock_weight=False),
        SimpleNamespace(name="Mask", index=1, lock_weight=True),
    ]
    collection = type("Groups", (list,), {})(groups)
    collection.active_index = 1
    mesh.vertices[0].groups = [SimpleNamespace(group=1, weight=0.0), SimpleNamespace(group=0, weight=0.4)]
    mesh.vertices[1].groups = [SimpleNamespace(group=0, weight=1.0)]
    body = FakeObject("Body", "MESH", data=mesh, vertex_groups=collection)
    shared = FakeObject("Shared", "MESH", data=mesh, vertex_groups=collection)
    scene = SceneExtractor().extract_objects([body, shared])
    by_name = {obj.name: obj for obj in scene.objects}
    first = by_name["Body"]
    assert [group.group_name for group in first.vertex_groups] == ["Root", "Mask"]
    assert first.vertex_groups[1].lock_weight is True
    assert first.active_vertex_group == 1
    assert [(item.vertex_index, item.weight) for item in first.vertex_groups[1].weights] == [(0, 0.0)]
    assert scene.meshes[0].weight_membership_order[0] == [1, 0]
    assert by_name["Shared"].data_id == first.data_id
    assert [group.group_id for group in by_name["Shared"].vertex_groups] != [group.group_id for group in first.vertex_groups]
    assert first.unsupported["weights"]["status"] == "EXTRACTED"
    assert validate_scene(scene).ok
