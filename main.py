"""Blender バックグラウンド実行用のエントリポイント。

使用例:
    blender --background --python main.py -- --input model.fbx --output model.py

FBX の検証とインポートは行う。再構築コードの生成は未実装。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from fbx_to_blender_python.importer import FBXImportError, FBXImporter, validate_fbx_path


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="FBX を解析し、Blender で再構築できる Python スクリプトを生成する。"
    )
    parser.add_argument("--input", required=True, help="入力 FBX ファイル")
    parser.add_argument("--output", required=True, help="出力 Python スクリプト")
    return parser.parse_args(argv)


def blender_script_args(argv: list[str] | None = None) -> list[str]:
    """Blender が付与する `--` 以降の引数だけを取り出す。"""
    args = list(sys.argv if argv is None else argv)
    if "--" in args:
        return args[args.index("--") + 1 :]
    return args[1:]


def _bpy_available() -> bool:
    try:
        import bpy  # noqa: F401
    except ImportError:
        return False
    return True


def main(argv: list[str] | None = None) -> int:
    parsed = parse_args(blender_script_args(argv) if argv is None else argv)
    input_path = Path(parsed.input)
    output_path = Path(parsed.output)
    print(f"input: {input_path}")
    print(f"output: {output_path}")

    try:
        validated = validate_fbx_path(input_path)
    except FBXImportError as exc:
        print(f"error: {exc}")
        print(f"code: {exc.code}")
        return 1

    if not _bpy_available():
        print("FBX の読み込みは Blender 内で実行してください。")
        print("変換機能は未実装です。Issue C 以降で実装します。")
        return 2

    try:
        result = FBXImporter().import_file(validated)
    except FBXImportError as exc:
        print(f"error: {exc}")
        print(f"code: {exc.code}")
        if exc.leftover_objects:
            print("leftover: " + ", ".join(exc.leftover_objects))
        return 1

    print(f"imported: {result.object_count}")
    for item in result.objects:
        parent = item.parent_name or "-"
        print(f"object: {item.name} type={item.object_type} category={item.category} parent={parent}")
    for warning in result.warnings:
        print(f"warning: {warning}")
    print("変換機能は未実装です。Issue C 以降で実装します。")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
