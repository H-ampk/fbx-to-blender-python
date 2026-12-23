"""頂点グループとスキニングウェイトの抽出・再構築の統合テスト。"""

from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from fbx_to_blender_python.blender_cli import run_blender, run_blender_python
from fbx_to_blender_python.generators import PythonScriptGenerator
from fbx_to_blender_python.serialization import scene_from_json


ROOT = Path(__file__).resolve().parents[2]
GENERATE_SCRIPT = ROOT / "tests" / "fixtures" / "generate_skinned_models.py"
EXTRACTION_HARNESS = ROOT / "tests" / "integration" / "weight_extraction_harness.py"
RECONSTRUCTION_HARNESS = ROOT / "tests" / "integration" / "weight_reconstruction_harness.py"
WEIGHT_TOLERANCE = 1e-6
DEFORM_TOLERANCE = 1e-4

DIRECT_KINDS = [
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
]
FBX_KINDS = ["two_bones", "bone_chain", "unnormalized", "empty_group", "non_bone_group", "preserve_volume", "humanoid", "shared_mesh"]

FAILURE_CODES = (
    "VERTEX_GROUP_RESTORE_FAILED",
    "VERTEX_GROUP_REFERENCE_INVALID",
    "VERTEX_WEIGHT_RESTORE_FAILED",
    "VERTEX_WEIGHT_OUT_OF_RANGE",
    "VERTEX_WEIGHT_DUPLICATE",
    "VERTEX_WEIGHT_SHARED_MESH_CONFLICT",
    "ARMATURE_MODIFIER_ENABLE_FAILED",
    "ARMATURE_MODIFIER_DISABLED_DUE_TO_WEIGHT_ERROR",
    "SKINNING_WEIGHTS_NOT_RESTORED",
    "ARMATURE_MODIFIER_NOT_RESTORED",
)


def _extract(blender, folder: Path, *, mode: str, kind: str, fbx: Path | None = None):
    ir_path = folder / f"{kind}.ir.json"
    snapshot_path = folder / f"{kind}.snapshot.json"
    args = ["--mode", mode, "--kind", kind, "--ir", str(ir_path), "--snapshot", str(snapshot_path)]
    if fbx is not None:
        args += ["--fbx", str(fbx)]
    completed = run_blender_python(EXTRACTION_HARNESS, args, executable=blender, timeout=180)
    assert completed.returncode == 0, completed.stdout + completed.stderr
    scene = scene_from_json(ir_path.read_text(encoding="utf-8"))
    snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
    assert snapshot["validation_errors"] == []
    return scene, snapshot


