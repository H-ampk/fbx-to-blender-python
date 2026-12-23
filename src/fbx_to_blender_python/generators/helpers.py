"""コード生成で使うリテラル整形と検証の補助処理。bpy には依存しない。

入力データは必ず Python リテラルとして埋め込む。名前などの文字列を
コメントや識別子へそのまま連結しない。
"""

from __future__ import annotations

import ast
import math
from collections.abc import Iterable, Sequence

INDENT = "    "


class GenerationError(ValueError):
    """コード生成を中止したときに送出する。"""

    def __init__(self, message: str, *, code: str, details: Sequence[str] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.details = list(details)


def py_str(value: object) -> str:
    """文字列を安全な Python リテラルへ変換する。

    repr() は引用符、バックスラッシュ、改行、制御文字、単独サロゲートを
    エスケープする。日本語などの印字可能な文字はそのまま残る。
    """
    if not isinstance(value, str):
        raise GenerationError(
            f"文字列として埋め込めない値です: {type(value).__name__}",
            code="INVALID_STRING",
        )
    literal = repr(value)
    # 念のため、生成したリテラルが元の値へ戻ることを確認する。
    if ast.literal_eval(literal) != value:
        raise GenerationError("文字列リテラルの検証に失敗しました。", code="INVALID_STRING")
    return literal


def py_float(value: object) -> str:
    """有限の浮動小数点数を、往復可能な最短表現のリテラルへ変換する。"""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise GenerationError(
            f"数値として埋め込めない値です: {value!r}",
            code="INVALID_NUMBER",
        )
    number = float(value)
    if not math.isfinite(number):
        raise GenerationError(
            f"非有限値はコードへ埋め込めません: {number!r}",
            code="NON_FINITE_NUMBER",
        )
    return repr(number)


def py_index(value: object) -> str:
    """頂点インデックスを整数リテラルへ変換する。"""
    if isinstance(value, bool) or not isinstance(value, int):
        raise GenerationError(
            f"インデックスは整数である必要があります: {value!r}",
            code="INVALID_INDEX",
        )
    if value < 0:
        raise GenerationError(
            f"インデックスは 0 以上である必要があります: {value!r}",
            code="INVALID_INDEX",
        )
    return str(value)


def py_bool(value: object) -> str:
    if not isinstance(value, bool):
        raise GenerationError(
            f"真偽値として埋め込めない値です: {value!r}",
            code="INVALID_BOOL",
        )
    return "True" if value else "False"


def tuple_literal(items: Iterable[str]) -> str:
    values = list(items)
    if len(values) == 1:
        return f"({values[0]},)"
    return "(" + ", ".join(values) + ")"


def list_assignment(name: str, literals: Iterable[str], *, level: int = 1) -> list[str]:
    """1 要素 1 行のリスト代入を作る。"""
    pad = INDENT * level
    inner = INDENT * (level + 1)
    values = list(literals)
    if not values:
        return [f"{pad}{name} = []"]
    lines = [f"{pad}{name} = ["]
    lines.extend(f"{inner}{value}," for value in values)
    lines.append(f"{pad}]")
    return lines


def comment_token(value: str) -> str:
    """コメントへ置ける識別子表記。安全な文字以外を含む場合はリテラル表記にする。"""
    if value and all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in value):
        return value
    return py_str(value)


def validate_python_source(source: str, *, filename: str = "<generated>") -> None:
    """生成コードの構文を検証する。"""
    try:
        compile(source, filename, "exec", dont_inherit=True)
    except SyntaxError as exc:
        raise GenerationError(
            f"生成コードの構文が不正です: {exc.msg} (line {exc.lineno})",
            code="GENERATED_SYNTAX_ERROR",
        ) from exc
