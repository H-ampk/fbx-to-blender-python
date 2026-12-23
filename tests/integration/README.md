# Integration tests

Blender 上で実行する統合テストを置きます。単体テストは `tests/unit/` に分離します。

```powershell
$env:BLENDER_EXECUTABLE = "C:\path\to\blender.exe"
python -m pytest tests/integration
```

Blender が見つからない場合は、理由付きでスキップします。テスト用 FBX は `tests/fixtures/generate_test_model.py` と `tests/fixtures/generate_mesh_models.py` が動的に生成します。メッシュ抽出の比較は `tests/integration/extraction_harness.py` が IR と Blender スナップショットを一時ディレクトリへ書き出して行います。メッシュ再構築の比較は `tests/integration/reconstruction_harness.py` が、隔離ディレクトリで実行した生成スクリプトの結果を記録して行います。Transform と親子関係の比較は `tests/fixtures/generate_transform_models.py` と `tests/integration/transform_extraction_harness.py` を使い、同じ再構築ハーネスで結果を記録します。UV、法線、カラー属性の比較は `tests/fixtures/generate_surface_attribute_models.py` と `tests/integration/surface_extraction_harness.py` を使います。