def _isolated_env() -> dict[str, str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = ""
    env["PYTHONSAFEPATH"] = "1"
    env["PYTHONNOUSERSITE"] = "1"
    return env


def _reconstruct(blender, tmp_path: Path, scene, *, save: Path | None = None):
    generated_dir = tmp_path / "generated"
    generated = PythonScriptGenerator().write(scene, generated_dir / "model.py")
    source = generated.read_text(encoding="utf-8")
    for token in ("fbx_to_blender_python", "import_scene", "fbx_import", ".fbx", ".json", "open("):
        assert token not in source
    isolated = tmp_path / "isolated"
    isolated.mkdir()
    target = isolated / "model.py"
    shutil.copyfile(generated, target)
    shutil.rmtree(generated_dir)
    report = tmp_path / "report.json"
    args = [
        "--background",
        "--factory-startup",
        "--python-exit-code",
        "1",
        "--python",
        str(RECONSTRUCTION_HARNESS),
        "--",
        "--generated",
        str(target),
        "--report",
        str(report),
    ]
    if save is not None:
        args += ["--save", str(save)]
    completed = subprocess.run(
        [str(blender), *args],
        cwd=str(isolated),
        env=_isolated_env(),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    payload = json.loads(report.read_text(encoding="utf-8"))
    assert payload["tool_imported"] is False
    assert payload["cwd_files"] == ["model.py"]
    return payload, completed.stdout + completed.stderr


def _distance(left, right) -> float:
    return math.sqrt(sum((float(a) - float(b)) ** 2 for a, b in zip(left, right)))


def compare_weights(source: dict, rebuilt: dict) -> dict:
    expected = {item["name"]: item for item in source["objects"]}
    actual = {item["name"]: item for item in rebuilt["objects"]}
    assert set(actual) == set(expected)
    errors: list[float] = []
    mismatches = 0
    summary = {"meshes": 0, "groups": 0, "weights": 0}
    source_meshes: dict[int, int] = {}
    rebuilt_meshes: dict[int, int] = {}
    for name, original in expected.items():
        current = actual[name]
        assert current["type"] == original["type"], name
        assert current["parent"] == original["parent"], name
        if original["type"] == "ARMATURE":
            assert current["bones"] == original["bones"], name
        if original["type"] != "MESH":
            continue
        summary["meshes"] += 1
        assert current["vertex_count"] == original["vertex_count"], name
        assert source_meshes.setdefault(original["mesh_group"], current["mesh_group"]) == current["mesh_group"], name
        assert rebuilt_meshes.setdefault(current["mesh_group"], original["mesh_group"]) == original["mesh_group"], name
        assert [group["name"] for group in current["groups"]] == [group["name"] for group in original["groups"]], name
        assert [group["index"] for group in current["groups"]] == [group["index"] for group in original["groups"]], name
        assert [group["lock_weight"] for group in current["groups"]] == [group["lock_weight"] for group in original["groups"]], name
        assert current["active_group"] == original["active_group"], name
        summary["groups"] += len(original["groups"])
        for vertex_index, (left, right) in enumerate(zip(original["memberships"], current["memberships"])):
            assert [item[0] for item in left] == [item[0] for item in right], f"{name} vertex {vertex_index}"
            for (_, wanted), (_, got) in zip(left, right):
                error = abs(float(wanted) - float(got))
                errors.append(error)
                if error > WEIGHT_TOLERANCE:
                    mismatches += 1
        summary["weights"] += sum(len(item) for item in original["memberships"])
        armature_left = [item for item in original["modifiers"] if item["type"] == "ARMATURE"]
        armature_right = [item for item in current["modifiers"] if item["type"] == "ARMATURE"]
        assert armature_right == armature_left, name
        if original["pending"] is None:
            assert current["pending"] is None, name
        else:
            assert current["pending"] == original["pending"], name
    summary["weight_max_error"] = max(errors, default=0.0)
    summary["weight_mean_error"] = sum(errors) / len(errors) if errors else 0.0
    summary["weight_mismatches"] = mismatches
    assert mismatches == 0
    return summary


def compare_deformations(source: dict, rebuilt: dict) -> dict:
    errors: list[float] = []
    per_case: dict[str, float] = {}
    incomparable: list[str] = []
    for case, meshes in source["deformations"].items():
        case_max = 0.0
        for name, original in meshes.items():
            current = rebuilt["deformations"][case][name]
            if len(original["local"]) != len(current["local"]) or original["polygons"] != current["polygons"]:
                incomparable.append(f"{case}:{name}")
                continue
            for left, right in zip(original["world"], current["world"]):
                error = _distance(left, right)
                errors.append(error)
                case_max = max(case_max, error)
            for left, right in zip(original["local"], current["local"]):
                assert _distance(left, right) <= DEFORM_TOLERANCE, f"SKINNING_DEFORMATION_MISMATCH {case}:{name}"
            for side in range(2):
                assert _distance(original["bbox"][side], current["bbox"][side]) <= DEFORM_TOLERANCE
        per_case[case] = case_max
    maximum = max(errors, default=0.0)
    mean = sum(errors) / len(errors) if errors else 0.0
    rmse = math.sqrt(sum(item * item for item in errors) / len(errors)) if errors else 0.0
    assert maximum <= DEFORM_TOLERANCE, f"SKINNING_DEFORMATION_MISMATCH max={maximum}"
    return {
        "deform_max_error": maximum,
        "deform_mean_error": mean,
        "deform_rmse": rmse,
        "deform_case_max": per_case,
        "incomparable": incomparable,
    }


def _movement(snapshot: dict, case: str) -> float:
    rest = snapshot["deformations"]["rest"]
    posed = snapshot["deformations"][case]
    return max(
        (_distance(left, right) for name in rest for left, right in zip(rest[name]["world"], posed[name]["world"])),
        default=0.0,
    )


def _record(name: str, summary: dict) -> None:
    print(f"WEIGHT {name} {json.dumps(summary)}")
    target = os.environ.get("WEIGHT_REPORT")
    if target:
        path = Path(target)
        payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        payload[name] = summary
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _assert_clean(output: str) -> None:
    for code in FAILURE_CODES:
        assert code not in output, code


def _direct(blender, tmp_path: Path, kind: str, **kwargs):
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, snapshot = _extract(blender, source_dir, mode="direct", kind=kind)
    shutil.rmtree(source_dir)
    report, output = _reconstruct(blender, tmp_path, scene, **kwargs)
    return scene, snapshot, report, output


def _mesh(snapshot: dict, name: str) -> dict:
    return next(item for item in snapshot["objects"] if item["name"] == name)


@pytest.mark.parametrize("kind", DIRECT_KINDS)
def test_weights_are_reconstructed(blender_executable, tmp_path: Path, kind: str) -> None:
    scene, snapshot, report, output = _direct(blender_executable, tmp_path, kind)
    summary = compare_weights(snapshot, report)
    summary.update(compare_deformations(snapshot, report))
    assert summary["incomparable"] == []
    _assert_clean(output)
    for obj in scene.objects:
        if obj.object_type == "MESH":
            assert obj.unsupported["weights"]["status"] == "EXTRACTED"
            for reference in obj.skinning_references or []:
                assert reference.weights_extracted is True
                assert all(item.group_id is not None for item in reference.vertex_groups)
    if kind == "empty_group":
        body = _mesh(report, "Body")
        assert [group["name"] for group in body["groups"]] == ["EmptyFirst", "Bone0", "Bone1", "EmptyLast"]
        assert all(member[0] != 0 for members in body["memberships"] for member in members)
    if kind == "zero_weight":
        body = _mesh(report, "Body")
        assert [1, 0.0] in body["memberships"][0]
    if kind == "unassigned":
        assert _mesh(report, "Body")["memberships"][0] == []
    if kind == "unnormalized":
        body = _mesh(report, "Body")
        assert abs(sum(item[1] for item in body["memberships"][0]) - 0.5) <= WEIGHT_TOLERANCE
        assert abs(sum(item[1] for item in body["memberships"][1]) - 1.6) <= WEIGHT_TOLERANCE
        assert "VERTEX_WEIGHT_SUM_NOT_NORMALIZED" in snapshot["validation_warnings"]
    if kind == "tiny_weight":
        body = _mesh(report, "Body")
        tiny = [item[1] for item in body["memberships"][10] if item[0] == 1]
        assert tiny and 0.0 < tiny[0] < 1e-11
    if kind == "non_deform":
        rig = next(item for item in report["objects"] if item["name"] == "NonDeformRig")
        assert {bone["name"]: bone["use_deform"] for bone in rig["bones"]}["Bone1"] is False
    if kind == "non_bone_group":
        body = next(obj for obj in scene.objects if obj.name == "Body")
        mapped = {item.group_name: item.bone_id for item in body.skinning_references[0].vertex_groups}
        assert mapped["Mask"] is None and mapped["Bone0"] is not None
        assert _mesh(report, "Body")["modifiers"][0]["vertex_group"] == "Mask"
    if kind == "locked_group":
        assert _mesh(report, "Body")["groups"][0]["lock_weight"] is True
    if kind == "shared_mesh":
        first, second = _mesh(report, "SharedA"), _mesh(report, "SharedB")
        assert first["mesh_group"] == second["mesh_group"]
        assert first["modifiers"][0]["object"] == "SharedRigA"
        assert second["modifiers"][0]["object"] == "SharedRigB"
        assert second["modifiers"][0]["show_render"] is False
        assert len(scene.meshes) == 1
    if kind == "multiple_armatures":
        assert _mesh(report, "BodyA")["modifiers"][0]["object"] == "RigA"
        assert _mesh(report, "BodyB")["modifiers"][0]["object"] == "RigB"
        assert [group["name"] for group in _mesh(report, "BodyB")["groups"]] == ["Bone1", "Bone0"]
    if kind == "multiple_modifiers":
        modifiers = _mesh(report, "Body")["modifiers"]
        assert [item["name"] for item in modifiers] == ["First", "Second"]
        assert [item["object"] for item in modifiers] == ["StackRigA", "StackRigB"]
        assert modifiers[1]["use_multi_modifier"] is True
    if kind == "preserve_volume":
        assert _mesh(report, "Body")["modifiers"][0]["use_deform_preserve_volume"] is True
        assert _mesh(report, "LinearBody")["modifiers"][0]["use_deform_preserve_volume"] is False
    if kind == "bone_envelopes":
        modifier = _mesh(report, "Body")["modifiers"][0]
        assert modifier["use_bone_envelopes"] is True and modifier["use_vertex_groups"] is False
        assert _movement(report, "multi_rotate") > 1e-3
    if kind == "disabled_modifier":
        modifier = _mesh(report, "Body")["modifiers"][0]
        assert modifier["show_viewport"] is False and modifier["show_render"] is False
        render_only = _mesh(report, "RenderOnly")["modifiers"][0]
        assert render_only["show_viewport"] is False and render_only["show_render"] is True
        assert _movement(report, "multi_rotate") <= 1e-6
    if kind == "membership_order":
        body = _mesh(report, "Body")
        assert [item[0] for item in body["memberships"][0]] == [2, 0, 1]
        assert scene.meshes[0].weight_membership_order is not None
    if kind == "pending_collision":
        assert _mesh(report, "Body")["pending"] == {"user_note": "keep", "count": 3}
    if kind in {"single_bone", "two_bones", "bone_chain", "humanoid", "preserve_volume"}:
        assert _movement(report, "multi_rotate") > 1e-3
    _record(f"direct-{kind}", summary)


@pytest.mark.parametrize("kind", FBX_KINDS)
def test_fbx_weights_are_reconstructed(blender_executable, tmp_path: Path, kind: str) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    original_ir = source_dir / "original.ir.json"
    original_snapshot = source_dir / "original.snapshot.json"
    completed = run_blender_python(
        EXTRACTION_HARNESS,
        ["--mode", "direct", "--kind", kind, "--ir", str(original_ir), "--snapshot", str(original_snapshot)],
        executable=blender_executable,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    original = json.loads(original_snapshot.read_text(encoding="utf-8"))
    fbx = source_dir / f"{kind}.fbx"
    completed = run_blender_python(
        GENERATE_SCRIPT, ["--kind", kind, "--output", str(fbx)], executable=blender_executable, timeout=180
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    scene, snapshot = _extract(blender_executable, source_dir, mode="fbx", kind=kind, fbx=fbx)
    shutil.rmtree(source_dir)
    report, output = _reconstruct(blender_executable, tmp_path, scene)
    summary = compare_weights(snapshot, report)
    summary.update(compare_deformations(snapshot, report))
    _assert_clean(output)
    assert summary["groups"] >= 1
    summary["fbx_roundtrip"] = _fbx_changes(original, snapshot)
    _record(f"fbx-{kind}", summary)


def _fbx_changes(original: dict, imported: dict) -> dict:
    """FBX 往復による変化。本ツールの誤差とは分けて記録する。"""
    before = {item["name"]: item for item in original["objects"] if item["type"] == "MESH"}
    after = {item["name"]: item for item in imported["objects"] if item["type"] == "MESH"}
    changes = {"group_names_changed": False, "group_order_changed": False, "max_weight_change": 0.0, "lost_groups": [], "modifier_changed": False}
    for name, left in before.items():
        right = after.get(name)
        if right is None:
            continue
        left_names = [group["name"] for group in left["groups"]]
        right_names = [group["name"] for group in right["groups"]]
        if set(left_names) != set(right_names):
            changes["group_names_changed"] = True
            changes["lost_groups"].extend(sorted(set(left_names) - set(right_names)))
        elif left_names != right_names:
            changes["group_order_changed"] = True
        if left["vertex_count"] == right["vertex_count"]:
            for lmem, rmem in zip(left["memberships"], right["memberships"]):
                lmap = {left_names[g]: w for g, w in lmem if g < len(left_names)}
                rmap = {right_names[g]: w for g, w in rmem if g < len(right_names)}
                for key in set(lmap) | set(rmap):
                    changes["max_weight_change"] = max(changes["max_weight_change"], abs(lmap.get(key, 0.0) - rmap.get(key, 0.0)))
        lmods = [item for item in left["modifiers"] if item["type"] == "ARMATURE"]
        rmods = [item for item in right["modifiers"] if item["type"] == "ARMATURE"]
        if len(lmods) != len(rmods) or any(
            a.get("use_deform_preserve_volume") != b.get("use_deform_preserve_volume")
            or a.get("use_bone_envelopes") != b.get("use_bone_envelopes")
            for a, b in zip(lmods, rmods)
        ):
            changes["modifier_changed"] = True
    return changes


def test_unsupported_modifier_is_diagnosed(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, output = _direct(blender_executable, tmp_path, "unsupported_modifier")
    assert "UNSUPPORTED_MODIFIER_AFFECTS_SKINNING" in {item.code for item in scene.diagnostics}
    assert "UNSUPPORTED_MODIFIER_AFFECTS_SKINNING" in output
    summary = compare_weights(snapshot, report)
    # 未対応 Modifier によりトポロジーが変わるため、変形比較は比較不能として扱う。
    deformation = compare_deformations(snapshot, report)
    assert deformation["incomparable"]
    _record("unsupported-modifier", {**summary, **deformation})


def test_legacy_ir_keeps_modifiers_disabled(blender_executable, tmp_path: Path) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, _snapshot = _extract(blender_executable, source_dir, mode="direct", kind="two_bones")
    for obj in scene.objects:
        if obj.object_type == "MESH":
            obj.vertex_groups = []
            obj.active_vertex_group = None
            obj.unsupported["weights"] = {"status": "NOT_EXTRACTED", "present": True, "group_count": 2}
            for reference in obj.skinning_references or []:
                reference.weights_extracted = False
                for item in reference.vertex_groups:
                    item.group_id = None
            for modifier in obj.modifiers:
                if modifier.armature is not None:
                    modifier.armature.vertex_group_id = None
    report, output = _reconstruct(blender_executable, tmp_path, scene)
    assert "SKINNING_WEIGHTS_NOT_RESTORED" in output
    body = _mesh(report, "Body")
    assert body["modifiers"][0]["show_viewport"] is False
    assert body["modifiers"][0]["show_render"] is False
    assert body["pending"]["Armature"]["show_viewport"] is True


def test_standalone_skinning_survives_blend_reload(blender_executable, tmp_path: Path) -> None:
    blend = tmp_path / "rebuilt.blend"
    _scene, snapshot, report, output = _direct(blender_executable, tmp_path, "standalone", save=blend)
    _assert_clean(output)
    summary = compare_weights(snapshot, report)
    summary.update(compare_deformations(snapshot, report))
    body = _mesh(report, "StandaloneBody")
    assert body["uv_layers"] == ["UVMap"]
    assert body["color_attributes"] == ["Col"]
    assert body["materials"] == ["StandaloneMaterial"]
    assert "StandaloneImage" in report["images"]
    assert body["parent"] == "StandaloneRig"
    assert _movement(report, "large_bend") > 1e-3
    assert blend.exists()

    reloaded_path = tmp_path / "reloaded.json"
    completed = run_blender(
        [
            "--background",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(RECONSTRUCTION_HARNESS),
            "--",
            "--mode",
            "reload",
            "--blend",
            str(blend),
            "--report",
            str(reloaded_path),
        ],
        executable=blender_executable,
        timeout=180,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    reloaded = json.loads(reloaded_path.read_text(encoding="utf-8"))
    reload_summary = compare_weights(snapshot, reloaded)
    reload_summary.update(compare_deformations(snapshot, reloaded))
    assert _movement(reloaded, "large_bend") > 1e-3
    _record("standalone", summary)
    _record("standalone-reload", reload_summary)
