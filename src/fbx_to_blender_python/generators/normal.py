"""シャープエッジとカスタム法線の復元コード生成。bpy には依存しない。

計算法線は Blender に再計算させる。カスタム法線は custom=True の場合だけ設定する。
"""

from __future__ import annotations

from fbx_to_blender_python.generators.helpers import INDENT, GenerationError, comment_token, list_assignment, py_float, py_index, py_str, tuple_literal
from fbx_to_blender_python.generators.surface import faces_literal, flat_literal
from fbx_to_blender_python.schema import MeshData, SceneData

NORMAL_RUNTIME = '''
def _restore_encoded_custom_normals(mesh, mesh_id, values, diagnostics):
    if not len(mesh.loops):
        attribute = mesh.attributes.new(name='custom_normal', type='INT16_2D', domain='CORNER')
        if attribute is None:
            _diagnose(
                diagnostics,
                'WARNING',
                'CUSTOM_NORMALS_NOT_RESTORED',
                f"メッシュ {mesh_id} のカスタム法線を作成できません。",
                mesh_id=mesh_id,
            )
        return
    attribute = mesh.attributes.get('custom_normal')
    if attribute is None:
        attribute = mesh.attributes.new(name='custom_normal', type='INT16_2D', domain='CORNER')
    if attribute is None or len(attribute.data) * 2 != len(values):
        _diagnose(
            diagnostics,
            'WARNING',
            'CUSTOM_NORMALS_NOT_RESTORED',
            f"メッシュ {mesh_id} のカスタム法線を復元できません。",
            mesh_id=mesh_id,
        )
        return
    attribute.data.foreach_set('value', values)
    mesh.update()
    if not mesh.has_custom_normals:
        _diagnose(
            diagnostics,
            'WARNING',
            'CUSTOM_NORMALS_NOT_RESTORED',
            f"メッシュ {mesh_id} にカスタム法線を設定できませんでした。",
            mesh_id=mesh_id,
        )


def _restore_vector_custom_normals(mesh, mesh_id, values, diagnostics):
    if len(values) != len(mesh.loops) * 3:
        _diagnose(
            diagnostics,
            'WARNING',
            'CUSTOM_NORMALS_NOT_RESTORED',
            f"メッシュ {mesh_id} のカスタム法線数がコーナー数と一致しません。",
            mesh_id=mesh_id,
        )
        return
    normals = [tuple(values[offset:offset + 3]) for offset in range(0, len(values), 3)]
    mesh.normals_split_custom_set(normals)
    mesh.update()
    if not mesh.has_custom_normals:
        _diagnose(
            diagnostics,
            'WARNING',
            'CUSTOM_NORMALS_NOT_RESTORED',
            f"メッシュ {mesh_id} にカスタム法線を設定できませんでした。",
            mesh_id=mesh_id,
        )
'''


def normal_function_name(index: int) -> str:
    return f"_restore_normal_{index:04d}"


def restores_custom_normals(mesh: MeshData) -> bool:
    normals = mesh.normals
    return normals is not None and normals.custom is True and normals.domain in {"VERTEX", "LOOP", "FACE"}


def needs_normal_restore(mesh: MeshData) -> bool:
    return bool(mesh.sharp_edges) or restores_custom_normals(mesh)


def corner_vectors(mesh: MeshData) -> list[tuple[float, float, float]]:
    """IR の法線を IR のコーナー順へ展開する。"""
    normals = mesh.normals
    if normals is None:
        return []
    if normals.domain == "LOOP":
        return list(normals.vectors)
    if normals.domain == "VERTEX":
        return [normals.vectors[vertex] for face in mesh.faces for vertex in face]
    if normals.domain == "FACE":
        return [normals.vectors[face_index] for face_index, face in enumerate(mesh.faces) for _ in face]
    raise GenerationError(f"未知の法線 domain です: {normals.domain}", code="UNKNOWN_NORMAL_DOMAIN")


class NormalCodeGenerator:
    """シャープエッジとカスタム法線の復元関数を生成する。"""

    def generate_mesh(self, mesh: MeshData, index: int) -> str:
        pad = INDENT
        mesh_id = py_str(mesh.mesh_id)
        lines = [
            f"def {normal_function_name(index)}(meshes, diagnostics):",
            f"{pad}# mesh: {comment_token(mesh.mesh_id)}",
            f"{pad}mesh = meshes[{mesh_id}]",
        ]
        if mesh.sharp_edges:
            lines.extend(
                list_assignment(
                    "sharp",
                    (tuple_literal(py_index(value) for value in pair) for pair in mesh.sharp_edges),
                )
            )
            lines.append(
                f"{pad}_apply_edge_flags(mesh, {mesh_id}, sharp, 'use_edge_sharp', diagnostics, "
                "'SHARP_EDGE_NOT_RESTORED', 'シャープエッジ')"
            )
        if restores_custom_normals(mesh):
            normals = mesh.normals
            assert normals is not None
            loop_count = sum(len(face) for face in mesh.faces)
            lines.append("")
            lines.extend(faces_literal(mesh))
            lines.append(f"{pad}mapping = _corner_mapping(mesh, {mesh_id}, faces)")
            if normals.encoded_custom_normals is not None:
                if len(normals.encoded_custom_normals) != loop_count:
                    raise GenerationError(
                        f"メッシュ {mesh.mesh_id!r} のカスタム法線内部表現の数が一致しません。",
                        code="CUSTOM_NORMAL_ENCODING_COUNT_MISMATCH",
                    )
                flat = [str(int(value)) for pair in normals.encoded_custom_normals for value in pair]
                lines.extend(flat_literal("encoded", flat))
                lines.append(
                    f"{pad}_restore_encoded_custom_normals(mesh, {mesh_id}, _remap_corners(encoded, mapping, 2), diagnostics)"
                )
            else:
                vectors = corner_vectors(mesh)
                if len(vectors) != loop_count:
                    raise GenerationError(
                        f"メッシュ {mesh.mesh_id!r} のカスタム法線数が一致しません。",
                        code="NORMAL_COUNT_MISMATCH",
                    )
                flat = [py_float(component) for vector in vectors for component in vector]
                lines.extend(flat_literal("values", flat))
                lines.append(
                    f"{pad}_restore_vector_custom_normals(mesh, {mesh_id}, _remap_corners(values, mapping, 3), diagnostics)"
                )
        return "\n".join(lines) + "\n"

    def generate(self, scene: SceneData) -> str:
        parts = [NORMAL_RUNTIME.strip("\n")]
        calls: list[str] = []
        for index, mesh in enumerate(scene.meshes):
            if not needs_normal_restore(mesh):
                continue
            parts.append(self.generate_mesh(mesh, index).rstrip("\n"))
            calls.append(f"{INDENT}{normal_function_name(index)}(meshes, diagnostics)")
        body = "\n".join(calls) if calls else f"{INDENT}return None"
        parts.append(
            "def restore_normals(meshes, diagnostics):\n"
            f"{INDENT}\"\"\"シャープエッジを先に復元し、その後でカスタム法線を復元する。\"\"\"\n"
            f"{body}"
        )
        return "\n\n\n".join(parts) + "\n"
