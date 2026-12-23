"""表面情報抽出で共通に使う補助処理。"""

from __future__ import annotations

from array import array
from typing import Any


def read_flat(collection: Any, prop: str, width: int, typecode: str = "f") -> list | None:
    """foreach_get で一括読み出しする。使えない場合は None。"""
    foreach_get = getattr(collection, "foreach_get", None)
    if not callable(foreach_get):
        return None
    count = len(collection)
    buffer = array(typecode, [0] * (count * width))
    foreach_get(prop, buffer)
    return buffer.tolist()


def corner_order(mesh: Any) -> list[int]:
    """IR のコーナー順（faces の順に各面の頂点を走査）に対応する Blender loop 番号。"""
    order: list[int] = []
    for polygon in mesh.polygons:
        start = getattr(polygon, "loop_start", None)
        total = getattr(polygon, "loop_total", None)
        if start is None or total is None:
            return list(range(sum(len(item.vertices) for item in mesh.polygons)))
        order.extend(range(int(start), int(start) + int(total)))
    return order


def is_identity(order: list[int]) -> bool:
    return all(index == value for index, value in enumerate(order))


def reorder(values: list, order: list[int]) -> list:
    if is_identity(order):
        return values
    return [values[index] for index in order]


def edge_pairs(mesh: Any, flag: str) -> list[tuple[int, int]]:
    """指定フラグが立っている辺を頂点ペアで返す。"""
    pairs: list[tuple[int, int]] = []
    for edge in mesh.edges:
        if bool(getattr(edge, flag, False)):
            a, b = edge.vertices
            pairs.append((int(a), int(b)))
    return pairs
