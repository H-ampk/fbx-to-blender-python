# 頂点グループとスキニングウェイトの抽出・再構築

Issue #11 では、Blender 5.3.1 上の頂点グループ、スキニングウェイト、アーマチュアとの関連を IR へ抽出し、生成した Python スクリプトだけで再構築する。

## 抽出

`extractors/weight.py` の `WeightExtractor` がメッシュオブジェクトごとに頂点グループを読む。

| IR | Blender |
| --- | --- |
| `VertexGroupData.group_id` | IR 内の識別子 |
| `VertexGroupData.group_name` | `VertexGroup.name` |
| `VertexGroupData.index` | `VertexGroup.index` |
| `VertexGroupData.lock_weight` | `VertexGroup.lock_weight` |
| `ObjectData.active_vertex_group` | `vertex_groups.active_index` |
| `VertexGroupData.weights` | `MeshVertex.groups` |

ウェイトの所属グループは、その `WeightData` を持つ `VertexGroupData` の `group_id` と `index` で決まる。

空の頂点グループと、ボーンに対応しない頂点グループも残す。

## ウェイト値

抽出した値は変更しない。正規化、丸め、微小ウェイトの削除、影響数の制限は行わない。

Blender 5.3.1 で確認したこと:

- `VertexGroup.add(..., 0.0, 'REPLACE')` は明示的なゼロウェイトを所属として保持する。
- ウェイトは float32 で保持される。float32 で表せないほど小さい値は 0 になる。
- 0 未満と 1 超は API が 0 と 1 に丸める。
- NaN は API 上は入るが、JSON には保存できない。

範囲外の値は `VERTEX_WEIGHT_OUT_OF_RANGE` として記録する。再構築では丸めずに復元失敗とし、Armature Modifier を無効のままにする。

## 所属順序

頂点ごとの `groups` は追加順を保持する。グループ index の昇順でない場合だけ `MeshData.weight_membership_order` に保存する。

## 共有メッシュ

Blender 5.3.1 では、同じメッシュを共有するオブジェクトは頂点グループの名前、順序、ロック、アクティブグループも共有する。所属情報もメッシュデータ側で共有される。

IR では各オブジェクトの `ObjectData.vertex_groups` に同じ内容を保持する。再構築では代表オブジェクト 1 つだけでグループを作り、ウェイトを 1 回だけ書き込む。メッシュは複製しない。

共有メッシュ間で内容が矛盾する IR は `VERTEX_WEIGHT_SHARED_MESH_CONFLICT` のエラーにする。

Armature Modifier と対象アーマチュアはオブジェクトごとに復元する。

## ボーンとの対応

`ObjectData.skinning_references` が、頂点グループの `group_id`、Modifier 名、アーマチュアオブジェクト ID、ボーン ID を結ぶ。

Blender のスキニングは名前の一致で決まるため、再構築時は元の頂点グループ名を使う。`use_deform=False` のボーンもそのまま復元する。

## 再構築

生成スクリプトの順序:

1. メッシュ、オブジェクト、アーマチュア、ボーン
2. Pose Bone
3. `apply_weights` が `restore_vertex_groups` と `restore_vertex_weights` を呼ぶ
4. `restore_armature_modifiers`
5. `enable_armature_modifiers`
6. Dependency Graph の更新

ウェイトは同一グループ・同一ウェイトの頂点をまとめて `group.add(vertices, weight, 'REPLACE')` で設定する。ロック状態とアクティブグループはウェイト設定後に戻す。

## Armature Modifier の再有効化

Modifier 生成時は評価を止め、元の `show_viewport`、`show_render`、`show_in_editmode`、`show_on_cage`、`show_expanded` を `fbx_to_blender_pending_armature_modifiers` に残す。

ウェイト復元に成功した場合だけ元の値へ戻す。元から無効だった Modifier は無効のまま。

成功後は内部管理用プロパティを削除する。元モデルに同名のカスタムプロパティがあった場合は、その値を戻す。

失敗した場合は無効のままにし、内部管理用プロパティを残す。

ウェイト情報が無い旧 IR では `SKINNING_WEIGHTS_NOT_RESTORED` を出し、Modifier を無効のままにする。ただし頂点グループを使わずエンベロープだけを使う Modifier は、ウェイトが不要なので元の設定へ戻す。

## IR スキーマ

スキーマバージョンは `1.0.0` のまま。追加したフィールドはすべて省略可能。

- `VertexGroupData.index`、`lock_weight`
- `ObjectData.active_vertex_group`
- `MeshData.weight_membership_order`
- `SkinningGroupReference.group_id`
- `ArmatureModifierData.vertex_group_id`
- `ObjectData.unsupported["weights"]` の `complete` と `pending_property`

## 検証

`weight_validator.py` がグループ名と index の重複、アクティブグループ、範囲外のウェイト、Modifier とスキニング参照、共有メッシュの矛盾を検証する。IR は変更しない。

