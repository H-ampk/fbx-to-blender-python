"""オブジェクト再構築コード生成。bpy には依存しない。

MESH と EMPTY を生成する。未対応タイプは、親子関係の維持に必要な場合だけ
EMPTY で代替する。Transform と親子関係は restore_hierarchy / restore_transforms で復元する。
"""

from __future__ import annotations

from fbx_to_blender_python.generators.helpers import (
    INDENT,
    GenerationError,
    comment_token,
    py_float,
    py_str,
)
from fbx_to_blender_python.schema import ObjectData

EMPTY_DISPLAY_TYPES = frozenset(
    {"PLAIN_AXES", "ARROWS", "SINGLE_ARROW", "CIRCLE", "CUBE", "SPHERE", "CONE", "IMAGE"}
)


def is_mesh_object(obj: ObjectData) -> bool:
    return obj.object_type == "MESH"


def is_empty_object(obj: ObjectData) -> bool:
    return obj.object_type == "EMPTY"


def empty_display(obj: ObjectData) -> tuple[str | None, float | None]:
    """IR に EMPTY の表示情報がある場合だけ返す。"""
    unsupported = obj.unsupported if isinstance(obj.unsupported, dict) else {}
    payload = unsupported.get("empty_display")
    if not isinstance(payload, dict) or not payload.get("present"):
        return None, None
    display_type = payload.get("display_type")
    display_size = payload.get("display_size")
    if display_type not in EMPTY_DISPLAY_TYPES:
        display_type = None
    if isinstance(display_size, bool) or not isinstance(display_size, (int, float)):
        display_size = None
    return display_type, display_size


class ObjectCodeGenerator:
    """ObjectData 1 件から、Blender オブジェクトを構築するコードを生成する。"""

    def generate(self, obj: ObjectData, *, substitute: bool = False, reason: str = "", armature: bool = False) -> str:
        """`objects` 辞書へオブジェクトを登録する関数本体を返す。

        MESH と EMPTY は生成する。未対応タイプは substitute=True のときだけ
        EMPTY で代替し、それ以外は診断を残す文を返す。
        """
        pad = INDENT
        object_id = py_str(obj.object_id)
        if armature:
            return (
                f"{pad}# object: {comment_token(obj.object_id)} (ARMATURE は create_armatures で生成)\n"
            )
        if is_empty_object(obj):
            return self._empty(obj, substitute_from=None, reason="")
        if not is_mesh_object(obj):
            kind = obj.original_type or obj.object_type
            if substitute:
                return self._empty(obj, substitute_from=kind, reason=reason)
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

    def _empty(self, obj: ObjectData, *, substitute_from: str | None, reason: str) -> str:
        pad = INDENT
        args = [
            f"{pad}{INDENT}objects,",
            f"{pad}{INDENT}collection,",
            f"{pad}{INDENT}diagnostics,",
            f"{pad}{INDENT}object_id={py_str(obj.object_id)},",
            f"{pad}{INDENT}name={py_str(obj.name)},",
        ]
        if substitute_from is not None:
            args.append(f"{pad}{INDENT}substitute_from={py_str(substitute_from)},")
            args.append(f"{pad}{INDENT}reason={py_str(reason)},")
        else:
            display_type, display_size = empty_display(obj)
            if display_type is not None:
                args.append(f"{pad}{INDENT}display_type={py_str(display_type)},")
            if display_size is not None:
                args.append(f"{pad}{INDENT}display_size={py_float(display_size)},")
        note = " (EMPTY で代替)" if substitute_from is not None else " (EMPTY)"
        return "\n".join(
            [
                f"{pad}# object: {comment_token(obj.object_id)}{note}",
                f"{pad}_create_empty(",
                *args,
                f"{pad})",
            ]
        ) + "\n"


OBJECT_RUNTIME = '''
def _create_empty(
    objects,
    collection,
    diagnostics,
    *,
    object_id,
    name,
    substitute_from=None,
    reason='',
    display_type=None,
    display_size=None,
):
    obj = bpy.data.objects.new(name, None)
    collection.objects.link(obj)
    obj['fbx_to_blender_object_id'] = object_id
    if display_type is not None:
        obj.empty_display_type = display_type
    if display_size is not None:
        obj.empty_display_size = display_size
    if obj.name != name:
        _diagnose(
            diagnostics,
            'INFO',
            'OBJECT_RENAMED',
            f"同名オブジェクトが既に存在するため、{name!r} は {obj.name!r} として生成しました。",
            object_id=object_id,
            requested_name=name,
            actual_name=obj.name,
        )
    if substitute_from is not None:
        obj['fbx_to_blender_substituted_from'] = substitute_from
        _diagnose(
            diagnostics,
            'WARNING',
            'OBJECT_SUBSTITUTED',
            f"オブジェクト {name!r} の元のタイプ {substitute_from} は復元せず、EMPTY で代替しました。理由: {reason}",
            object_id=object_id,
            original_type=substitute_from,
            substitute_type='EMPTY',
            reason=reason,
        )
    objects[object_id] = obj
    return obj
'''


def generate_object_code(obj: ObjectData) -> str:
    """互換用の関数形式。"""
    return ObjectCodeGenerator().generate(obj)
