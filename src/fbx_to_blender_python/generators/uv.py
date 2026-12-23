"""UV レイヤーと UV シームの復元コード生成。bpy には依存しない。"""

from __future__ import annotations

from fbx_to_blender_python.generators.helpers import INDENT, GenerationError, comment_token, list_assignment, py_float, py_index, py_str, tuple_literal
from fbx_to_blender_python.generators.surface import faces_literal, flat_literal
from fbx_to_blender_python.schema import MeshData, SceneData
from fbx_to_blender_python.validator import MAX_UV_LAYERS

UV_RUNTIME = '''
def _restore_uv_layer(mesh, mesh_id, name, values, diagnostics):
    layer = mesh.uv_layers.new(name=name)
    if layer is None:
        _diagnose(
            diagnostics,
            'WARNING',
            'UV_LAYER_NOT_RESTORED',
            f"メッシュ {mesh_id} の UV レイヤー {name!r} を作成できません。Blender の UV レイヤー数の上限です。",
            mesh_id=mesh_id,
            uv_layer=name,
        )
        return None
    if layer.name != name:
        _diagnose(
            diagnostics,
            'WARNING',
            'UV_LAYER_RENAMED',
            f"メッシュ {mesh_id} の UV レイヤー {name!r} は {layer.name!r} として作成されました。",
            mesh_id=mesh_id,
            requested_name=name,
            actual_name=layer.name,
        )
    if len(layer.data) * 2 != len(values):
        raise RuntimeError(
            f"UV_LOOP_COUNT_MISMATCH: メッシュ {mesh_id} の UV レイヤー {name!r} の要素数が一致しません: "
            f"expected={len(values) // 2} actual={len(layer.data)}"
        )
    layer.data.foreach_set('uv', values)
    return layer
'''


def uv_function_name(index: int) -> str:
    return f"_restore_uv_{index:04d}"


def needs_uv_restore(mesh: MeshData) -> bool:
    return bool(mesh.uv_layers) or bool(mesh.seam_edges)


class UVCodeGenerator:
    """UV レイヤー復元関数を生成する。"""

    def generate_mesh(self, mesh: MeshData, index: int) -> str:
        loop_count = sum(len(face) for face in mesh.faces)
        pad = INDENT
        mesh_id = py_str(mesh.mesh_id)
        lines = [
            f"def {uv_function_name(index)}(meshes, diagnostics):",
            f"{pad}# mesh: {comment_token(mesh.mesh_id)}",
            f"{pad}mesh = meshes[{mesh_id}]",
        ]
        lines.extend(faces_literal(mesh))
        lines.append(f"{pad}mapping = _corner_mapping(mesh, {mesh_id}, faces)")
        lines.append(f"{pad}created = []")
        active = None
        render = None
        for layer_index, layer in enumerate(mesh.uv_layers):
            if len(layer.coordinates) != loop_count:
                raise GenerationError(
                    f"メッシュ {mesh.mesh_id!r} の UV レイヤー {layer.name!r} の座標数が一致しません。",
                    code="UV_LOOP_COUNT_MISMATCH",
                )
            if layer.active:
                active = layer_index
            if layer.active_render:
                render = layer_index
            flat: list[str] = []
            for coordinate in layer.coordinates:
                if len(coordinate) != 2:
                    raise GenerationError(
                        f"メッシュ {mesh.mesh_id!r} の UV は 2 成分である必要があります。",
                        code="INVALID_UV_DIMENSION",
                    )
                flat.extend(py_float(component) for component in coordinate)
            lines.append("")
            lines.extend(flat_literal("values", flat))
            lines.append(
                f"{pad}created.append(_restore_uv_layer(mesh, {mesh_id}, {py_str(layer.name)}, _remap_corners(values, mapping, 2), diagnostics))"
            )
        if mesh.uv_layers:
            lines.append("")
            if active is not None:
                lines.append(f"{pad}_select_uv_layer(mesh, {mesh_id}, created, {active}, 'active', diagnostics)")
            if render is not None:
                lines.append(f"{pad}_select_uv_layer(mesh, {mesh_id}, created, {render}, 'render', diagnostics)")
        if mesh.seam_edges:
            lines.append("")
            lines.extend(
                list_assignment(
                    "seams",
                    (tuple_literal(py_index(index) for index in pair) for pair in mesh.seam_edges),
                )
            )
            lines.append(
                f"{pad}_apply_edge_flags(mesh, {mesh_id}, seams, 'use_seam', diagnostics, 'UV_SEAM_NOT_RESTORED', 'UV シーム')"
            )
        return "\n".join(lines) + "\n"

    def generate(self, scene: SceneData) -> str:
        parts = [UV_RUNTIME.strip("\n"), _SELECT_RUNTIME.strip("\n")]
        calls: list[str] = []
        for index, mesh in enumerate(scene.meshes):
            if not needs_uv_restore(mesh):
                continue
            parts.append(self.generate_mesh(mesh, index).rstrip("\n"))
            calls.append(f"{INDENT}{uv_function_name(index)}(meshes, diagnostics)")
        body = "\n".join(calls) if calls else f"{INDENT}return None"
        parts.append(
            "def restore_uv_layers(meshes, diagnostics):\n"
            f"{INDENT}\"\"\"UV レイヤー、アクティブ UV、レンダリング用 UV、UV シームを復元する。\"\"\"\n"
            f"{body}"
        )
        parts.append(
            "def restore_uvs(meshes, diagnostics):\n"
            f"{INDENT}\"\"\"互換用。restore_uv_layers と同じ。\"\"\"\n"
            f"{INDENT}return restore_uv_layers(meshes, diagnostics)"
        )
        return "\n\n\n".join(parts) + "\n"


_SELECT_RUNTIME = '''
def _select_uv_layer(mesh, mesh_id, created, index, kind, diagnostics):
    layer = created[index]
    if layer is None:
        _diagnose(
            diagnostics,
            'WARNING',
            'UV_LAYER_SELECTION_NOT_RESTORED',
            f"メッシュ {mesh_id} の UV レイヤー {index} がないため、選択状態を復元できません。",
            mesh_id=mesh_id,
            uv_layer_index=index,
        )
        return
    position = [item.name for item in mesh.uv_layers].index(layer.name)
    if kind == 'active':
        mesh.uv_layers.active_index = position
    else:
        mesh.uv_layers.active_render_index = position
'''


__all__ = ["MAX_UV_LAYERS", "UVCodeGenerator", "needs_uv_restore"]
