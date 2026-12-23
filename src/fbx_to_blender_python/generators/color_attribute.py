"""カラー属性の復元コード生成。bpy には依存しない。

IR の RGBA はリニア色空間であり、Blender の `color` へそのまま書き込む。
"""

from __future__ import annotations

from fbx_to_blender_python.generators.helpers import INDENT, GenerationError, comment_token, py_float, py_str
from fbx_to_blender_python.generators.surface import faces_literal, flat_literal
from fbx_to_blender_python.schema import ColorAttributeData, MeshData, SceneData
from fbx_to_blender_python.validator import SUPPORTED_COLOR_DOMAINS, SUPPORTED_COLOR_TYPES

COLOR_RUNTIME = '''
def _restore_color_attribute(mesh, mesh_id, name, data_type, domain, values, diagnostics):
    attribute = mesh.color_attributes.new(name=name, type=data_type, domain=domain)
    if attribute is None:
        _diagnose(
            diagnostics,
            'WARNING',
            'COLOR_ATTRIBUTE_NOT_RESTORED',
            f"メッシュ {mesh_id} のカラー属性 {name!r} を作成できません。",
            mesh_id=mesh_id,
            attribute=name,
        )
        return None
    if attribute.name != name:
        _diagnose(
            diagnostics,
            'WARNING',
            'COLOR_ATTRIBUTE_RENAMED',
            f"メッシュ {mesh_id} のカラー属性 {name!r} は {attribute.name!r} として作成されました。",
            mesh_id=mesh_id,
            requested_name=name,
            actual_name=attribute.name,
        )
    if attribute.data_type != data_type or attribute.domain != domain:
        _diagnose(
            diagnostics,
            'WARNING',
            'COLOR_ATTRIBUTE_CHANGED',
            f"メッシュ {mesh_id} のカラー属性 {name!r} のデータ型またはドメインが変わりました。",
            mesh_id=mesh_id,
            attribute=name,
        )
    if len(attribute.data) * 4 != len(values):
        raise RuntimeError(
            f"COLOR_COUNT_MISMATCH: メッシュ {mesh_id} のカラー属性 {name!r} の要素数が一致しません: "
            f"expected={len(values) // 4} actual={len(attribute.data)}"
        )
    # foreach_set は負の FLOAT_COLOR を丸めない。color はリニア色空間。
    attribute.data.foreach_set('color', values)
    return attribute


def _select_color_attribute(mesh, mesh_id, created, index, kind, diagnostics):
    attribute = created[index]
    if attribute is None:
        _diagnose(
            diagnostics,
            'WARNING',
            'COLOR_ATTRIBUTE_SELECTION_NOT_RESTORED',
            f"メッシュ {mesh_id} のカラー属性 {index} がないため、選択状態を復元できません。",
            mesh_id=mesh_id,
            attribute_index=index,
        )
        return
    position = [item.name for item in mesh.color_attributes].index(attribute.name)
    if kind == 'active':
        mesh.color_attributes.active_color_index = position
    else:
        mesh.color_attributes.render_color_index = position
'''


def color_function_name(index: int) -> str:
    return f"_restore_color_{index:04d}"


def color_attribute_supported(attribute: ColorAttributeData) -> bool:
    return attribute.data_type in SUPPORTED_COLOR_TYPES and attribute.domain in SUPPORTED_COLOR_DOMAINS


def needs_color_restore(mesh: MeshData) -> bool:
    return any(color_attribute_supported(attribute) for attribute in mesh.color_attributes)


class ColorAttributeCodeGenerator:
    """カラー属性復元関数を生成する。"""

    def generate_mesh(self, mesh: MeshData, index: int) -> str:
        pad = INDENT
        mesh_id = py_str(mesh.mesh_id)
        loop_count = sum(len(face) for face in mesh.faces)
        vertex_count = len(mesh.vertices)
        lines = [
            f"def {color_function_name(index)}(meshes, diagnostics):",
            f"{pad}# mesh: {comment_token(mesh.mesh_id)}",
            f"{pad}mesh = meshes[{mesh_id}]",
        ]
        lines.extend(faces_literal(mesh))
        lines.append(f"{pad}mapping = _corner_mapping(mesh, {mesh_id}, faces)")
        lines.append(f"{pad}created = []")
        active = None
        render = None
        for attribute_index, attribute in enumerate(mesh.color_attributes):
            if attribute.active:
                active = attribute_index
            if attribute.active_render:
                render = attribute_index
            lines.append("")
            if not color_attribute_supported(attribute):
                lines.append(f"{pad}created.append(None)")
                continue
            expected = vertex_count if attribute.domain == "POINT" else loop_count
            if len(attribute.colors) != expected:
                raise GenerationError(
                    f"メッシュ {mesh.mesh_id!r} のカラー属性 {attribute.name!r} の要素数が一致しません。",
                    code="COLOR_COUNT_MISMATCH",
                )
            flat: list[str] = []
            for color in attribute.colors:
                if len(color) != 4:
                    raise GenerationError(
                        f"メッシュ {mesh.mesh_id!r} のカラーは 4 成分である必要があります。",
                        code="INVALID_COLOR_DIMENSION",
                    )
                flat.extend(py_float(component) for component in color)
            lines.extend(flat_literal("values", flat))
            source = "_remap_corners(values, mapping, 4)" if attribute.domain == "CORNER" else "values"
            lines.append(
                f"{pad}created.append(_restore_color_attribute(mesh, {mesh_id}, {py_str(attribute.name)}, "
                f"{py_str(attribute.data_type)}, {py_str(attribute.domain)}, {source}, diagnostics))"
            )
        lines.append("")
        if active is not None:
            lines.append(f"{pad}_select_color_attribute(mesh, {mesh_id}, created, {active}, 'active', diagnostics)")
        if render is not None:
            lines.append(f"{pad}_select_color_attribute(mesh, {mesh_id}, created, {render}, 'render', diagnostics)")
        return "\n".join(lines) + "\n"

    def generate(self, scene: SceneData) -> str:
        parts = [COLOR_RUNTIME.strip("\n")]
        calls: list[str] = []
        for index, mesh in enumerate(scene.meshes):
            if not needs_color_restore(mesh):
                continue
            parts.append(self.generate_mesh(mesh, index).rstrip("\n"))
            calls.append(f"{INDENT}{color_function_name(index)}(meshes, diagnostics)")
        body = "\n".join(calls) if calls else f"{INDENT}return None"
        parts.append(
            "def restore_color_attributes(meshes, diagnostics):\n"
            f"{INDENT}\"\"\"カラー属性を元のデータ型とドメインで復元する。\"\"\"\n"
            f"{body}"
        )
        return "\n\n\n".join(parts) + "\n"
