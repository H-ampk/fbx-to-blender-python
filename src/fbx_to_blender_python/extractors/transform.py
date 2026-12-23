"""オブジェクトの Transform 抽出。

頂点座標は変更しない。再構築処理は後続 Issue で扱う。
"""

from __future__ import annotations

from typing import Any

from fbx_to_blender_python.extractors.helpers import matrix_to_ir, vec3_from, vec4_from
from fbx_to_blender_python.schema import TransformData


class TransformExtractor:
    """Blender オブジェクトから TransformData を取り出す。"""

    def extract(self, obj: Any) -> TransformData:
        return TransformData(
            location=vec3_from(obj.location),
            rotation_mode=str(obj.rotation_mode),
            rotation_euler=vec3_from(obj.rotation_euler),
            rotation_quaternion=_quaternion_wxyz(obj.rotation_quaternion),
            rotation_axis_angle=_axis_angle(obj.rotation_axis_angle),
            scale=vec3_from(obj.scale),
            matrix_local=matrix_to_ir(obj.matrix_local),
            matrix_world=matrix_to_ir(obj.matrix_world),
            matrix_parent_inverse=matrix_to_ir(obj.matrix_parent_inverse),
        )


def _quaternion_wxyz(value: Any) -> tuple[float, float, float, float]:
    if hasattr(value, "w"):
        return (float(value.w), float(value.x), float(value.y), float(value.z))
    return vec4_from(value)


def _axis_angle(value: Any) -> tuple[float, float, float, float]:
    # Blender の rotation_axis_angle は (angle, x, y, z)。
    return vec4_from(value)


def extract_transform(obj: Any) -> TransformData:
    return TransformExtractor().extract(obj)
