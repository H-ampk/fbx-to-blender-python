# 中間データ構造（IR）

## 目的

FBX から読み込んだシーン情報を、Blender API（`bpy`）に依存しない中間データ構造として保持する。抽出処理とコード生成処理を分離し、再構築、変換精度の検証、後続機能の追加を同じスキーマ上で行う。

この文書と実装は Issue #4（ロードマップ上の Issue C）に対応する。再構築コード生成と実メッシュの組み立ては対象外である。FBX からのメッシュ抽出は Issue #5 で行い、抽出結果はこのスキーマへ格納する。

## 設計原則

- `bpy` を import しない。通常の Python で生成、検証、JSON 往復ができる。
- 標準ライブラリの `dataclasses` を使う。
- スキーマバージョンを持つ。現行は `1.0.0`。
- オブジェクト名と内部識別子を分離する。参照は内部識別子で行う。
- 未対応情報は破棄せず、`unsupported`、`original_type`、`diagnostics` に残す。
- 浮動小数点数は JSON 往復でも不必要に丸めない。
- 抽出処理とコード生成処理はこのモジュールに含めない。

## 全体構造

```text
SceneData
├── Metadata
├── Objects
│   ├── TransformData
│   ├── MeshData への参照（data_id）
│   ├── ArmatureData への参照（data_id）
│   └── 親オブジェクトへの参照（parent_id）
├── Meshes
│   ├── Vertices / Edges / Faces
│   ├── UVLayers（loop 単位）
│   ├── Normals / ColorAttributes
│   └── ShapeKeys
├── Materials
├── Textures
├── Armatures
│   └── Bones
├── Animations
└── Diagnostics
```

Blender と同様に、オブジェクトとメッシュ実体を分離する。複数オブジェクトが同じ `mesh_id` を参照できる。頂点グループとウェイトはオブジェクト単位、頂点・辺・面・UV・シェイプキーはメッシュ単位で保持する。

## 識別子

名前は Blender から取得した値をそのまま保持する。`.001` などの接尾辞は削除しない。同一ファイルを複数回インポートして名前が衝突しても、`object_id` などの内部識別子で区別する。

識別子は `{kind}-{連番4桁}` 形式とする。例: `object-0000`、`mesh-0001`。

同一入力に対する再現性のため、抽出側は次の順で安定ソートしてから `make_id()` で連番を振る想定である。

1. 種別（オブジェクト、メッシュなど）
2. Blender 上の名前
3. 親の名前（なければ空文字）
4. 同名が残る場合は出現順

識別子の生成規則と保持は Issue #4 で実装した。FBX 抽出時の採番は Issue #5 の `SceneExtractor` が、安定ソートのあと `make_id()` で行う。

## Metadata

| フィールド | 内容 |
|---|---|
| `schema_version` | IR スキーマのバージョン |
| `generator_version` | 生成ツールのバージョン |
| `blender_version` | 抽出に使った Blender のバージョン。未使用なら `null` |
| `source_format` | 入力形式。既定は `FBX` |
| `coordinate_system` | 既定は `RIGHT_HANDED_Z_UP` |
| `unit_system` | 既定は `METERS` |

入力ファイルの絶対パス、ユーザー名、マシン名など個人環境に依存する情報は保存しない。

## Transform の再構築基準

`TransformData` は次をすべて保持する。

- `location` / `rotation_mode` / `rotation_euler` / `rotation_quaternion` / `rotation_axis_angle` / `scale`
- `matrix_local` / `matrix_world` / `matrix_parent_inverse`

四元数は Blender と同じ `(w, x, y, z)`、軸角度は `(angle, x, y, z)` とする。角度の単位はラジアンである。

**再構築時の基準は TRS（位置、`rotation_mode` に対応する回転、スケール）と `matrix_parent_inverse` とする。** アニメーションはこれらのチャンネルを対象にするためである。行列は抽出時点のスナップショットであり、親子関係や変換結果の検証に使う。

