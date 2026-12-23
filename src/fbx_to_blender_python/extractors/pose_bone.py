"""Pose Bone の抽出。

ローカルチャンネルをそのまま保持する。Constraint や Driver の評価結果である
PoseBone.matrix は比較用として保存し、ローカル Transform へ焼き込まない。
Driver の式は読み取らず、実行もしない。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.bone import extract_color, extract_custom_properties
from fbx_to_blender_python.extractors.helpers import matrix_to_ir, vec3_from, vec4_from
from fbx_to_blender_python.schema import PoseBoneData

IK_BOOL_FIELDS = (
    "lock_ik_x",
    "lock_ik_y",
    "lock_ik_z",
    "use_ik_limit_x",
    "use_ik_limit_y",
    "use_ik_limit_z",
    "use_ik_rotation_control",
    "use_ik_linear_control",
)
IK_FLOAT_FIELDS = (
    "ik_min_x",
    "ik_max_x",
    "ik_min_y",
    "ik_max_y",
    "ik_min_z",
    "ik_max_z",
    "ik_stiffness_x",
    "ik_stiffness_y",
    "ik_stiffness_z",
    "ik_stretch",
    "ik_rotation_weight",
    "ik_linear_weight",
)
POSE_BBONE_FLOAT_FIELDS = (
    "bbone_rollin",
    "bbone_rollout",
    "bbone_curveinx",
    "bbone_curveinz",
    "bbone_curveoutx",
    "bbone_curveoutz",
    "bbone_easein",
    "bbone_easeout",
)
POSE_BBONE_VECTOR_FIELDS = ("bbone_scalein", "bbone_scaleout")


def _quaternion(value: Any) -> tuple[float, float, float, float]:
    if hasattr(value, "w"):
        return (float(value.w), float(value.x), float(value.y), float(value.z))
    return vec4_from(value)


def _bool3(value: Any) -> tuple[bool, bool, bool]:
    if value is None:
        return (False, False, False)
    return (bool(value[0]), bool(value[1]), bool(value[2]))


def driver_paths(owner: Any) -> list[str]:
    """Driver の data_path だけを返す。式は取得しない。"""
    animation = getattr(owner, "animation_data", None)
    drivers = getattr(animation, "drivers", None) if animation is not None else None
    if not drivers:
        return []
    paths: list[str] = []
    try:
        for driver in drivers:
            paths.append(str(getattr(driver, "data_path", "")))
    except TypeError:
        return []
    return paths


def _pose_path_prefix(name: str) -> str:
    escaped = name.replace("\\", "\\\\").replace('"', '\\"')
    return f'pose.bones["{escaped}"]'


def extract_pose_bone(pose: Any, bone_id: str, drivers: list[str]) -> PoseBoneData:
    ik: dict[str, Any] = {}
    for name in IK_BOOL_FIELDS:
        if hasattr(pose, name):
            ik[name] = bool(getattr(pose, name))
    for name in IK_FLOAT_FIELDS:
        if hasattr(pose, name):
            ik[name] = float(getattr(pose, name))
    bbone: dict[str, Any] = {}
    for name in POSE_BBONE_FLOAT_FIELDS:
        if hasattr(pose, name):
            bbone[name] = float(getattr(pose, name))
    for name in POSE_BBONE_VECTOR_FIELDS:
        if hasattr(pose, name):
            bbone[name] = [float(item) for item in getattr(pose, name)]
    custom, skipped = extract_custom_properties(pose)
    unsupported: dict[str, Any] = {}
    constraints = list(getattr(pose, "constraints", None) or [])
    if constraints:
        unsupported["constraints"] = {
            "status": "UNSUPPORTED",
            "present": True,
            "items": [
                {"name": str(item.name), "type": str(item.type), "mute": bool(getattr(item, "mute", False))}
                for item in constraints
            ],
        }
    prefix = _pose_path_prefix(str(pose.name))
    bone_drivers = [path for path in drivers if path.startswith(prefix)]
    if bone_drivers:
        unsupported["drivers"] = {"status": "UNSUPPORTED", "present": True, "data_paths": bone_drivers}
    shape = getattr(pose, "custom_shape", None)
    if shape is not None:
        unsupported["custom_shape"] = {
            "status": "UNSUPPORTED",
            "present": True,
            "object_name": str(getattr(shape, "name", "")),
        }
    if skipped:
        unsupported["custom_properties"] = {"status": "UNSUPPORTED", "present": True, "names": skipped}
    return PoseBoneData(
        bone_id=bone_id,
        location=vec3_from(pose.location),
        rotation_mode=str(pose.rotation_mode),
        rotation_euler=vec3_from(pose.rotation_euler),
        rotation_quaternion=_quaternion(pose.rotation_quaternion),
        rotation_axis_angle=vec4_from(pose.rotation_axis_angle),
        scale=vec3_from(pose.scale),
        matrix_basis=matrix_to_ir(pose.matrix_basis),
        matrix=matrix_to_ir(pose.matrix),
        lock_location=_bool3(getattr(pose, "lock_location", None)),
        lock_rotation=_bool3(getattr(pose, "lock_rotation", None)),
        lock_rotation_w=bool(getattr(pose, "lock_rotation_w", False)),
        lock_rotations_4d=bool(getattr(pose, "lock_rotations_4d", False)),
        lock_scale=_bool3(getattr(pose, "lock_scale", None)),
        ik=ik,
        bbone=bbone,
        color=extract_color(getattr(pose, "color", None)),
        hide=bool(getattr(pose, "hide", False)),
        custom_properties=custom,
        unsupported=unsupported,
    )


def extract_pose_bones(obj: Any, bone_ids_by_name: dict[str, str]) -> list[PoseBoneData] | None:
    pose = getattr(obj, "pose", None)
    bones = getattr(pose, "bones", None) if pose is not None else None
    if bones is None:
        return None
    drivers = driver_paths(obj)
    result: list[PoseBoneData] = []
    for item in bones:
        bone_id = bone_ids_by_name.get(str(item.name))
        if bone_id is None:
            continue
        result.append(extract_pose_bone(item, bone_id, drivers))
    return result
