"""メッシュ再構築コード生成。bpy には依存しない。

頂点、辺、面、スムーズフラグを生成コード内のリテラルとして保持する。
面の自動三角形分割は行わない。
"""

from __future__ import annotations

from fbx_to_blender_python.generators.helpers import (
    INDENT,
    GenerationError,
    comment_token,
    list_assignment,
    py_bool,
    py_float,
    py_index,
    py_str,
    tuple_literal,
)
from fbx_to_blender_python.schema import MeshData


def mesh_function_name(index: int) -> str:
    """生成コード内のメッシュ構築関数名。名前や識別子からは作らない。"""
    return f"_build_mesh_{index:04d}"


def _check_mesh(mesh: MeshData) -> None:
    vertex_count = len(mesh.vertices)
    for vertex_index, vertex in enumerate(mesh.vertices):
        if len(vertex) != 3:
            raise GenerationError(
                f"メッシュ {mesh.mesh_id!r} の頂点 {vertex_index} は 3 成分である必要があります。",
                code="INVALID_VERTEX",
            )
    for edge_index, edge in enumerate(mesh.edges):
        if len(edge) != 2:
            raise GenerationError(
                f"メッシュ {mesh.mesh_id!r} の辺 {edge_index} は 2 頂点である必要があります。",
                code="INVALID_EDGE",
            )
        for index in edge:
            py_index(index)
            if index >= vertex_count:
                raise GenerationError(
                    f"メッシュ {mesh.mesh_id!r} の辺 {edge_index} が不正な頂点 {index} を参照しています。",
                    code="INVALID_VERTEX_INDEX",
                )
    for face_index, face in enumerate(mesh.faces):
        if len(face) < 3:
            raise GenerationError(
                f"メッシュ {mesh.mesh_id!r} の面 {face_index} の頂点数は 3 以上である必要があります。",
                code="INVALID_FACE",
            )
        for index in face:
            py_index(index)
            if index >= vertex_count:
                raise GenerationError(
                    f"メッシュ {mesh.mesh_id!r} の面 {face_index} が不正な頂点 {index} を参照しています。",
                    code="INVALID_VERTEX_INDEX",
                )
    if len(mesh.smooth_flags) != len(mesh.faces):
        raise GenerationError(
            f"メッシュ {mesh.mesh_id!r} のスムーズフラグ数 ({len(mesh.smooth_flags)}) と"
            f"面数 ({len(mesh.faces)}) が一致しません。",
            code="SMOOTH_FLAG_COUNT_MISMATCH",
        )
    for flag in mesh.smooth_flags:
        py_bool(flag)


class MeshCodeGenerator:
    """MeshData 1 件から、Blender メッシュを構築するコードを生成する。"""

    def generate(self, mesh: MeshData, *, keep_unused: bool = False) -> str:
        """`meshes` 辞書へメッシュを登録する関数本体を返す。

        返り値は 1 段インデントされた文の列で、末尾は改行。
        """
        _check_mesh(mesh)
        mesh_id = py_str(mesh.mesh_id)
        pad = INDENT
        lines: list[str] = [f"{pad}# mesh: {comment_token(mesh.mesh_id)}"]
        lines.extend(
            list_assignment(
                "vertices",
                (tuple_literal(py_float(component) for component in vertex) for vertex in mesh.vertices),
            )
        )
        lines.append("")
        lines.extend(
            list_assignment(
                "edges",
                (tuple_literal(py_index(index) for index in edge) for edge in mesh.edges),
            )
        )
        lines.append("")
        lines.extend(
            list_assignment(
                "faces",
                (tuple_literal(py_index(index) for index in face) for face in mesh.faces),
            )
        )
        lines.append("")
        lines.extend(list_assignment("smooth_flags", (py_bool(flag) for flag in mesh.smooth_flags)))
        lines.append("")
        lines.extend(
            [
                f"{pad}mesh = bpy.data.meshes.new({py_str(mesh.name)})",
                f"{pad}mesh.from_pydata(vertices, edges, faces)",
                f"{pad}mesh.update()",
                f"{pad}_verify_mesh(mesh, {mesh_id}, vertices, faces)",
                f"{pad}_apply_smooth_flags(mesh, {mesh_id}, smooth_flags)",
                f"{pad}mesh[{py_str('fbx_to_blender_mesh_id')}] = {mesh_id}",
            ]
        )
        if keep_unused:
            lines.append(f"{pad}# どのオブジェクトからも参照されないため、保存時に消えないよう保持する。")
            lines.append(f"{pad}mesh.use_fake_user = True")
        lines.append(f"{pad}meshes[{mesh_id}] = mesh")
        return "\n".join(lines) + "\n"

    def generate_function(self, mesh: MeshData, index: int, *, keep_unused: bool = False) -> str:
        """メッシュ 1 件分の構築関数を返す。"""
        body = self.generate(mesh, keep_unused=keep_unused)
        return f"def {mesh_function_name(index)}(meshes):\n{body}"


def generate_mesh_code(mesh: MeshData, **kwargs: object) -> str:
    """互換用の関数形式。"""
    return MeshCodeGenerator().generate(mesh, keep_unused=bool(kwargs.get("keep_unused", False)))
