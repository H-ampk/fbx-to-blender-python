# 階層構造・Transform 復元

## 目的

Issue #6 のコード生成を拡張し、オブジェクトの位置・回転・スケールと親子関係を復元する。複数オブジェクトからなるモデルを、元の空間配置に従って再構築する。

この文書と実装は Issue #7（ロードマップ上の Issue F）に対応する。

## 処理の流れ

```text
IR
  -> バリデーション（存在しない親、親子関係の循環）
  -> メッシュデータブロックの生成
  -> オブジェクトの生成（MESH、EMPTY、代替 EMPTY）
  -> 親子関係の設定
  -> matrix_parent_inverse の設定
  -> ローカル Transform の復元
  -> 依存グラフの更新
  -> 復元結果の検証
```

生成スクリプトの `main()` は次の順序で実行する。

```python
def main():
    ...
    meshes = create_meshes()
    objects = create_objects(meshes, collection, diagnostics)
    create_armatures(objects, collection, diagnostics)
    restore_hierarchy(objects, diagnostics)
    restore_transforms(objects, diagnostics)
    ...
    bpy.context.view_layer.update()
    verify_transforms(objects, diagnostics)
    return objects
```

## モジュール

| モジュール | 役割 |
|---|---|
| `generators/hierarchy.py` | 親子関係の検証、オブジェクト生成計画、`restore_hierarchy` |
| `generators/transform.py` | `restore_transforms` と `verify_transforms` |
| `generators/object.py` | MESH、EMPTY、代替 EMPTY の生成 |
| `generators/script.py` | 診断収集とスクリプト全体の組み立て |

## 設定順序と Blender API の挙動

Blender 5.3.1 で次を確認した。

- `child.parent = parent` は子の `location` を変えないが、`matrix_parent_inverse` を単位行列へ戻す。
- そのため、`matrix_parent_inverse` は親子関係を設定した後に代入する。先に代入すると失われる。
- `rotation_mode` を変更すると、Blender は新しいモードの回転値を変換して上書きする。そのため、回転モードを先に設定し、その後で対応する回転値を代入する。
- 親があるオブジェクトでは `matrix_local = matrix_parent_inverse @ matrix_basis`、`matrix_world = parent.matrix_world @ matrix_parent_inverse @ matrix_basis` となる。
- 親がないオブジェクトでは `matrix_parent_inverse` は `matrix_local` と `matrix_world` に影響しない。

## Transform の復元

生成コードへ次を埋め込む。

- `location`
- `rotation_mode`
- `rotation_euler`
- `rotation_quaternion`
- `rotation_axis_angle`
- `scale`
- `matrix_parent_inverse`

対応する回転モードは `XYZ`、`XZY`、`YXZ`、`YZX`、`ZXY`、`ZYX`、`QUATERNION`、`AXIS_ANGLE`。回転モードを設定した後、無効側の回転チャンネルを先に、有効な回転チャンネルを最後に代入する。

均一スケール、非均一スケール、負のスケール、0 のスケールをそのまま代入する。メッシュの頂点座標はローカル座標のままで、Transform を焼き込まない。

未対応の回転モードは `TRANSFORM_NOT_RESTORED` を出し、位置、スケール、`matrix_parent_inverse` だけを復元する。

## matrix_parent_inverse

IR の行列は行優先で保存している。`mathutils.Matrix(rows)` も外側の並びを行として扱うため、転置せずに代入する。

```python
from mathutils import Matrix

obj.matrix_parent_inverse = Matrix(matrix_data)
```

平行移動成分は各行の 4 列目にある。

## 親子関係の復元

`parent_id` を使い、`objects[object_id]` から生成済みオブジェクトを取得する。オブジェクト名は参照キーに使わない。

```python
child = objects[child_id]
parent = objects[parent_id]
child.parent = parent
```

単一の親子関係、複数の子、多段階の親子関係、複数のルート、EMPTY を親とするメッシュ、MESH を親とするメッシュに対応する。

存在しない親への参照と循環は、`validate_scene()` と `validate_hierarchy()` が生成前に検出し、コード生成を中止する。

## オブジェクトタイプ

| タイプ | 扱い |
|---|---|
| MESH | そのまま生成する |
| EMPTY | `bpy.data.objects.new(name, None)` で生成する |
| ARMATURE（抽出済み） | アーマチュアとして生成する。詳細は `docs/armature_reconstruction.md` |
| 未抽出の ARMATURE、CAMERA、LIGHT、OTHER | MESH、EMPTY、ARMATURE と同じ階層にある場合だけ EMPTY で代替する。それ以外は生成しない |

EMPTY はオブジェクト名、`object_id`、Transform、親子関係を保持する。IR に `empty_display` がある場合は表示形式と表示サイズも復元する。

代替したオブジェクトには `fbx_to_blender_substituted_from` カスタムプロパティを付け、元のタイプと代替理由を `OBJECT_SUBSTITUTED` に記録する。子オブジェクト側には `PARENT_SUBSTITUTED` を記録する。

