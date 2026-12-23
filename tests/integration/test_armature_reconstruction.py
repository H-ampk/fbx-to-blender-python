"""アーマチュア抽出と再構築の統合テスト。"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from fbx_to_blender_python.blender_cli import run_blender, run_blender_python
from fbx_to_blender_python.generators import PythonScriptGenerator
from fbx_to_blender_python.serialization import scene_from_json


ROOT = Path(__file__).resolve().parents[2]
GENERATE_SCRIPT = ROOT / "tests" / "fixtures" / "generate_armature_models.py"
EXTRACTION_HARNESS = ROOT / "tests" / "integration" / "armature_extraction_harness.py"
RECONSTRUCTION_HARNESS = ROOT / "tests" / "integration" / "armature_reconstruction_harness.py"
TOLERANCE = 1e-4
EULER_MODES = ("XYZ", "XZY", "YXZ", "YZX", "ZXY", "ZYX")

DIRECT_KINDS = [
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
]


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


def _reconstruct(blender, tmp_path: Path, scene, *, existing: bool = False, save: Path | None = None):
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
    if existing:
        args.append("--existing")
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


def _err(expected, actual) -> float:
    return max((abs(float(a) - float(b)) for a, b in zip(expected, actual)), default=0.0)


def _mat_err(expected, actual) -> float:
    return max(_err(expected[row], actual[row]) for row in range(4))


def _quat_err(expected, actual) -> float:
    return min(_err(expected, actual), _err(expected, [-v for v in actual]))


def _axis_angle_err(expected, actual) -> float:
    angle = abs(float(expected[0]) - float(actual[0]))
    if abs(float(expected[0])) <= TOLERANCE:
        return angle
    same = _err(expected[1:], actual[1:])
    # 軸の反転と角度の反転は等価。
    flipped = max(abs(float(expected[0]) + float(actual[0])), _err(expected[1:], [-v for v in actual[1:]]))
    return min(max(angle, same), flipped)


def compare(source: dict, rebuilt: dict) -> dict:
    expected = {item["name"]: item for item in source["objects"]}
    actual = {item["name"]: item for item in rebuilt["objects"]}
    assert set(actual) == set(expected)
    summary = {
        "armatures": 0,
        "bones": 0,
        "max_rest_matrix_error": 0.0,
        "max_head_tail_error": 0.0,
        "max_axis_error": 0.0,
        "max_world_error": 0.0,
        "max_pose_error": 0.0,
        "max_object_world_error": 0.0,
    }
    source_groups: dict[int, int] = {}
    rebuilt_groups: dict[int, int] = {}
    for name, original in expected.items():
        current = actual[name]
        assert current["type"] == original["type"], name
        assert current["parent"] == original["parent"], name
        assert current["parent_type"] == original["parent_type"], name
        assert current["parent_bone"] == original["parent_bone"], name
        assert abs(current["head_tail_factor"] - original["head_tail_factor"]) <= TOLERANCE, name
        object_error = max(
            _mat_err(original["matrix_world"], current["matrix_world"]),
            _mat_err(original["matrix_parent_inverse"], current["matrix_parent_inverse"]),
        )
        summary["max_object_world_error"] = max(summary["max_object_world_error"], object_error)
        assert object_error <= TOLERANCE, f"{name} object world error={object_error}"
        if original["type"] == "MESH":
            for left, right in zip(original["world_vertices"], current["world_vertices"]):
                assert _err(left, right) <= TOLERANCE
        if original["type"] != "ARMATURE":
            continue
        summary["armatures"] += 1
        assert current["show_in_front"] == original["show_in_front"]
        assert current["ik_solver"] == original["ik_solver"]
        assert source_groups.setdefault(original["armature_group"], current["armature_group"]) == current["armature_group"]
        assert rebuilt_groups.setdefault(current["armature_group"], original["armature_group"]) == original["armature_group"]
        left_arm = original["armature"]
        right_arm = current["armature"]
        assert right_arm["name"] == left_arm["name"]
        for key in ("display_type", "show_names", "pose_position", "roots", "active_collection", "props"):
            assert right_arm[key] == left_arm[key], key
        assert right_arm["collections"] == left_arm["collections"]
        assert [bone["name"] for bone in right_arm["bones"]] == [bone["name"] for bone in left_arm["bones"]]
        summary["bones"] += len(left_arm["bones"])
        for left, right in zip(left_arm["bones"], right_arm["bones"]):
            label = f"{name}/{left['name']}"
            for key in (
                "parent",
                "use_connect",
                "use_deform",
                "use_inherit_rotation",
                "inherit_scale",
                "use_local_location",
                "display_type",
                "hide",
                "bbone_segments",
                "bbone_handle_type_start",
                "bbone_custom_handle_start",
                "collections",
                "props",
            ):
                assert right[key] == left[key], f"{label} {key}"
            assert right["color"]["palette"] == left["color"]["palette"], label
            for key in ("normal", "select", "active"):
                if key in left["color"]:
                    assert _err(left["color"][key], right["color"][key]) <= TOLERANCE
            for key in ("length", "head_radius", "tail_radius", "envelope_distance", "envelope_weight", "bbone_x", "bbone_easein"):
                assert abs(left[key] - right[key]) <= TOLERANCE, f"{label} {key}"
            head_tail = max(_err(left["head"], right["head"]), _err(left["tail"], right["tail"]))
            matrix = _mat_err(left["matrix_local"], right["matrix_local"])
            axis = max(_err(left[key], right[key]) for key in ("x_axis", "y_axis", "z_axis"))
            world = max(_err(left["world_head"], right["world_head"]), _err(left["world_tail"], right["world_tail"]))
            summary["max_head_tail_error"] = max(summary["max_head_tail_error"], head_tail)
            summary["max_rest_matrix_error"] = max(summary["max_rest_matrix_error"], matrix)
            summary["max_axis_error"] = max(summary["max_axis_error"], axis)
            summary["max_world_error"] = max(summary["max_world_error"], world)
            assert head_tail <= TOLERANCE, f"{label} head/tail error={head_tail}"
            assert matrix <= TOLERANCE, f"{label} matrix_local error={matrix}"
            assert axis <= TOLERANCE, f"{label} axis error={axis}"
            assert world <= TOLERANCE, f"{label} world error={world}"
        for left, right in zip(original["pose"], current["pose"]):
            label = f"{name}/{left['name']} pose"
            assert right["name"] == left["name"]
            assert right["rotation_mode"] == left["rotation_mode"], label
            mode = left["rotation_mode"]
            if mode in EULER_MODES:
                rotation = _err(left["rotation_euler"], right["rotation_euler"])
            elif mode == "QUATERNION":
                rotation = _quat_err(left["rotation_quaternion"], right["rotation_quaternion"])
            else:
                rotation = _axis_angle_err(left["rotation_axis_angle"], right["rotation_axis_angle"])
            pose_error = max(
                rotation,
                _err(left["location"], right["location"]),
                _err(left["scale"], right["scale"]),
                _mat_err(left["matrix_basis"], right["matrix_basis"]),
            )
            summary["max_pose_error"] = max(summary["max_pose_error"], pose_error)
            assert pose_error <= TOLERANCE, f"{label} error={pose_error}"
            for key in ("lock_location", "lock_rotation", "lock_rotation_w", "lock_scale", "lock_ik_x", "use_ik_limit_y", "props"):
                assert right[key] == left[key], f"{label} {key}"
            for key in ("ik_min_y", "ik_max_y", "ik_stiffness_z"):
                assert abs(left[key] - right[key]) <= TOLERANCE
            assert right["color"]["palette"] == left["color"]["palette"]
    return summary


def _record(name: str, summary: dict) -> None:
    print(f"ARMATURE {name} {json.dumps(summary)}")
    target = os.environ.get("ARMATURE_REPORT")
    if target:
        path = Path(target)
        payload = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        payload[name] = summary
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")


def _assert_clean(output: str) -> None:
    for code in (
        "ARMATURE_RESTORE_FAILED",
        "BONE_RESTORE_FAILED",
        "BONE_PARENT_NOT_FOUND",
        "BONE_REST_MATRIX_MISMATCH",
        "BONE_CONNECT_HEAD_CHANGED",
        "BONE_COLLECTION_NOT_RESTORED",
        "BONE_PARENTING_NOT_RESTORED",
        "ARMATURE_MODIFIER_NOT_RESTORED",
        "POSE_BONE_PARTIAL_RECONSTRUCTION",
        "TRANSFORM_MATRIX_MISMATCH",
        "ARMATURES_NOT_RESTORED",
    ):
        assert code not in output, code


def _direct(blender, tmp_path: Path, kind: str, **kwargs):
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    scene, snapshot = _extract(blender, source_dir, mode="direct", kind=kind)
    shutil.rmtree(source_dir)
    report, output = _reconstruct(blender, tmp_path, scene, **kwargs)
    return scene, snapshot, report, output


@pytest.mark.parametrize("kind", DIRECT_KINDS)
def test_armature_is_reconstructed(blender_executable, tmp_path: Path, kind: str) -> None:
    scene, snapshot, report, output = _direct(blender_executable, tmp_path, kind)
    summary = compare(snapshot, report)
    _assert_clean(output)
    assert all(armature.extracted for armature in scene.armatures)
    objects = {item["name"]: item for item in report["objects"]}
    if kind == "shared":
        assert objects["SharedA"]["armature_group"] == objects["SharedB"]["armature_group"]
        assert report["armature_datablocks"] == 1
        assert scene.armatures[0].object_ids and len(scene.armatures[0].object_ids) == 2
    if kind == "collections":
        collections = {item["name"]: item for item in objects["Collections"]["armature"]["collections"]}
        assert collections["Controls"]["is_solo"] is True
        assert collections["Hidden"]["is_visible"] is False
        assert collections["Tips"]["parent"] == "Fingers"
    if kind == "bone_parenting":
        assert objects["TailChild"]["parent_type"] == "BONE"
        assert objects["HeadChild"]["head_tail_factor"] == 0.0
        assert objects["ObjectChild"]["parent_type"] == "OBJECT"
    if kind == "modifier":
        modifiers = objects["Skin"]["modifiers"]
        assert [item["name"] for item in modifiers] == ["Armature", "Armature2"]
        assert all(item["object"] == "SkinRig" for item in modifiers)
        assert modifiers[0]["use_bone_envelopes"] is True
        assert modifiers[0]["use_deform_preserve_volume"] is True
        assert modifiers[0]["vertex_group"] == "Bone0"
        assert modifiers[1]["use_multi_modifier"] is True
        # 未復元ウェイトによる変形を避けるため評価は無効。
        assert all(not item["show_viewport"] and not item["show_render"] for item in modifiers)
        pending = objects["Skin"]["pending_modifiers"]
        assert pending["Armature"]["show_viewport"] is True
        assert pending["Armature"]["index"] == 1
        assert "SKINNING_WEIGHTS_NOT_RESTORED" in output
        skin = next(obj for obj in scene.objects if obj.name == "Skin")
        reference = skin.skinning_references[0]
        assert reference.weights_extracted is False
        mapped = {group.group_name: group.bone_id for group in reference.vertex_groups}
        assert mapped["Bone0"] is not None and mapped["Unmapped"] is None
        assert skin.vertex_groups == []
        # 評価後の頂点は元メッシュのまま。
        mesh_local = [vertex for vertex in objects["Skin"]["evaluated_vertices"]]
        original_mesh = next(mesh for mesh in scene.meshes if mesh.mesh_id == skin.data_id)
        for left, right in zip(original_mesh.vertices, mesh_local):
            assert _err(left, right) <= TOLERANCE
    _record(f"direct-{kind}", summary)


@pytest.mark.parametrize("kind", ["humanoid", "roll", "transformed", "bone_parenting", "modifier"])
def test_fbx_armature_is_reconstructed(blender_executable, tmp_path: Path, kind: str) -> None:
    source_dir = tmp_path / "source"
    source_dir.mkdir()
    fbx = source_dir / f"{kind}.fbx"
    completed = run_blender_python(
        GENERATE_SCRIPT, ["--kind", kind, "--output", str(fbx)], executable=blender_executable, timeout=180
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    scene, snapshot = _extract(blender_executable, source_dir, mode="fbx", kind=kind, fbx=fbx)
    shutil.rmtree(source_dir)
    report, output = _reconstruct(blender_executable, tmp_path, scene)
    summary = compare(snapshot, report)
    assert summary["armatures"] >= 1
    assert summary["bones"] >= 1
    _assert_clean(output)
    _record(f"fbx-{kind}", summary)


def test_unsupported_armature_features_are_diagnosed(blender_executable, tmp_path: Path) -> None:
    scene, snapshot, report, output = _direct(blender_executable, tmp_path, "unsupported")
    codes = {item.code for item in scene.diagnostics}
    for code in (
        "BONE_CONSTRAINT_UNSUPPORTED",
        "BONE_DRIVER_UNSUPPORTED",
        "BONE_CUSTOM_SHAPE_UNSUPPORTED",
        "BONE_CUSTOM_PROPERTY_UNSUPPORTED",
        "POSE_BONE_PARTIAL_RECONSTRUCTION",
    ):
        assert code in codes, code
        assert code in output, code
    armature = scene.armatures[0]
    assert "object_ref" not in armature.custom_properties
    assert armature.bones[0].custom_properties["nested"] == {"ok": [1, 2, 3]}
    objects = {item["name"]: item for item in report["objects"]}
    assert objects["UnsupportedRig"]["type"] == "ARMATURE"
    assert "ARMATURE_RESTORE_FAILED" not in output
    # Driver の式は IR に保存しない。
    pose = next(obj for obj in scene.objects if obj.name == "UnsupportedRig").pose_bones
    driven = [item for item in pose if "drivers" in item.unsupported]
    assert driven and "expression" not in json.dumps(driven[0].unsupported)


def test_existing_scene_and_mode_are_preserved(blender_executable, tmp_path: Path) -> None:
    _scene, snapshot, report, output = _direct(blender_executable, tmp_path, "transformed", existing=True)
    assert report["existing_preserved"] is True
    assert report["context_after"] == report["context_before"]
    compare(snapshot, report)
    _assert_clean(output)


def test_standalone_armature_survives_blend_reload(blender_executable, tmp_path: Path) -> None:
    blend = tmp_path / "rebuilt.blend"
    _scene, snapshot, report, output = _direct(blender_executable, tmp_path, "standalone", save=blend)
    summary = compare(snapshot, report)
    assert "StandaloneMaterial" in report["materials"]
    assert "StandaloneImage" in report["images"]
    objects = {item["name"]: item for item in report["objects"]}
    assert objects["StandaloneBody"]["type"] == "MESH"
    assert objects["StandaloneAttachment"]["parent_type"] == "BONE"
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
    reload_summary = compare(snapshot, reloaded)
    _record("standalone", summary)
    _record("standalone-reload", reload_summary)