TRS と行列が矛盾する場合、検証は警告または後続の比較 Issue で扱い、IR 自体は両方を保持したまま自動修正しない。

Issue #7 の再構築では、生成スクリプトが `bpy.context.view_layer.update()` の後に行列を比較し、差異があれば `TRANSFORM_MATRIX_MISMATCH` を出す。親子関係の形式、delta Transform、ドライバ、EMPTY の表示情報は `ObjectData.unsupported` に記録する。詳細は [transform_reconstruction.md](transform_reconstruction.md) を参照する。

## オブジェクト

`ObjectData` の分類は `MESH`、`ARMATURE`、`EMPTY`、`CAMERA`、`LIGHT`、`OTHER` とする。未対応タイプは `object_type="OTHER"` とし、Blender 上の元タイプ名を `original_type` に残す。検証時は警告を出す。

`data_id` は、メッシュなら `mesh_id`、アーマチュアなら `armature_id` を指す。カメラやライトの詳細データは後続で拡張する。

## メッシュと UV

頂点、辺、面の順序は抽出時の順序を保持する。面は三角形、四角形、N-gon を `list[int]` で表す。

UV は頂点単位ではなく、面コーナー（loop）単位で保持する。loop の順序は、`faces` の順に各面の頂点を走査した順とする。UV シームで同じ頂点が異なる UV を持っても情報を失わない。

Issue #8 では次の省略可能なフィールドを追加した。スキーマバージョンは `1.0.0` のままで、追加フィールドがない既存 JSON も読み込める。

- `NormalData.custom`: カスタム法線かどうか。`None` は未記録。
- `NormalData.encoded_custom_normals`: Blender の `custom_normal` 属性（`INT16_2D`）の生値。
- `ColorAttributeData.active` / `active_render`: アクティブカラー属性とレンダリング用カラー属性。
- `MeshData.sharp_edges` / `seam_edges`: シャープエッジと明示的な UV シームの頂点ペア。

`ColorAttributeData.colors` はリニア色空間の RGBA。詳細は [surface_attributes.md](surface_attributes.md) を参照する。

## ウェイト

頂点グループは疎な配列で表す。`(vertex_index, weight)` の組だけを保持し、明示的なゼロウェイトも残す。抽出時にウェイトを正規化しない。1 を超える値も、元データとして保持できる。検証では負値や非有限値をエラー、1 超を警告とする。Blender 5.3.1 は 0〜1 の外の値を保持できないため、再構築ではその値を丸めずに復元失敗として扱う。

`VertexGroupData.index` は元のグループ順序、`lock_weight` はロック状態、`ObjectData.active_vertex_group` はアクティブグループ。`MeshData.weight_membership_order` は頂点ごとの所属グループの格納順で、昇順の場合は省略する。`SkinningGroupReference.group_id` と `ArmatureModifierData.vertex_group_id` は `VertexGroupData.group_id` を参照する。いずれも省略可能で、スキーマバージョンは `1.0.0` のまま。

ボーン名と頂点グループ名の対応は `VertexGroupData.bone_name` に保持する。未設定ならグループ名をボーン名の候補として扱う。

## シェイプキー

Basis と相対シェイプキーを表現する。`coordinates` はメッシュ頂点数と同じ絶対座標である。`relative_key_id` が Basis を指す。

絶対シェイプキーは `relative=False` として保持できるが、再構築は後続 Issue の制約とする。検証では警告 `ABSOLUTE_SHAPE_KEY` を出す。

## マテリアルとテクスチャ

マテリアルは Principled 相当の要約（ベースカラー、メタリック、ラフネス、アルファ、エミッション）とテクスチャ参照を持つ。Issue #9 以降は `nodes` と `links` に対応シェーダーノードと接続を保持する。旧形式の `node_tree` は復元しない。詳細は [material_texture_reconstruction.md](material_texture_reconstruction.md) を参照する。

