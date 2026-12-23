# メッシュ抽出

## 目的

FBX インポーターが読み込んだ Blender オブジェクトから、再構築に必要な基本ジオメトリを取り出し、Issue #4 の中間データ構造（IR）へ変換する。この文書と実装は Issue #5（ロードマップ上の Issue D）に対応する。

再構築コード生成、マテリアル、アーマチュア詳細、アニメーションは対象外である。UV、法線、カラー属性は Issue #8 で抽出する。詳細は [surface_attributes.md](surface_attributes.md) を参照する。

## 処理の流れ

```text
FBX
  -> FBXImporter
  -> ImportResult.blender_objects
  -> SceneExtractor
       ObjectExtractor
       MeshExtractor
       TransformExtractor
  -> SceneData
  -> validate_scene()
  -> JSON
```

抽出側は Blender 実行環境に依存する。識別子のソート、行列変換、診断用の補助関数は `extractors/helpers.py` に置き、通常の Python でも単体テストできる。

## API

```python
from fbx_to_blender_python.extractors import (
    MeshExtractor,
    ObjectExtractor,
    SceneExtractor,
    TransformExtractor,
)

scene = SceneExtractor().extract(import_result)
mesh = MeshExtractor().extract(blender_mesh, "mesh-0000")
```

`SceneExtractor.extract_objects()` は、FBX を経由せず Blender 上で直接生成したオブジェクト列からも抽出できる。孤立頂点や孤立辺など、FBX 往復で失われやすい形状の検証に使う。

## 抽出する情報

オブジェクト:

- 名前（`.001` などの接尾辞を含む取得値）
- 分類と元タイプ
- `object_id`
- 親への `parent_id`
- メッシュまたはアーマチュアへの `data_id`
- Transform
- モディファイアの名前と種別
- 未対応機能の診断

メッシュ:

- 頂点座標（ローカル座標、丸めなし）
- 辺（孤立辺を含む）
- 面（三角形、四角形、N-gon。自動分割しない）
- 面の頂点順序と向き
- 面ごとの `use_smooth`

Transform:

- `location` / `rotation_mode` / `rotation_euler` / `rotation_quaternion` / `rotation_axis_angle` / `scale`
- `matrix_local` / `matrix_world` / `matrix_parent_inverse`

親子関係があっても、メッシュ頂点へワールド変換は適用しない。

## 共有メッシュ

複数オブジェクトが同じ Blender メッシュデータブロックを参照している場合、同じ `mesh_id` を割り当てる。判定は実行中の `as_pointer()` によるデータブロック同一性で行い、メッシュ名や頂点座標の一致では共有とみなさない。ポインタ値は JSON に保存しない。

## 識別子

オブジェクトとメッシュは別系統の識別子を持つ。抽出前に次の順で安定ソートし、`make_id()` で連番を振る。

1. 種別
2. 名前
3. 親の名前
4. 同名が残る場合は出現順

同じ入力条件では同じ識別子になる。名前だけを参照キーにはしない。

## 元メッシュとモディファイア

抽出対象は `obj.data` の元メッシュである。Subdivision Surface や Armature などの評価済み形状は使わない。存在するモディファイアは要約として残し、`MODIFIERS_NOT_APPLIED` を診断へ記録する。

## 未対応データ

次は詳細抽出せず、IR の既存フィールドは空のまま残す。UV、法線、カラー属性は Issue #8 で抽出する。

- マテリアル、テクスチャ
- アーマチュアのボーン詳細
- ウェイト
- シェイプキー
- アニメーション
- カメラ、ライトの詳細設定

未抽出と未存在を区別するため、`unsupported` に `status: NOT_EXTRACTED` と `present` を入れる。カメラ、ライト、アーマチュアなどのオブジェクト自体は破棄しない。アーマチュアは検証が通るよう名前と識別子だけを持つスタブを置き、ボーン未抽出であることを `unsupported.bones` に残す。

## CLI

既存の `--output`（再構築スクリプト想定）は維持する。中間データは `--output-ir` で書き出す。`--output` の拡張子が `.json` の場合も中間データ出力として扱う。

```powershell
& $blender --background --factory-startup `
  --python main.py -- `
  --input model.fbx `
  --output-ir model.json
```

JSON を書く前に `validate_scene()` を実行する。エラーがある場合はファイルを正常な変換結果として扱わず、終了コード 1 を返す。`--output model.py` の再構築コード生成は [code_generation.md](code_generation.md) を参照する。

## テスト

- 単体テスト: 偽オブジェクトを使い、順序、共有判定、識別子、Transform、JSON 往復を確認する
- 統合テスト: Blender 内で独自モデルを生成し、直接抽出と FBX 経由抽出を分ける
- 比較対象は抽出直前の Blender データと IR である
- 浮動小数点数の許容誤差は `1e-4`

FBX 往復で保持できない孤立要素や空メッシュは、直接生成したモデルで検証する。

## 性能計測

Blender 5.3.1 で、独自生成した 201 x 201 頂点の格子（頂点数 40401、辺数 80400、面数 40000）を直接抽出した。計測値は環境依存であり、最適化の目標値ではない。

| 項目 | 値 |
|---|---|
| 抽出時間 | 約 1.01 秒 |
| JSON サイズ | 11,927,406 バイト |
| tracemalloc ピーク | 32,003,177 バイト |

今回は計測を優先し、抽出処理の過度な最適化は行っていない。

## 制約

- 評価済みメッシュは抽出しない
- マテリアルインデックスとスロットは Issue #9 で抽出する。詳細は [material_texture_reconstruction.md](material_texture_reconstruction.md) を参照する。
- Transform の再構築は Issue #7 で扱う
- 実際のモデルから生成した IR や JSON はリポジトリへ含めない
