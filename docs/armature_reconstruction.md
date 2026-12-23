# アーマチュアとボーンの抽出・再構築

Issue #10 では、Blender 5.3.1 上のアーマチュアとボーンを IR へ抽出し、生成した Python スクリプトだけで再構築する。

## 抽出

`extractors/armature.py` がアーマチュアデータブロックを 1 回だけ抽出する。同じデータブロックを使うオブジェクトは `ArmatureData.object_ids` に並べ、各オブジェクトの `data_id` は同じ `armature_id` を指す。

`extractors/bone.py` は各ボーンのレスト状態を読む。

| IR | Blender |
| --- | --- |
| `head` | `Bone.head_local` |
| `tail` | `Bone.tail_local` |
| `matrix_local` | `Bone.matrix_local` |
| `roll` | `Bone.AxisRollFromMatrix(matrix_local)` |
| `length` | `Bone.length` |
| `parent_id` | 親ボーンの `bone_id` |

抽出時は Edit Mode を使わない。アーマチュアが Edit Mode の場合だけ `EditBone` を読む。

Pose Bone はオブジェクトごとに `extractors/pose_bone.py` が読む。

## 座標系

- `BoneData.head`、`tail`、`matrix_local` はアーマチュア空間のレスト状態。
- アーマチュアオブジェクトの Transform は `ObjectData.transform` に保持し、ボーン座標へ適用しない。
- `Bone.head` / `Bone.tail` のような親相対座標は保存しない。
- ワールド座標は、再構築後にオブジェクトの `matrix_world` とレスト座標から求める。
- Pose Bone の `matrix` は評価済みポーズの比較用。

## Roll の復元

再構築時は Edit Mode で `head`、`tail`、`roll` を設定したあと、`matrix_local` の Z 軸を `EditBone.align_roll()` へ渡す。Object Mode へ戻ったあと、`Bone.matrix_local` を IR と比較する。

旧 IR で `matrix_local` が単位行列のまま Head / Tail と一致しない場合は、`roll` だけを使う。

## 階層

ボーンの親子関係は `bone_id` で管理する。Edit Mode 内の順序は次のとおり。

1. すべてのボーンを作る。
2. Head、Tail、Roll を設定する。
3. 親を設定する。
4. `use_connect` を設定する。
5. Roll をレスト行列へ合わせる。

`use_connect` によって Head が IR とずれた場合は `BONE_CONNECT_HEAD_CHANGED` を出す。

## Bone Collection

Blender 5.3.1 の `Armature.collections` / `collections_all` を使う。名前、兄弟順、親子、所属ボーン、表示、Solo、展開状態、アクティブコレクションを保持する。旧 Bone Layers は使わない。

## Pose Bone

復元するのは `location`、`rotation_mode`、回転値、`scale`、ロック、IK の静的設定、B-Bone のポーズ値、色、カスタムプロパティ。

`matrix_basis` と評価済み `matrix` は比較にだけ使う。Constraint と Driver は復元せず、その評価結果をローカル Transform へ焼き込まない。Driver の式は読まない。

## ボーンへの親子付け

Blender 5.3.1 の `Object.parent_type` は `OBJECT`、`ARMATURE`、`LATTICE`、`VERTEX`、`VERTEX_3`、`BONE`。`BONE_RELATIVE` は存在しない。ボーン上の位置は `Object.parent_bone_head_tail_factor` で、1.0 が Tail、0.0 が Head。

IR の `ObjectData.bone_parent` に親オブジェクト、親ボーンの `bone_id`、形式、係数を保持する。旧 IR の `BONE_RELATIVE` は Head 基準の `BONE` として復元する。

## Armature Modifier

Modifier 名、順序、対象アーマチュア、頂点グループ設定、`use_vertex_groups`、`use_bone_envelopes`、`use_deform_preserve_volume` などを復元する。

Modifier 生成直後は `show_viewport` と `show_render` を一時的に無効にし、元の表示設定を `fbx_to_blender_pending_armature_modifiers` に残す。頂点グループとウェイトの復元後、`enable_armature_modifiers` が元の設定へ戻す。詳細は [weight_reconstruction.md](weight_reconstruction.md) を参照する。

ウェイト情報が無い旧 IR では、Modifier を無効のままにし `SKINNING_WEIGHTS_NOT_RESTORED` を出す。この場合だけ、Modifier が参照する存在しない頂点グループを空のグループとして作る。

## モード管理

Edit Mode はデータブロックごとに 1 回だけ使う。開始前のアクティブオブジェクト、選択、モードを保存し、例外時も戻す。バックグラウンド実行で動作する。

