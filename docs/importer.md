# FBX インポーター

## 役割

`src/fbx_to_blender_python/importer.py` は、後続の抽出処理が使う入力基盤です。Blender 標準の `bpy.ops.import_scene.fbx()` で FBX を読み込み、今回追加されたオブジェクトだけを返します。頂点、辺、面の抽出は Issue #5 の `extractors/` で行います。UV とウェイトの詳細抽出は後続 Issue です。中間データ構造は Issue #4 で定義しています。

## 実行環境

- ファイル検証と設定検証は通常の Python で実行できます。
- 実際のインポートは Blender 同梱 Python で実行します。
- 通常の Python から呼ぶ場合は、Issue #2 の `blender_cli.py` で Blender を起動します。

## API

```python
from pathlib import Path
from fbx_to_blender_python.importer import FBXImporter, ImportOptions

result = FBXImporter().import_file(Path("model.fbx"), ImportOptions())
print(result.object_count, result.root_object_names)
```

`ImportResult.objects` は名前、型、分類、親子関係を持つ要約です。`ImportResult.blender_objects` は Blender 内でのみ有効なオブジェクト参照です。

## ファイル検証

- ファイルの存在
- 拡張子 `.fbx`
- 読み込み可否
- 空ファイル
- バイナリ FBX ヘッダ `Kaydara FBX Binary`
- 日本語および空白を含むパス

Blender 5.3.1 の標準インポーターは ASCII FBX を読み込めません。ヘッダ検証の段階で拒否します。

## インポート設定

Blender 5.3.1 で確認した引数を `ImportOptions` で管理します。デフォルトは可能な限り元の情報を保持する値です。

| 項目 | 既定値 |
|---|---|
| `global_scale` | `1.0` |
| `use_manual_orientation` | `False` |
| `axis_forward` / `axis_up` | `-Z` / `Y` |
| `bake_space_transform` | `False` |
| `use_anim` | `True` |
| `use_custom_normals` | `True` |
| `use_custom_props` | `True` |
| `ignore_leaf_bones` | `False` |
| `automatic_bone_orientation` | `False` |
| `use_prepost_rot` | `True` |

`use_manual_orientation=False` のため、通常は FBX 側の座標情報を使います。

## オブジェクト分類

- MESH
- ARMATURE
- EMPTY
- CAMERA
- LIGHT
- OTHER

OTHER のオブジェクトは破棄せず、警告として残します。

## エラーコード

| コード | 意味 |
|---|---|
| `FILE_NOT_FOUND` | ファイルが存在しない |
| `INVALID_EXTENSION` | 拡張子が不正 |
| `EMPTY_FILE` | 空ファイル |
| `UNREADABLE` | 読み込めない |
| `CORRUPT_FBX` | ヘッダ不正、または破損 |
| `INVALID_OPTIONS` | インポート設定が不正 |
| `BLENDER_API` | Blender API の実行失敗 |
| `EMPTY_IMPORT` | インポート結果が空 |

失敗時は例外を送出し、途中で残ったオブジェクト名があれば `leftover_objects` に入れます。Blender 5.3.1 で確認した破損 FBX、空 FBX、欠落ファイルでは、新規オブジェクトは残りませんでした。

## 既存シーン

インポーターは既存オブジェクトを削除しません。インポート前後のオブジェクト参照を比較し、今回追加されたオブジェクトだけを結果に含めます。
