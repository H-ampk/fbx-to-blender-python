# 開発環境と Blender CLI

## 検証済み環境

| 項目 | 内容 |
|---|---|
| OS | Windows |
| 検証済み Blender | 5.3.1（Steam 版） |
| Blender 同梱 Python | 3.13.13 |
| 開発用 Python | 3.12.10、3.13.7、Anaconda 3.14.6 |

ローカル検証で使った実行ファイルは次のとおりです。ソースコードにはこのパスを固定していません。

```text
C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe
```

Blender 4.5 LTS はこの環境にインストールされておらず、未検証です。対応済みとは記載しません。

## 実行環境の区別

- 通常の Python 環境では `bpy` を import できません。今回の確認では Anaconda Python 3.14.6 で `ModuleNotFoundError` になりました。
- `bpy` に依存する処理は Blender 同梱 Python で実行します。
- 通常の Python からは `subprocess` で Blender CLI を起動します。

## Blender 実行ファイルの指定

優先順位は次のとおりです。

1. CLI 引数
2. 環境変数 `BLENDER_EXECUTABLE`
3. PATH 上の `blender` または `blender.exe`

PowerShell の例:

```powershell
$env:BLENDER_EXECUTABLE = "C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe"
& $env:BLENDER_EXECUTABLE --version
```

恒久的に使う場合は、システムの環境変数として `BLENDER_EXECUTABLE` を設定します。

## Windows での CLI 実行

```powershell
$blender = $env:BLENDER_EXECUTABLE
& $blender --version
& $blender --background --factory-startup --python-expr "import bpy; print(bpy.app.version_string)"
```

スクリプトへ引数を渡す場合は `--` の後ろに置きます。

```powershell
& $blender --background --factory-startup --python main.py -- --input model.fbx --output model.py
```

Blender は起動メッセージを標準出力へ出し、Python スクリプトの `print` も標準出力へ出します。`stderr-probe` のような標準エラー出力と、スクリプトの終了コードも取得できます。

## テスト

単体テストは通常の Python で実行します。

```powershell
python -m pytest tests/unit
```

統合テストは Blender が必要です。見つからない場合は理由付きでスキップします。

```powershell
$env:BLENDER_EXECUTABLE = "C:\path\to\blender.exe"
python -m pytest tests/integration
```

## 確認された API

Blender 5.3.1 で次を確認しました。

- `bpy.data.meshes.new()`
- `mesh.from_pydata()`
- `bpy.data.objects.new()`
- `bpy.context.collection.objects.link()`
- `bpy.ops.import_scene.fbx()`
- `bpy.ops.export_scene.fbx()`

同じ環境では `bpy.ops.wm.fbx_import()` も存在します。現行の入出力確認は `import_scene.fbx` と `export_scene.fbx` を使っています。

`Material.use_nodes` は Blender 6.0 で削除予定という警告が出ます。テストモデルのマテリアル作成ではこの属性を使っていません。

## FBX 往復の確認結果

独自生成した立方体、球体、親子付きメッシュを FBX 出力し、空シーンへ再インポートしました。許容誤差 `1e-4` で、オブジェクト数、頂点数、辺数、面数、オブジェクト名、Transform、マテリアル、UV、親子関係は一致しました。

この結果は Blender 5.3.1 同士の往復に限ります。他アプリ由来の FBX や、4.5 LTS での往復は未検証です。

## 制約と未検証環境

- FBX インポーターとメッシュ抽出は Blender 5.3.1 で検証済みです。
- メッシュ再構築コード生成と、生成スクリプトの単独実行は Blender 5.3.1 で検証済みです。
- Blender 4.5 LTS は未検証です。
- Linux、macOS、Steam 以外の Windows インストールは未検証です。
- `blender` が PATH に無い環境では、CLI 引数か `BLENDER_EXECUTABLE` が必要です。
- 生成した FBX と一時ファイルはリポジトリに含めません。