ウェイト合計が 1 でない場合は警告 `VERTEX_WEIGHT_SUM_NOT_NORMALIZED` だけを出す。

## 診断

- `VERTEX_GROUP_RESTORE_FAILED`
- `VERTEX_GROUP_REFERENCE_INVALID`
- `VERTEX_WEIGHT_RESTORE_FAILED`
- `VERTEX_WEIGHT_OUT_OF_RANGE`
- `VERTEX_WEIGHT_DUPLICATE`
- `VERTEX_WEIGHT_SUM_NOT_NORMALIZED`
- `VERTEX_WEIGHT_SHARED_MESH_CONFLICT`
- `SKINNING_REFERENCE_NOT_FOUND`
- `ARMATURE_MODIFIER_ENABLE_FAILED`
- `ARMATURE_MODIFIER_DISABLED_DUE_TO_WEIGHT_ERROR`
- `UNSUPPORTED_MODIFIER_AFFECTS_SKINNING`
- `SKINNING_WEIGHTS_NOT_RESTORED`（ウェイト情報が不足している場合）

変形結果の不一致は、統合テストの比較で `SKINNING_DEFORMATION_MISMATCH` として扱う。

## 精度

独自モデルの直接変換と FBX 経由変換で、ウェイト値の最大誤差は 0 だった。ポーズ変更時の評価済み頂点座標の最大誤差は約 2.7e-7 だった。許容誤差はウェイト 1e-6、変形 1e-4。

## FBX の制約

FBX 経由の比較基準は、再インポート後の Blender モデル。

今回の往復では次の変化を確認した。

- 空の頂点グループは FBX 往復で失われた。
- ボーンに対応しない頂点グループは失われた。
- Preserve Volume の設定は FBX 往復で失われた。

本ツールは再インポート後の状態を保持する。

## 性能

Blender 5.3.1。ピークメモリは tracemalloc。

| 頂点 | 影響 | ウェイト | 抽出 s | IR MB | 生成 s | 生成 MB | 生成ピーク MB | 再構築 s | 再構築ピーク MB | Modifier 評価 ms |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 1 | 1,000 | 0.004 | 0.14 | 0.044 | 0.14 | 10 | 0.071 | 9 | 0.31 |
| 1,000 | 4 | 4,000 | 0.009 | 0.29 | 0.057 | 0.15 | 12 | 0.143 | 12 | 0.16 |
| 10,000 | 1 | 10,000 | 0.029 | 1.08 | 0.249 | 0.74 | 53 | 0.185 | 47 | 0.24 |
| 10,000 | 4 | 40,000 | 0.065 | 2.71 | 0.471 | 0.88 | 80 | 0.260 | 74 | 0.28 |
| 40,000 | 1 | 40,000 | 0.122 | 4.23 | 0.979 | 2.77 | 200 | 0.645 | 178 | 0.35 |
| 40,000 | 4 | 160,000 | 0.374 | 10.84 | 1.635 | 3.43 | 307 | 1.001 | 286 | 0.50 |
| 100,000 | 4 | 400,000 | 0.853 | 27.06 | 4.088 | 8.47 | 744 | 2.719 | 673 | 0.98 |
| 100,000 | 8 | 800,000 | 1.803 | 48.51 | 6.805 | 10.72 | 1,116 | 4.322 | 1,074 | 1.55 |
| 500,000 | 4 | 2,000,000 | 5.962 | 137.01 | 25.835 | 43.91 | 3,757 | 15.226 | 3,233 | 7.06 |
| 500,000 | 8 | 4,000,000 | 10.518 | 245.94 | 39.441 | 56.84 | 5,623 | 32.965 | 5,109 | 9.08 |

ウェイト設定方式の比較（10 万頂点、影響 4）:

| 方式 | 時間 s |
| --- | ---: |
| 頂点単位 | 0.389 |
| グループ単位 | 0.113 |
| 同一ウェイト単位のバッチ | 0.032 |

生成スクリプトは同一ウェイト単位のバッチを使う。

Blender プロセスの RSS ピーク（tracemalloc とは別の指標。再構築のピークは、その後の tracemalloc 計測用の再実行を含む）:

| 頂点 | 影響 | 抽出 RSS ピーク MB | 抽出 RSS 増分 MB | 再構築 RSS ピーク MB | 再構築 RSS 増分 MB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 4 | 203 | 11 | 287 | 71 |
| 100,000 | 4 | 477 | 158 | 1,190 | 99 |
| 500,000 | 4 | 1,623 | 724 | 5,072 | 360 |

コード生成は Blender 外の Python で行い、生成側の RSS は計測していない。生成側のメモリは tracemalloc の値を参照する。

計測は `tests/integration/weight_benchmark_harness.py` で行う。

## 対象外

- ウェイトの自動生成、正規化、転写、削減
- シェイプキー（Issue #12）
- アニメーション（Issue #13）
- 大規模な圧縮とメモリ最適化（Issue #25）
- メッシュ以外のオブジェクトの頂点グループ