## IR スキーマ

スキーマバージョンは `1.0.0` のまま。追加したフィールドはすべて省略可能で、旧 JSON をそのまま読める。

- `BoneData`: `length`、継承設定、エンベロープ、`settings`、`bbone`、`color`、`custom_properties`
- `ArmatureData`: `extracted`、`object_ids`、表示設定、`collections`、`custom_properties`
- `BoneCollectionData`
- `PoseBoneData`
- `ArmatureModifierData`（`ModifierData.armature`）
- `BoneParentReference`（`ObjectData.bone_parent`）
- `SkinningReference`（`ObjectData.skinning_references`）

旧 IR でボーンが未抽出のスタブは、従来どおり EMPTY で代替する。

## 検証

`armature_validator.py` が ID 重複、親参照、循環、別アーマチュア参照、座標次元、有限性、ゼロ長、行列、Modifier 参照、ボーン親子付け、コレクション参照を検証する。IR は変更しない。

長さ 0 のボーンは `ZERO_LENGTH_BONE`。Blender が延長しうる約 2e-6 未満のボーンは警告 `BONE_TOO_SHORT`。それより長い短いボーンは有効。

## 診断

- `ARMATURE_RESTORE_FAILED`
- `BONE_RESTORE_FAILED`
- `BONE_PARENT_NOT_FOUND`
- `BONE_REST_MATRIX_MISMATCH`
- `BONE_CONNECT_HEAD_CHANGED`
- `BONE_COLLECTION_NOT_RESTORED`
- `BONE_PARENTING_NOT_RESTORED`
- `ARMATURE_MODIFIER_NOT_RESTORED`
- `POSE_BONE_PARTIAL_RECONSTRUCTION`
- `BONE_CONSTRAINT_UNSUPPORTED`
- `BONE_DRIVER_UNSUPPORTED`
- `BONE_CUSTOM_SHAPE_UNSUPPORTED`
- `BONE_CUSTOM_PROPERTY_UNSUPPORTED`
- `SKINNING_WEIGHTS_NOT_RESTORED`

ウェイト情報が不足している場合の `SKINNING_WEIGHTS_NOT_RESTORED` と、シェイプキー、アニメーションの未対応診断は残す。

## 精度

独自モデルの直接変換と FBX 経由変換で、レスト行列の最大誤差は約 3.3e-7 だった。許容誤差は 1e-4。

## 性能

Blender 5.3.1。時間は計測用フックなし。ピークメモリは tracemalloc。

| 構造 | ボーン | 抽出 s | IR KB | 生成 s | 生成 KB | 生成ピーク MB | 再構築 s | 再構築ピーク MB |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 直列 | 10 | 0.001 | 36 | 0.030 | 59 | 4.6 | 0.039 | 4.2 |
| 直列 | 50 | 0.004 | 168 | 0.062 | 104 | 9.0 | 0.071 | 8.5 |
| 直列 | 100 | 0.007 | 334 | 0.100 | 160 | 15.3 | 0.097 | 14.6 |
| 直列 | 250 | 0.018 | 832 | 0.239 | 329 | 32.2 | 0.171 | 30.9 |
| 直列 | 500 | 0.038 | 1662 | 0.476 | 612 | 61.6 | 0.328 | 59.2 |
| 直列 | 1000 | 0.070 | 3323 | 0.926 | 1177 | 120.6 | 0.652 | 116.3 |
| 分岐 | 10 | 0.001 | 37 | 0.022 | 60 | 4.6 | 0.040 | 4.2 |
| 分岐 | 50 | 0.004 | 171 | 0.054 | 106 | 9.0 | 0.071 | 8.5 |
| 分岐 | 100 | 0.008 | 338 | 0.095 | 164 | 15.3 | 0.090 | 14.6 |
| 分岐 | 250 | 0.018 | 842 | 0.246 | 339 | 32.2 | 0.179 | 30.8 |
| 分岐 | 500 | 0.041 | 1682 | 0.418 | 632 | 61.6 | 0.302 | 59.2 |
| 分岐 | 1000 | 0.082 | 3354 | 0.952 | 1207 | 116.7 | 0.730 | 100.2 |

## FBX の制約

FBX 経由の比較基準は、再インポート後の Blender モデル。FBX インポーターはボーンの向き、名前、Modifier 名を変えることがある。Bone Collection、B-Bone、Pose のロックなどは FBX に含まれない場合がある。本ツールは再インポート後の状態を保持する。

## 対象外

- アニメーション（Issue #13）
- Constraint、Driver、カスタムシェイプの復元
- 衣装生成、自動リギング、人体寸法推定
