# FBX to Blender Python

[English](README.en.md)

FBX ファイルを解析し、Blender 上で元の 3D モデルを再構築できる Python スクリプトを生成する汎用ツールです。

単純に FBX をインポートするコードではなく、頂点座標、面、マテリアル、ボーン、ウェイトなどの情報を抽出し、Blender Python API（`bpy`）でモデルを再構築するコードを生成することを目的とします。

衣装生成機能や、特定アバター専用の機能は対象外です。

## 現在の状態

Blender CLI、独自モデルの FBX 往復、FBX インポーター、中間データ構造、メッシュ抽出、メッシュ再構築コード生成、Transform と親子関係の復元、UV・法線・カラー属性の復元、マテリアル・テクスチャの復元、アーマチュアとボーンの復元、頂点グループとスキニングウェイトの復元を Blender 5.3.1 で確認済みです。未検証の機能を動作確認済みとしては扱いません。詳細は [docs/importer.md](docs/importer.md)、[docs/intermediate_representation.md](docs/intermediate_representation.md)、[docs/mesh_extraction.md](docs/mesh_extraction.md)、[docs/code_generation.md](docs/code_generation.md)、[docs/transform_reconstruction.md](docs/transform_reconstruction.md)、[docs/surface_attributes.md](docs/surface_attributes.md)、[docs/material_texture_reconstruction.md](docs/material_texture_reconstruction.md)、[docs/armature_reconstruction.md](docs/armature_reconstruction.md)、[docs/weight_reconstruction.md](docs/weight_reconstruction.md) を参照してください。

## 対応環境

| 項目 | 内容 |
|---|---|
| 検証済み Blender | 5.3.1（Windows / Steam 版） |
| Blender 同梱 Python | 3.13.13 |
| 初期検証対象 | Blender 4.5 LTS（未導入・未検証） |
| 開発用 Python | 3.11 以上。ローカルでは 3.12.10、3.13.7、Anaconda 3.14.6 を確認 |
| OS | Windows で CLI を検証済み |

詳細は [docs/environment.md](docs/environment.md) を参照してください。

## Blender 実行ファイルの指定

パスはソースコードに固定しません。優先順位は CLI 引数、環境変数 `BLENDER_EXECUTABLE`、PATH です。

```powershell
$env:BLENDER_EXECUTABLE = "C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe"
& $env:BLENDER_EXECUTABLE --background --factory-startup --python-expr "import bpy; print(bpy.app.version_string)"
```

## 使い方

FBX から再構築スクリプトを生成します。

```bash
blender --background --python main.py -- \
  --input model.fbx \
  --output model.py
```

生成したスクリプトは、元の FBX ファイルなしで Blender 内で単独実行できます。

```bash
blender --background --python-exit-code 1 --python model.py
```

Windows では、`blender.exe` のフルパスを指定してください。

中間データは `--output-ir` で JSON 出力できます。IR JSON からは Blender なしで再構築スクリプトを生成できます。

```powershell
& $env:BLENDER_EXECUTABLE --background --factory-startup --python main.py -- --input model.fbx --output-ir model.json
python main.py --input-ir model.json --output model.py
```

## 処理の流れ

1. Blender のバックグラウンドモードで FBX を読み込む
2. インポートされたオブジェクトを解析する
3. メッシュやアーマチュアなどの情報を抽出する
4. 抽出した情報を中間データ構造に変換する
5. `bpy` を使った再構築コードを生成する
6. Python スクリプトとして出力する
7. 新規 Blender シーンで生成コードを実行する
8. 元のモデルと再構築されたモデルを比較する

データ抽出処理とコード生成処理は分離します。詳細は [docs/architecture.md](docs/architecture.md)、[docs/intermediate_representation.md](docs/intermediate_representation.md)、[docs/roadmap.md](docs/roadmap.md) を参照してください。

## 開発

```bash
python -m pip install -e ".[dev]"
python -m pytest tests/unit
```

Blender がある環境では統合テストを実行します。

```powershell
$env:BLENDER_EXECUTABLE = "C:\path\to\blender.exe"
python -m pytest tests/integration
```

Blender に依存しない単体テストと、Blender 上で実行する統合テストを分けます。Blender が見つからない場合、統合テストは理由付きでスキップします。テスト用モデルは Blender Python で動的に生成します。商用アバターや第三者の FBX はリポジトリに含めません。

## ライセンスと入力モデル

本ツール本体は [MIT License](LICENSE) です。MIT ライセンスはツール本体にのみ適用します。

入力した FBX や、そこから生成したスクリプト・抽出データには、元のモデルの利用規約が引き続き適用されます。ユーザーが指定していないモデルを外部サービスへ送信しません。入力モデルの処理は、原則としてローカル環境で完結させます。