テクスチャは形式、色空間、解像度、ソース種別を持つ。画像本体は `SceneData.image_payloads` に Base64 で保持し、`payload_id` で参照する。旧形式の `embedded_data` も復元できる。個人環境の絶対パスは持たず、必要なら相対パスのみを `relative_path` に入れる。

## アニメーション

`AnimationCurveData` は `action_id`、`target_id`、`data_path`、`array_index`、キーフレーム、補間を保持できる。ハンドル、NLA、ドライバの詳細はアニメーション対応 Issue で拡張する。

## シリアライズ

- `scene_to_dict` / `scene_from_dict`
- `scene_to_json` / `scene_from_json`

タプルは JSON 配列になる。復元時に固定長ベクトルと行列はタプルへ戻す。未知キーは捨てずに `unsupported` または `Metadata.extra` に入れる。

NaN、Infinity、JSON にできない型は `SerializationError` で拒否する。未対応スキーマバージョンも復元時に拒否する。

## バリデーション

`validate_scene()` は元データを変更しない。エラーと警告を分ける。

検出する主なエラー:

- 内部識別子の重複
- 存在しない親オブジェクト、親子関係の循環
- 存在しないメッシュ / アーマチュア / マテリアル / テクスチャへの参照
- 不正な頂点インデックス、面の頂点数不足
- 不正なマテリアルインデックス
- UV 座標数と面コーナー数の不一致
- 存在しない親ボーン、ボーン階層の循環
- 不正なウェイト値
- シェイプキー頂点数の不一致
- 未対応スキーマバージョン

警告の例:

- 未対応オブジェクトタイプ
- 1 を超えるウェイト
- 絶対シェイプキー
- ボーンに対応しない頂点グループ

## 制約と未確定事項

- カメラ、ライトの詳細パラメータ
- マテリアルノードグラフの完全なスキーマ
- UV のピン留め、`uv_layer_clone`、`uv_layer_stencil`
- アニメーションのハンドル、コンストレイント、ドライバ
- 画像バイナリの埋め込み形式
- 抽出時の安定ソートが Blender の内部順とどこまで一致するか

## 著作権と入力モデル

中間データは元モデルの頂点座標、ウェイト、ボーン、テクスチャを含み得る。第三者モデルや商用アバターから作った IR は、元モデルの利用規約の対象になり得る。本ツールの MIT ライセンスはツール本体にのみ適用する。

- 第三者のアバターデータをリポジトリやテストに使わない
- 実在する商用アバターの座標やウェイトを保存・公開しない
- 実際の変換結果をリポジトリへコミットしない
- 外部サービスへモデルを送信しない
- テストデータは Python コードから独自生成する

## Issue #6 への引き継ぎ

メッシュ抽出は `MeshData` と `ObjectData` を埋める。再構築側は次を前提にできる。

- オブジェクト名は取得値のまま `name` に入っている
- `object_id` / `mesh_id` は安定ソート後の `make_id()` である
- 親子は `parent_id` で結ばれている
- 頂点、辺、面の順序が保持されている
- 三角形、四角形、N-gon が `faces` に入っている
- 共有メッシュは同じ `mesh_id` を参照する
- Transform は抽出済みだが、再構築は後続 Issue で扱う
- UV、マテリアル、ボーン詳細は未抽出で、`unsupported` と `diagnostics` で区別できる
- 抽出後のシーンは `validate_scene()` に成功する

## Issue #10 のアーマチュア拡張

スキーマバージョンは `1.0.0` のまま、省略可能なフィールドを追加した。`BoneData` のレスト座標はアーマチュア空間。`ArmatureData.collections`、`ObjectData.pose_bones`、`ObjectData.bone_parent`、`ModifierData.armature`、`ObjectData.skinning_references` を持つ。詳細は [armature_reconstruction.md](armature_reconstruction.md) を参照する。
