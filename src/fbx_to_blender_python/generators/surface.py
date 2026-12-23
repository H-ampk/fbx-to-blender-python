"""表面情報復元で共通に使う生成コード。bpy には依存しない。"""

from __future__ import annotations

from fbx_to_blender_python.generators.helpers import INDENT, list_assignment, py_index
from fbx_to_blender_python.schema import MeshData

SURFACE_RUNTIME = '''
def _corner_mapping(mesh, mesh_id, faces):
    """IR のコーナー番号から再構築後の loop 番号への対応を返す。

    面ごとの頂点順が一致すれば同じ番号を使う。回転や反転だけの差異は対応付ける。
    対応付けできない場合は RuntimeError にする。
    """
    if len(mesh.polygons) != len(faces):
        raise RuntimeError(
            f"CORNER_MAPPING_FAILED: メッシュ {mesh_id} の面数が一致しません: "
            f"expected={len(faces)} actual={len(mesh.polygons)}"
        )
    mapping = []
    loop_count = len(mesh.loops)
    for face_index, (polygon, face) in enumerate(zip(mesh.polygons, faces)):
        start = polygon.loop_start
        total = polygon.loop_total
        rebuilt = [mesh.loops[start + offset].vertex_index for offset in range(total)]
        expected = list(face)
        if rebuilt == expected:
            mapping.extend(range(start, start + total))
            continue
        size = len(expected)
        offsets = None
        if size == total and len(set(expected)) == size and expected[0] in rebuilt:
            pivot = rebuilt.index(expected[0])
            forward = [rebuilt[(pivot + offset) % size] for offset in range(size)]
            backward = [rebuilt[(pivot - offset) % size] for offset in range(size)]
            if forward == expected:
                offsets = [(pivot + offset) % size for offset in range(size)]
            elif backward == expected:
                offsets = [(pivot - offset) % size for offset in range(size)]
        if offsets is None:
            raise RuntimeError(
                f"CORNER_MAPPING_FAILED: メッシュ {mesh_id} の面 {face_index} のコーナーを対応付けられません。"
            )
        mapping.extend(start + offset for offset in offsets)
    if len(mapping) != loop_count or len(set(mapping)) != loop_count:
        raise RuntimeError(f"CORNER_MAPPING_FAILED: メッシュ {mesh_id} のコーナー対応が一対一ではありません。")
    return mapping


def _is_identity_mapping(mapping):
    return all(index == value for index, value in enumerate(mapping))


def _remap_corners(values, mapping, width):
    """IR のコーナー順に並べた平坦配列を、再構築後の loop 順へ並べ替える。"""
    if _is_identity_mapping(mapping):
        return values
    result = [0] * len(values)
    for source, target in enumerate(mapping):
        result[target * width:(target + 1) * width] = values[source * width:(source + 1) * width]
    return result


def _edge_lookup(mesh):
    lookup = {}
    for edge in mesh.edges:
        a, b = edge.vertices
        key = (a, b) if a <= b else (b, a)
        lookup.setdefault(key, []).append(edge)
    return lookup


def _apply_edge_flags(mesh, mesh_id, pairs, flag, diagnostics, code, label):
    lookup = _edge_lookup(mesh)
    used = {}
    missing = 0
    for a, b in pairs:
        key = (a, b) if a <= b else (b, a)
        candidates = lookup.get(key)
        position = used.get(key, 0)
        if not candidates or position >= len(candidates):
            missing += 1
            continue
        setattr(candidates[position], flag, True)
        used[key] = position + 1
    if missing:
        _diagnose(
            diagnostics,
            'WARNING',
            code,
            f"メッシュ {mesh_id} の {label} {missing} 件に対応する辺が見つかりません。",
            mesh_id=mesh_id,
            missing=missing,
        )
'''


def faces_literal(mesh: MeshData, name: str = "faces") -> list[str]:
    return list_assignment(
        name,
        ("(" + ", ".join(py_index(index) for index in face) + ",)" for face in mesh.faces),
    )


def flat_literal(name: str, values: list[str]) -> list[str]:
    """平坦な数値配列。1 行に複数要素を置く。"""
    pad = INDENT
    if not values:
        return [f"{pad}{name} = []"]
    lines = [f"{pad}{name} = ["]
    step = 12
    for start in range(0, len(values), step):
        lines.append(f"{pad}{INDENT}" + ", ".join(values[start : start + step]) + ",")
    lines.append(f"{pad}]")
    return lines
