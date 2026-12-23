# FBX to Blender Python

[English](README.en.md)

FBX ファイルを解析し、Blender 上で元の 3D モデルを再構築できる Python スクリプトを生成する汎用ツールです。

単純に FBX をインポートするコードではなく、頂点座標、面、マテリアル、ボーン、ウェイトなどの情報を抽出し、Blender Python API（`bpy`）でモデルを再構築するコードを生成することを目的とします。

衣装生成機能や、特定アバター専用の機能は対象外です。

## 現在の状態

初期リポジトリ構成のみです。変換機能は未実装です。未検証の機能を動作確認済みとしては扱いません。

## 対応環境

| 項目 | 内容 |
|---|---|
| 初期検証対象 | Blender 4.5 LTS |
| ローカルで確認した Blender | 5.3.1（Steam 版、`C:\Program Files (x86)\Steam\steamapps\common\Blender\blender.exe`） |
| Blender 同梱 Python | 3.13.13 |
| 開発用 Python | 3.11 以上。ローカルでは 3.12.10、3.13.7、Anaconda 3.14.6 を確認 |
| OS | Windows を含む。CLI は `blender --background` を前提とする |

Blender 4.5 LTS はこの環境にインストールされていません。変換処理の動作確認は、いずれの Blender バージョンでもまだ実施していません。

## 想定する使い方

変換機能の実装後は、次のコマンドを想定しています。

```bash
blender --background --python main.py -- \
  --input model.fbx \
  --output model.py
```

生成したスクリプトは、元の FBX ファイルなしで実行できることを目標とします。

```bash
blender --background --python model.py
```

Windows では、`blender.exe` のフルパスを指定してください。

現時点の `main.py` は引数を受け取り、「変換機能は未実装」として終了します。

## 処理の流れ

1. Blender のバックグラウンドモードで FBX を読み込む
2. インポートされたオブジェクトを解析する
3. メッシュやアーマチュアなどの情報を抽出する
4. 抽出した情報を中間データ構造に変換する
5. `bpy` を使った再構築コードを生成する
6. Python スクリプトとして出力する
7. 新規 Blender シーンで生成コードを実行する
8. 元のモデルと再構築されたモデルを比較する

データ抽出処理とコード生成処理は分離します。詳細は [docs/architecture.md](docs/architecture.md) と [docs/roadmap.md](docs/roadmap.md) を参照してください。

## 開発

```bash
python -m pip install -e ".[dev]"
python -m pytest tests/unit
```

Blender に依存しない単体テストと、Blender 上で実行する統合テストを分けます。テスト用モデルは、原則として Blender Python で動的に生成します。商用アバターや第三者の FBX はリポジトリに含めません。

## ライセンスと入力モデル

本ツール本体は [MIT License](LICENSE) です。MIT ライセンスはツール本体にのみ適用します。

入力した FBX や、そこから生成したスクリプト・抽出データには、元のモデルの利用規約が引き続き適用されます。ユーザーが指定していないモデルを外部サービスへ送信しません。入力モデルの処理は、原則としてローカル環境で完結させます。