ボーンへのペアレントなど `OBJECT` 以外の親子関係形式は、通常のオブジェクト親子関係としてのみ結び付け、`UNSUPPORTED_PARENT_TYPE` を出す。完全に復元したとは扱わない。

## 行列の検証

Issue #4 の方針どおり、再構築の基準は TRS と `matrix_parent_inverse` である。IR の `matrix_local` と `matrix_world` は比較用にだけ埋め込む。

`bpy.context.view_layer.update()` の後、再構築後の `matrix_local`、`matrix_world`、`matrix_parent_inverse` と IR の行列を許容誤差 `1e-4` で比較する。親がないオブジェクトでは `matrix_parent_inverse` が他の行列に影響しないため、単独でも比較する。ワールド空間の頂点座標は統合テストで比較する。差異がある場合は `TRANSFORM_MATRIX_MISMATCH` を出し、次のような原因候補を記録する。

- 未対応の回転モード
- 未対応の親子関係形式
- 親オブジェクトの代替
- delta Transform、コンストレイント、ドライバ、アニメーション
- 祖先オブジェクトの差異
- IR の行列スナップショットと TRS の不一致

行列を上書きして誤差を隠すことはしない。

## 診断情報

| コード | 内容 |
|---|---|
| `PARTIAL_SCENE_RECONSTRUCTION` | 未対応オブジェクト、代替オブジェクト、未対応の Transform / 親子関係、許容範囲を超えた行列誤差がある |
| `TRANSFORM_NOT_RESTORED` | 未対応の回転モード、delta Transform、または実行時にオブジェクトが見つからない |
| `PARENT_NOT_RESTORED` | 親子関係を復元できなかった |
| `PARENT_SUBSTITUTED` | 親オブジェクトを EMPTY で代替した |
| `OBJECT_SUBSTITUTED` | 未対応オブジェクトを EMPTY で代替した。元のタイプと理由を含む |
| `OBJECT_NOT_RESTORED` | 未対応オブジェクトを生成しなかった |
| `UNSUPPORTED_PARENT_TYPE` | `OBJECT` 以外の親子関係形式 |
| `PARENT_TYPE_UNKNOWN` | IR に親子関係の形式が記録されていない（INFO）。`OBJECT` として復元したという制約を明示する |
| `TRANSFORM_MATRIX_MISMATCH` | 再構築後の行列が IR の行列と許容範囲を超えて異なる |

復元できた Transform と親子関係には未復元警告を出さない。UV、マテリアル、アーマチュアなどの未復元診断は維持する。

## IR への追加情報

スキーマのフィールドは変更していない。既存の `ObjectData.unsupported` に次のキーを追加した。

| キー | 内容 |
|---|---|
| `parent_type` | `parent_type` と `parent_bone`。`OBJECT` 以外なら `present=true` |
| `delta_transform` | delta Transform が初期値以外かどうか |
| `drivers` | ドライバの有無 |
| `empty_display` | EMPTY の表示形式と表示サイズ |

これらのキーがない古い IR も読み込める。その場合、親子関係形式は `OBJECT` とみなし、`PARENT_TYPE_UNKNOWN` で制約を明示する。EMPTY の表示情報は復元しない。

## テスト

- 単体テスト: `tests/unit/test_transform_generator.py`、`tests/unit/test_hierarchy_generator.py`
- 統合テスト: `tests/integration/test_transform_reconstruction.py`
- フィクスチャ: `tests/fixtures/generate_transform_models.py`

統合テストでは、生成スクリプトだけを隔離ディレクトリへ置き、元の FBX、IR JSON、変換ツールがない状態で実行する。比較項目は、オブジェクト数とタイプ、親子関係、ローカル座標、ワールド座標、回転モード、回転値、スケール、`matrix_parent_inverse`、`matrix_local`、`matrix_world`、ワールド空間の頂点座標、メッシュの共有状態である。許容誤差は `1e-4`。Quaternion は符号反転を同じ回転として扱う。

Blender 5.3.1 では、対応範囲内の全ケースで行列とワールド空間の頂点座標の最大誤差は 0 だった。

## Issue #8 への引き継ぎ

- `restore_uvs(meshes, diagnostics)` が UV・法線・頂点カラーの拡張ポイントである。Issue #8 では `restore_uv_layers`、`restore_normals`、`restore_color_attributes` を追加し、`restore_uvs` は互換用として残した。
- 頂点座標はローカル座標のまま保持している。法線もローカル空間の値として復元し、オブジェクトの Transform を焼き込まない。
- 負のスケールを持つオブジェクトでは、ワールド空間で面の向きが反転して見える。法線の復元時はローカル空間の向きを基準にする。
- 共有メッシュは同じデータブロックを使う。UV や法線はメッシュ単位で復元する。
- `main()` の最後で `bpy.context.view_layer.update()` と `verify_transforms()` を実行する。新しい復元処理はこの前に追加する。
