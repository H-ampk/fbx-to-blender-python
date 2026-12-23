"""Blender バックグラウンド実行用のエントリポイント。

使用例:
    blender --background --python main.py -- --input model.fbx --output model.py
    blender --background --python main.py -- --input model.fbx --output-ir model.json
    python main.py --input-ir model.json --output model.py

FBX の検証、インポート、メッシュ抽出、中間データの JSON 出力、
Blender 再構築スクリプトの生成を行う。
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
from fbx_to_blender_python.generators import GenerationError, PythonScriptGenerator
from fbx_to_blender_python.generators.script import load_scene_json_file
from fbx_to_blender_python.importer import FBXImportError, FBXImporter, validate_fbx_path
from fbx_to_blender_python.serialization import SerializationError, scene_to_json
from fbx_to_blender_python.validator import validate_scene


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="FBX を解析し、中間データまたは Blender 再構築用 Python スクリプトを出力する。"
    )
    parser.add_argument("--input", help="入力 FBX ファイル。拡張子が .json の場合は IR JSON として読む")
    parser.add_argument("--input-ir", help="入力 IR JSON。Blender なしでコード生成できる")
    parser.add_argument("--output", help="出力 Python スクリプト。拡張子が .json の場合は中間データを書き出す")
    parser.add_argument("--output-ir", help="中間データ JSON の出力先")
    parsed = parser.parse_args(argv)
    if bool(parsed.input) == bool(parsed.input_ir):
        parser.error("--input または --input-ir のどちらか一方を指定してください。")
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


def ir_input_path(parsed: argparse.Namespace) -> Path | None:
    """IR JSON 入力。--input-ir を優先し、.json の --input も受け付ける。"""
    if getattr(parsed, "input_ir", None):
        return Path(parsed.input_ir)
    if parsed.input and Path(parsed.input).suffix.lower() == ".json":
        return Path(parsed.input)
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


def _write_python(scene, output_path: Path) -> int:
    validation = validate_scene(scene)
    for issue in validation.issues:
        print(f"{issue.severity.lower()}: {issue.code}: {issue.message}")
    if not validation.ok:
        print("error: バリデーションに失敗したため、再構築スクリプトを生成しません。")
        print("code: VALIDATION_FAILED")
        return 1
    try:
        PythonScriptGenerator().write(scene, output_path)
    except GenerationError as exc:
        print(f"error: {exc}")
        print(f"code: {exc.code}")
        for detail in exc.details:
            print(f"detail: {detail}")
        return 1
    except OSError as exc:
        print(f"error: 再構築スクリプトを書き出せません: {exc}")
        print("code: OUTPUT_NOT_WRITABLE")
        return 1
    print(f"wrote_python: {output_path}")
    print(f"objects: {len(scene.objects)}")
    print(f"meshes: {len(scene.meshes)}")
    return 0


def _write_outputs(scene, json_path: Path | None, python_path: Path | None) -> int:
    if json_path is not None:
        write_code = _write_ir(scene, json_path)
        if write_code != 0:
            return write_code
    if python_path is not None:
        return _write_python(scene, python_path)
    return 0


def main(argv: list[str] | None = None) -> int:
    parsed = parse_args(blender_script_args(argv) if argv is None else argv)
    ir_input = ir_input_path(parsed)
    input_path = ir_input if ir_input is not None else Path(parsed.input)
    python_path = python_output_path(parsed)
    json_path = ir_output_path(parsed)
    print(f"input: {input_path}")
    if python_path is not None:
        print(f"output: {python_path}")
    if json_path is not None:
        print(f"output_ir: {json_path}")

    if python_path is not None and python_path.suffix.lower() != ".py":
        print(f"error: --output の拡張子は .py または .json にしてください: {python_path}")
        print("code: INVALID_OUTPUT_EXTENSION")
        return 1
    for output in (python_path, json_path):
        if output is not None and output.resolve() == input_path.resolve():
            print("error: 出力先が入力ファイルと同じです。")
            print("code: OUTPUT_OVERWRITES_INPUT")
            return 1

    if ir_input is not None:
        try:
            scene = load_scene_json_file(ir_input)
        except GenerationError as exc:
            print(f"error: {exc}")
            print(f"code: {exc.code}")
            return 1
        print(f"loaded_ir_objects: {len(scene.objects)}")
        print(f"loaded_ir_meshes: {len(scene.meshes)}")
        return _write_outputs(scene, json_path, python_path)

    try:
        validated = validate_fbx_path(input_path)
    except FBXImportError as exc:
        print(f"error: {exc}")
        print(f"code: {exc.code}")
        return 1

    if not _bpy_available():
        print("FBX の読み込みは Blender 内で実行してください。")
        print("IR JSON から生成する場合は --input-ir を使ってください。")
        print("code: BPY_UNAVAILABLE")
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

    return _write_outputs(scene, json_path, python_path)


if __name__ == "__main__":
    raise SystemExit(main())
