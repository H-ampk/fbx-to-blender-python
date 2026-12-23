"""オブジェクト再構築コード生成。bpy には依存しない。

MESH オブジェクトだけを生成する。Transform と親子関係は Issue #7 で復元する。
"""

from __future__ import annotations

from fbx_to_blender_python.generators.helpers import INDENT, GenerationError, comment_token, py_str
from fbx_to_blender_python.schema import ObjectData


def is_mesh_object(obj: ObjectData) -> bool:
    return obj.object_type == "MESH"


class ObjectCodeGenerator:
    """ObjectData 1 件から、Blender オブジェクトを構築するコードを生成する。"""

    def generate(self, obj: ObjectData) -> str:
        """`objects` 辞書へオブジェクトを登録する関数本体を返す。

        MESH 以外のオブジェクトは生成せず、診断を残す文を返す。
        """
        pad = INDENT
        object_id = py_str(obj.object_id)
        if not is_mesh_object(obj):
            kind = obj.original_type or obj.object_type
            message = (
                f"オブジェクト {obj.name!r} ({kind}) は今回の生成対象外のため再構築しません。"
            )
            return "\n".join(
                [
                    f"{pad}# object: {comment_token(obj.object_id)} (対象外)",
                    f"{pad}_diagnose(",
                    f"{pad}{INDENT}diagnostics,",
                    f"{pad}{INDENT}'WARNING',",
                    f"{pad}{INDENT}'OBJECT_NOT_RESTORED',",
                    f"{pad}{INDENT}{py_str(message)},",
                    f"{pad}{INDENT}object_id={object_id},",
                    f"{pad}{INDENT}object_type={py_str(kind)},",
                    f"{pad})",
                ]
            ) + "\n"

        if obj.data_id is None:
            raise GenerationError(
                f"メッシュオブジェクト {obj.object_id!r} に data_id がありません。",
                code="MISSING_MESH_REFERENCE",
            )
        return "\n".join(
            [
                f"{pad}# object: {comment_token(obj.object_id)}",
                f"{pad}_create_object(",
                f"{pad}{INDENT}objects,",
                f"{pad}{INDENT}meshes,",
                f"{pad}{INDENT}collection,",
                f"{pad}{INDENT}diagnostics,",
                f"{pad}{INDENT}object_id={object_id},",
                f"{pad}{INDENT}name={py_str(obj.name)},",
                f"{pad}{INDENT}mesh_id={py_str(obj.data_id)},",
                f"{pad})",
            ]
        ) + "\n"


def generate_object_code(obj: ObjectData) -> str:
    """互換用の関数形式。"""
    return ObjectCodeGenerator().generate(obj)
