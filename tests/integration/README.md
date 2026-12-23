# Integration tests

Blender 上で実行する統合テストを置きます。単体テストは `tests/unit/` に分離します。

```powershell
$env:BLENDER_EXECUTABLE = "C:\path\to\blender.exe"
python -m pytest tests/integration
```

Blender が見つからない場合は、理由付きでスキップします。テスト用 FBX は `tests/fixtures/generate_test_model.py` が動的に生成します。
