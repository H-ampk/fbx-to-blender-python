# アーキテクチャ

## 目的

FBX を Blender 標準インポーターで読み込み、シーン情報を中間データへ変換し、`bpy` による再構築スクリプトを生成する。生成スクリプトは元の FBX を必要としない。

外部の FBX 解析ライブラリには依存せず、原則として Blender 標準の FBX インポーターを使う。

## 処理の分離

データ抽出とコード生成は別モジュールにする。

```text
FBX
  -> importer.py          Blender 上で FBX を読み込む
  -> extractors/          bpy オブジェクトから情報を取り出す
  -> schema.py            中間データ構造
  -> serialization.py     中間データの JSON 変換
  -> validator.py         中間データの参照整合性検証。モデル比較は Issue M
  -> generators/          中間データから Python コードを組み立てる
  -> 出力 .py             元 FBX なしで実行できるスクリプト
```

抽出側は Blender 実行環境に依存する。生成側と中間データの一部は、Blender なしの単体テスト対象にする。

## ディレクトリ

| パス | 役割 |
|---|---|
| `main.py` | Blender CLI から呼ばれるエントリポイント |
| `src/fbx_to_blender_python/blender_cli.py` | 通常の Python から Blender CLI を起動する |
| `src/fbx_to_blender_python/importer.py` | FBX の検証、標準インポーター呼び出し、インポート結果の要約 |
| `src/fbx_to_blender_python/schema.py` | 中間データ構造 |
| `src/fbx_to_blender_python/serialization.py` | 中間データの辞書 / JSON 変換 |
| `src/fbx_to_blender_python/extractors/` | メッシュ、UV、法線、カラー属性、マテリアル、テクスチャ、オブジェクト、Transform の抽出。アーマチュア詳細、ウェイト、シェイプキーは後続 Issue |
| `src/fbx_to_blender_python/generators/` | メッシュ、表面情報、オブジェクト、Transform、親子関係の再構築コード、最終スクリプトの生成。詳細は [code_generation.md](code_generation.md)、[transform_reconstruction.md](transform_reconstruction.md)、[surface_attributes.md](surface_attributes.md)、[material_texture_reconstruction.md](material_texture_reconstruction.md) |
| `src/fbx_to_blender_python/validator.py` | 中間データの参照整合性検証。モデル比較は Issue M |
| `tests/unit/` | Blender 非依存の単体テスト |
| `tests/integration/` | Blender 上の統合テスト |
| `tests/fixtures/` | 必要最小限の補助データ。FBX は原則置かない |

## 中間データ

中間データは、後段の生成処理が `bpy` オブジェクトを直接参照しなくて済む形にする。少なくとも次を保持できる設計にする。

- オブジェクト名、型、親子関係
- 位置、回転、スケール
- 頂点、辺、面
- UV、法線、頂点カラー、スムーズシェーディング
- マテリアル、スロット、面ごとの割り当て、テクスチャ
- ボーン、レストポーズ、頂点グループ、ウェイト
- シェイプキー、アニメーション

詳細なフィールド定義は [intermediate_representation.md](intermediate_representation.md) を参照する。

## 生成コード

メッシュの再構築には、原則として `bpy.data.meshes.new()` と `mesh.from_pydata()` を使う。

生成スクリプトは自己完結を目指す。テクスチャは Base64 で埋め込む。FBX に含まれない独自シェーダーや外部マテリアルの完全復元は保証しない。

## 検証

元の FBX をインポートしたモデルと、生成コードから再構築したモデルを比較する。比較項目はオブジェクト数、頂点数、辺数、面数、頂点座標、変換行列、UV、マテリアル数、ボーン数、ボーン階層、ウェイト、シェイプキー数とする。浮動小数点数には許容誤差を設ける。

## プライバシーと配布物

入力モデルの処理はローカルで完結させる。第三者モデルから抽出した座標、ウェイト、ボーン、テクスチャ、およびそれらを再構築できる生成コードは公開しない。
