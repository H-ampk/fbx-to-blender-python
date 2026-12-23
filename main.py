"""Blender バックグラウンド実行用のエントリポイント。

使用例:
    blender --background --python main.py -- --input model.fbx --output model.py
    blender --background --python main.py -- --input model.fbx --output-ir model.json

FBX の検証、インポート、メッシュ抽出、中間データの JSON 出力を行う。
再構築コードの生成は未実装。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from fbx_to_blender_python.extractors.scene import SceneExtractionError, SceneExtractor
from fbx_to_blender_python.importer import FBXImportError, FBXImporter, validate_fbx_path
from fbx_to_blender_python.serialization import SerializationError, scene_to_json
from fbx_to_blender_python.validator import validate_scene


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="FBX を解析し、中間データまたは Blender 再構築用 Python スクリプトを出力する。"
    )
    parser.add_argument("--input", required=True, help="入力 FBX ファイル")
    parser.add_argument("--output", help="出力 Python スクリプト。拡張子が .json の場合は中間データを書き出す")
    parser.add_argument("--output-ir", help="中間データ JSON の出力先")
    parsed = parser.parse_args(argv)
    if not parsed.output and not parsed.output_ir:
        parser.error("--output または --output-ir を指定してください。")
    return parsed


def blender_script_args(argv: list[str] | None = None) -> list[str]:
    """Blender が付与する `--` 以降の引数だけを取り出す。"""
    args = list(sys.argv if argv is None else argv)
    if "--" in args:
        return args[args.index("--") + 1 :]
    return args[1:]


def ir_output_path(parsed: argparse.Namespace) -> Path | None:
    """JSON 出力先。--output-ir を優先し、.json の --output も受け付ける。"""
    if parsed.output_ir:
        return Path(parsed.output_ir)
    if parsed.output and Path(parsed.output).suffix.lower() == ".json":
        return Path(parsed.output)
    return None


def python_output_path(parsed: argparse.Namespace) -> Path | None:
    if parsed.output and Path(parsed.output).suffix.lower() != ".json":
        return Path(parsed.output)
    return None


def _bpy_available() -> bool:
    try:
        import bpy  # noqa: F401
    except ImportError:
        return False
    return True


def _write_ir(scene, output_path: Path) -> int:
    validation = validate_scene(scene)
    for issue in validation.issues:
        print(f"{issue.severity.lower()}: {issue.code}: {issue.message}")
    if not validation.ok:
        print("error: バリデーションに失敗したため、中間データを正常な変換結果として書き出しません。")
        print("code: VALIDATION_FAILED")
        return 1
    try:
        payload = scene_to_json(scene)
    except SerializationError as exc:
        print(f"error: {exc}")
        print(f"code: {exc.code}")
        return 1
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(payload + "\n", encoding="utf-8")
    print(f"wrote_ir: {output_path}")
    print(f"objects: {len(scene.objects)}")
    print(f"meshes: {len(scene.meshes)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parsed = parse_args(blender_script_args(argv) if argv is None else argv)
    input_path = Path(parsed.input)
    python_path = python_output_path(parsed)
    json_path = ir_output_path(parsed)
    print(f"input: {input_path}")
    if python_path is not None:
        print(f"output: {python_path}")
    if json_path is not None:
        print(f"output_ir: {json_path}")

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

    try:
        scene = SceneExtractor().extract(result)
    except SceneExtractionError as exc:
        print(f"error: {exc}")
        print(f"code: {exc.code}")
        return 1

    print(f"extracted_objects: {len(scene.objects)}")
    print(f"extracted_meshes: {len(scene.meshes)}")
    for item in scene.diagnostics:
        print(f"diagnostic: {item.severity} {item.code}: {item.message}")

    if json_path is not None:
        write_code = _write_ir(scene, json_path)
        if write_code != 0:
            return write_code
        if python_path is None:
            return 0

    if python_path is not None:
        print("変換機能は未実装です。Issue C 以降で実装します。")
        return 2

    print("変換機能は未実装です。Issue C 以降で実装します。")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
