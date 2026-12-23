"""Pose Bone 復元用リテラルの生成。bpy には依存しない。"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.generators.bone import literal, mat, vec, without_defaults
from fbx_to_blender_python.generators.helpers import py_bool, py_str
from fbx_to_blender_python.schema import PoseBoneData


_PI = 3.1415927410125732
_POSE_DEFAULTS: dict[str, Any] = {
    "lock_ik_x": False,
    "lock_ik_y": False,
    "lock_ik_z": False,
    "use_ik_limit_x": False,
    "use_ik_limit_y": False,
    "use_ik_limit_z": False,
    "use_ik_rotation_control": False,
    "use_ik_linear_control": False,
    "ik_min_x": -_PI,
    "ik_max_x": _PI,
    "ik_min_y": -_PI,
    "ik_max_y": _PI,
    "ik_min_z": -_PI,
    "ik_max_z": _PI,
    "ik_stiffness_x": 0.0,
    "ik_stiffness_y": 0.0,
    "ik_stiffness_z": 0.0,
    "ik_stretch": 0.0,
    "ik_rotation_weight": 0.0,
    "ik_linear_weight": 0.0,
    "bbone_rollin": 0.0,
    "bbone_rollout": 0.0,
    "bbone_curveinx": 0.0,
    "bbone_curveinz": 0.0,
    "bbone_curveoutx": 0.0,
    "bbone_curveoutz": 0.0,
    "bbone_easein": 0.0,
    "bbone_easeout": 0.0,
    "bbone_scalein": [1.0, 1.0, 1.0],
    "bbone_scaleout": [1.0, 1.0, 1.0],
}


def pose_record(pose: PoseBoneData) -> str:
    """Pose Bone のローカルチャンネルと比較用行列。"""
    extras: dict[str, Any] = {}
    if any(pose.lock_location):
        extras["lock_location"] = list(pose.lock_location)
    if any(pose.lock_rotation):
        extras["lock_rotation"] = list(pose.lock_rotation)
    if pose.lock_rotation_w:
        extras["lock_rotation_w"] = True
    if pose.lock_rotations_4d:
        extras["lock_rotations_4d"] = True
    if any(pose.lock_scale):
        extras["lock_scale"] = list(pose.lock_scale)
    if pose.ik:
        ik = without_defaults(pose.ik, _POSE_DEFAULTS)
        if ik:
            extras["ik"] = ik
    if pose.bbone:
        bbone = without_defaults(pose.bbone, _POSE_DEFAULTS)
        if bbone:
            extras["bbone"] = bbone
    if pose.color and pose.color.get("palette", "DEFAULT") != "DEFAULT":
        extras["color"] = dict(pose.color)
    if pose.custom_properties:
        extras["custom_properties"] = dict(pose.custom_properties)
    evaluated_by_others = "constraints" in pose.unsupported or "drivers" in pose.unsupported
    return (
        "("
        + ", ".join(
            [
                py_str(pose.bone_id),
                vec(pose.location),
                py_str(pose.rotation_mode),
                vec(pose.rotation_euler),
                vec(pose.rotation_quaternion),
                vec(pose.rotation_axis_angle),
                vec(pose.scale),
                mat(pose.matrix_basis),
                mat(pose.matrix),
                py_bool(bool(pose.hide)),
                py_bool(evaluated_by_others),
                literal(extras),
            ]
        )
        + ")"
    )
