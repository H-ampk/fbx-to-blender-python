"""抽出処理で使う、bpy に依存しない補助関数。

識別子の安定ソート、行列の格納、診断コードの組み立てをここに置く。
Blender オブジェクトの実体操作は行わない。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from fbx_to_blender_python.schema import Diagnostic, Mat4, Vec2, Vec3, Vec4, make_id


NOT_EXTRACTED = "NOT_EXTRACTED"
EXTRACTED = "EXTRACTED"

DEFERRED_FEATURES: tuple[str, ...] = (
    "materials",
    "textures",
    "armature_details",
    "weights",
    "shape_keys",
    "animation",
    "camera_light_settings",
)


def datablock_key(data: Any) -> int:
    """実行中のデータブロック同一性を表すキー。JSON には保存しない。"""
    pointer = getattr(data, "as_pointer", None)
    if callable(pointer):
        return int(pointer())
    return id(data)


def object_sort_key(
    *,
    category: str,
    name: str,
    parent_name: str | None,
    occurrence: int,
) -> tuple[str, str, str, int]:
    """種別、名前、親の名前、出現順による安定ソートキー。"""
    return (category, name, parent_name or "", occurrence)


def mesh_sort_key(
    *,
    name: str,
    first_user_key: tuple[str, str, str, int],
    occurrence: int,
) -> tuple[str, tuple[str, str, str, int], int]:
    return (name, first_user_key, occurrence)


def armature_sort_key(
    *,
    name: str,
    first_user_key: tuple[str, str, str, int],
    occurrence: int,
) -> tuple[str, tuple[str, str, str, int], int]:
    return (name, first_user_key, occurrence)


def assign_ids(kind: str, count: int) -> list[str]:
    """安定ソート済みの件数に対して 0 始まりの識別子を振る。"""
    return [make_id(kind, index) for index in range(count)]


def vec2_from(value: Sequence[Any]) -> Vec2:
    return (float(value[0]), float(value[1]))


def vec3_from(value: Sequence[Any]) -> Vec3:
    return (float(value[0]), float(value[1]), float(value[2]))


def vec4_from(value: Sequence[Any]) -> Vec4:
    return (float(value[0]), float(value[1]), float(value[2]), float(value[3]))


def matrix_to_ir(matrix: Sequence[Sequence[Any]]) -> Mat4:
    """4x4 行列を IR の行優先タプルへ変換する。値は丸めない。"""
    rows = tuple(
        vec4_from(matrix[row_index])
        for row_index in range(4)
    )
    return (rows[0], rows[1], rows[2], rows[3])


def diagnostic(
    severity: str,
    code: str,
    message: str,
    **context: Any,
) -> Diagnostic:
    return Diagnostic(severity=severity, code=code, message=message, context=dict(context))


def deferred_payload(*, present: bool, **details: Any) -> dict[str, Any]:
    """未抽出と未存在を区別するための unsupported 欄。"""
    payload = {"status": NOT_EXTRACTED, "present": present}
    payload.update(details)
    return payload


def extracted_payload(*, present: bool, **details: Any) -> dict[str, Any]:
    """抽出済みの情報であることを示す欄。"""
    payload = {"status": EXTRACTED, "present": present}
    payload.update(details)
    return payload


def unique_preserve_order(items: Iterable[Any]) -> list[Any]:
    seen: set[Any] = set()
    ordered: list[Any] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        ordered.append(item)
    return ordered
