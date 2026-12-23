"""Blender バックグラウンド実行用のエントリポイント。

使用例:
    blender --background --python main.py -- --input model.fbx --output model.py

変換パイプラインは未実装です。引数の解釈のみ行います。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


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


def main(argv: list[str] | None = None) -> int:
    parsed = parse_args(blender_script_args(argv) if argv is None else argv)
    input_path = Path(parsed.input)
    output_path = Path(parsed.output)
    print(f"input: {input_path}")
    print(f"output: {output_path}")
    print("変換機能は未実装です。Issue B 以降で実装します。")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
