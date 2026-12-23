# マテリアル・テクスチャの抽出と復元

## 目的

Blender 上のマテリアル、シェーダーノード、画像を IR へ抽出し、生成 Python スクリプトで復元する。生成スクリプトは元の FBX、IR JSON、外部画像ファイル、変換ツールを必要としない。

この文書と実装は Issue #9（ロードマップ上の Issue H）に対応する。

## 処理の流れ

```text
Blender シーン
  -> MaterialExtractor / ShaderNodeExtractor / TextureExtractor
  -> SceneData（materials, textures, image_payloads, スロット）
  -> validate_scene()
  -> PythonScriptGenerator
  -> 生成スクリプト
       restore_materials(meshes, objects, diagnostics)
         create_images(diagnostics)
         create_materials(images, objects, diagnostics)
           restore_material_nodes(...)
           restore_material_links(...)
         restore_material_slots(...)
```

`restore_materials()` は表面情報、オブジェクト、親子関係、Transform の後に呼ばれる。

## モジュール

| モジュール | 役割 |
|---|---|
| `extractors/material.py` | マテリアル、描画設定、スロットの抽出 |
| `extractors/shader_node.py` | ノード、ソケット、接続の抽出 |
| `extractors/texture.py` | 画像とペイロードの抽出、重複排除 |
| `generators/material.py` | マテリアル復元データとスロット復元 |
| `generators/shader_node.py` | ノードと接続の復元ランタイム |
| `generators/texture.py` | 画像の復号、読み込み、パック |
| `material_validator.py` | マテリアル・画像の IR 検証 |

## IR スキーマ

既存の `MaterialData`、`TextureData`、`TextureReference`、`MeshData`、`ObjectData` を再利用し、省略可能なフィールドを追加した。

| 追加 | 内容 |
|---|---|
| `MaterialSlotData` | スロットの `link`（`DATA` / `OBJECT`）と `material_id`。`None` は空スロット |
| `MeshData.material_slots` | メッシュデータ側のスロット |
| `ObjectData.material_slot_bindings` | オブジェクト側のスロットと OBJECT リンク |
| `ShaderNodeData` | ノード ID、型、名前、ラベル、位置、ソケット、設定、画像参照 |
| `ShaderSocketData` | ソケット識別子、名前、番号、型、値、接続状態 |
| `ShaderLinkData` | 接続元・接続先のノード ID とソケット |
| `ImagePayloadData` | Base64 の画像データ、SHA-256、符号化 |
| `SceneData.image_payloads` | 共有ペイロード |
| `MaterialData.nodes` ほか | ノードグラフ、ビューポート表示、描画設定、バックフェースカリング |
| `TextureData.payload_id` ほか | ペイロード参照、アルファモード、チャンネル数、ビット深度、状態 |

- スキーマバージョンは `1.0.0` のまま。追加フィールドは省略可能で、既存 JSON を読み込める。
- マイグレーションは不要。
- `MaterialData.nodes` が `None` の旧 IR は従来どおり `MATERIALS_NOT_RESTORED` と診断し、復元しない。
- 既存の `ObjectData.material_slots` は旧 IR 用に残す。新しい抽出では `material_slot_bindings` を使う。
- マテリアルの参照は名前ではなく IR 内の ID で行う。

## マテリアル

Blender 5.3.1 で確認した API を使う。`Material.use_nodes` は Blender 6.0 で削除予定のため使わず、`node_tree` の有無でノード使用状態を記録する。旧 EEVEE の `blend_method` などは保持しない。

保持する描画設定:

- `surface_render_method`、`displacement_method`、`alpha_threshold`
- `use_transparency_overlap`、`show_transparent_back`
- `use_backface_culling`、`use_backface_culling_shadow`、`use_backface_culling_lightprobe_volume`
- `use_transparent_shadow`、`use_raytrace_refraction`
- `thickness_mode`、`use_thickness_from_shadow`、`volume_intersection_method`、`max_vertex_displacement`
- ビューポートの `diffuse_color`、`metallic`、`roughness`、`specular_color`、`specular_intensity`
- Cycles の一部設定

`MaterialData.base_color`、`metallic`、`roughness`、`alpha`、`emission` は Principled BSDF の入力値の要約。ビューポート表示は `viewport_*` に分けて保持する。

## マテリアルスロット

- メッシュの `materials` を順序どおり保持する。空スロットは `material_id=None`。
- 同じマテリアルを複数スロットで使う場合は同じ ID を参照する。
- 面ごとの `material_index` は `MeshData.material_indices`。
- オブジェクトの `OBJECT` リンクは `material_slot_bindings` に保持する。
- 共有メッシュのスロットはメッシュ単位で 1 回だけ復元し、オブジェクト固有の上書きは各オブジェクトで復元する。

## 対応シェーダーノード

Blender 5.3.1 で識別子を確認した。

必須対象:

`ShaderNodeBsdfPrincipled`、`ShaderNodeOutputMaterial`、`ShaderNodeTexImage`、`ShaderNodeNormalMap`、`ShaderNodeBump`、`ShaderNodeUVMap`、`ShaderNodeTexCoord`、`ShaderNodeMapping`、`ShaderNodeRGB`、`ShaderNodeValue`、`ShaderNodeMath`、`ShaderNodeMix`、`ShaderNodeValToRGB`、`ShaderNodeSeparateColor`、`ShaderNodeCombineColor`、`ShaderNodeAttribute`、`ShaderNodeVertexColor`

追加対象:

`ShaderNodeMixRGB`、`ShaderNodeSeparateXYZ`、`ShaderNodeCombineXYZ`、`ShaderNodeInvert`、`ShaderNodeEmission`、`ShaderNodeMixShader`、`ShaderNodeAddShader`、`ShaderNodeBsdfTransparent`、`ShaderNodeBsdfDiffuse`、`ShaderNodeVectorMath`、`ShaderNodeGamma`、`ShaderNodeHueSaturation`、`ShaderNodeBrightContrast`、`ShaderNodeClamp`、`ShaderNodeMapRange`、`ShaderNodeTangent`、`ShaderNodeFresnel`、`ShaderNodeLayerWeight`、`ShaderNodeDisplacement`、`NodeReroute`、`NodeFrame`

これ以外のノードは IR に記録するが復元しない。任意のノードグラフを完全に復元できるとは保証しない。

Principled BSDF の入力は、ノードに実際に存在するソケットをすべて読む。ソケット名を固定的に仮定しない。各ソケットは `is_linked` で接続状態を区別する。接続中の入力値も保持する。

### 復元順序

1. マテリアルを生成する。
2. 対応ノードをすべて生成する。
3. ノード固有の設定を復元する。
4. ソケットの入力値を復元する。
5. 画像を関連付ける。
6. 接続を復元する。
7. アクティブな Material Output を復元する。

### ソケットの特定

1. 識別子が一致するソケットが 1 件ならそれを使う。
2. 識別子がない場合、名前と型が一致するソケットが 1 件ならそれを使う。
3. 番号位置のソケットの名前と型が一致すればそれを使う。
4. 見つからなければ `MATERIAL_SOCKET_NOT_FOUND` を出す。接続できない場合は `MATERIAL_LINK_NOT_RESTORED` を出す。

### UV・カラー属性

`ShaderNodeUVMap`、`ShaderNodeNormalMap`、`ShaderNodeTangent` の `uv_map` と、`ShaderNodeVertexColor` の `layer_name` を保持する。参照先が `MeshData.uv_layers` または `MeshData.color_attributes` にない場合は `MATERIAL_UV_MAP_NOT_FOUND` または `MATERIAL_COLOR_ATTRIBUTE_NOT_FOUND` を出す。空の参照名はアクティブな属性を意味するため診断しない。

## 画像

| `source_type` | 判定 | 保存 |
|---|---|---|
| `EXTERNAL_FILE` | `FILE` でパックされておらず、ファイルが存在する | 元ファイルのバイト列 |
| `FBX_EMBEDDED` | パック済みで、抽出元が FBX | パック済みバイト列 |
| `PACKED` | パック済みで、抽出元が FBX 以外 | パック済みバイト列 |
| `GENERATED` | `GENERATED` | float32 ピクセルバッファ |
| `MISSING` | ファイルが見つからない | なし |
| `UNSUPPORTED` | `SEQUENCE`、`MOVIE`、`TILED`、`VIEWER`、マルチレイヤーなど | なし |

FBX インポーターは埋め込み画像をパック済み画像にする。パック済み画像が FBX 由来かどうかは、抽出元の形式で区別する。

未保存の編集がある画像は、元バイト列ではなくピクセルバッファを保持し、`TEXTURE_PIXELS_FROM_BUFFER` を出す。

元バイト列は再エンコードしない。解像度変更や色空間変換もしない。

生成画像は `PIXEL_F32LE`（RGBA float32 リトルエンディアン）で保持する。復元時は同じサイズとバッファ種別で画像を作り、ピクセルを書き込んでパックする。復元後の画像ソースはパック済み `FILE` になる。

float の生成画像を `STRAIGHT` のままパックすると、Blender 5.3.1 では保存後の再読み込みで RGB にアルファが掛かる。そのため、この場合だけ `CHANNEL_PACKED` にして `TEXTURE_ALPHA_MODE_ADJUSTED` を出す。

### 埋め込みと復元

画像データは Base64 で生成スクリプトへ埋め込む。復元時は次の順に処理する。

1. Base64 を復号し、SHA-256 を確認する。
2. 一時ディレクトリへ書き出す。
3. `bpy.data.images.load(..., check_existing=False)` で読み込む。
4. 色空間とアルファモードを復元する。
5. `image.pack()` でパックする。
6. 例外時も一時ディレクトリを削除する。

復元後の `filepath` は `//ファイル名` とし、元環境の絶対パスは使わない。ネットワーク通信は行わない。

### 重複排除

同じバイト列と同じ符号化のペイロードは SHA-256 で 1 件にまとめる。色空間やアルファモードが異なる画像データブロックは、別の `TextureData` として保持し、同じペイロードを参照する。

### 色空間

色空間名と `interop_id` を保持する。復元先で同名の色空間を設定できればそれを使う。できない場合は同じ `interop_id` の色空間を探し、見つからなければ `COLORSPACE_UNSUPPORTED` を出す。法線マップや数値テクスチャの `Non-Color` はそのまま保持する。

## バリデーション

エラー（生成を中止）:

- マテリアル ID、ノード ID、ペイロード ID の重複
- 存在しないマテリアル、画像、ペイロードへの参照
- スロットのリンク不正、スロット数の不一致
- 面数と `material_index` 数の不一致、範囲外の `material_index`
- 存在しないノードへの接続、不正なソケット参照
- Base64 不正、ハッシュ不一致、ペイロードサイズ不一致
- 非有限値
- 不正な画像サイズ、チャンネル数、ビット深度

警告（部分復元）:

- 欠損画像、未対応の画像ソース、抽出失敗
- 未対応ノード、未対応ノードを含む接続
- 旧形式の `node_tree`

## 診断

| コード | 内容 |
|---|---|
| `MATERIAL_NODE_UNSUPPORTED` | 未対応ノード |
| `MATERIAL_SOCKET_NOT_FOUND` | ソケットが見つからない |
| `MATERIAL_LINK_NOT_RESTORED` | 接続を復元できない |
| `TEXTURE_FILE_NOT_FOUND` | 欠損画像 |
| `TEXTURE_SOURCE_UNSUPPORTED` | 未対応の画像ソース |
| `TEXTURE_EMBED_FAILED` | 画像データを抽出できない |
| `TEXTURE_RESTORE_FAILED` | 画像の読み込みやパックに失敗 |
| `COLORSPACE_UNSUPPORTED` | 色空間を利用できない |
| `MATERIAL_PARTIAL_RECONSTRUCTION` | マテリアルの部分復元 |
| `MATERIAL_UV_MAP_NOT_FOUND` | UV 参照先がない |
| `MATERIAL_COLOR_ATTRIBUTE_NOT_FOUND` | カラー属性参照先がない |
| `MATERIAL_SLOT_NOT_RESTORED` | スロットを復元できない |
| `MATERIAL_NODE_SETTING_NOT_RESTORED` | ノード設定を復元できない |
| `MATERIAL_SOCKET_VALUE_NOT_RESTORED` | ソケット値を復元できない |
| `MATERIAL_RENAMED` / `TEXTURE_RENAMED` / `MATERIAL_NODE_RENAMED` | 名前の衝突 |

アーマチュア、ウェイト、シェイプキー、アニメーションの未復元診断は維持する。

## 未対応

- カスタムノードグループ
- 上記以外のプロシージャルノード
- UDIM、動画、連番画像、マルチレイヤー
- OSL、外部レンダラー専用ノード
- Unity 専用シェーダー、lilToon、Poiyomi
- マテリアルのアニメーションとドライバ

## テスト

- 単体テスト: `tests/unit/test_material_ir.py`、`tests/unit/test_material_extractor.py`
- 統合テスト: `tests/integration/test_material_texture_reconstruction.py`
- フィクスチャ: `tests/fixtures/generate_material_models.py`

Blender 直接変換と FBX 経由変換を分けて検証する。FBX 経由では再インポート後の Blender データを比較基準にする。許容誤差は `1e-4`。検証した全ケースで、ソケット値、カラーランプ、ノード位置、画像ピクセルの最大誤差は 0 だった。

## FBX 形式による制約

Blender 5.3.1 の既定設定で FBX へ書き出し、再インポートした場合、次の変化を確認した。ツールの変換前に起きている。

- インポーターが未接続の Normal Map ノードを追加する。
- 空スロット、重複スロット、`OBJECT` リンクが失われ、面ごとの `material_index` が振り直される。
- Color Ramp、Mix、Math、Vertex Color などのノードは FBX に保持されない。
- UV Map ノードや Separate Color ノードが別の構成へ置き換わる。

## 性能計測

独自生成した PNG で計測した。生成時と再構築時のピークは tracemalloc。

| ケース | 画像バイト | 抽出 | 生成 | 生成ファイル | 生成ピーク | 再構築 | 再構築ピーク | RSS 後 |
|---|---|---|---|---|---|---|---|---|
| 512 | 531,471 | 0.014 秒 | 0.31 秒 | 890,592 | 12.4 MiB | 0.21 秒 | 10.4 MiB | 202 MiB |
| 1024 | 1,080,047 | 0.020 秒 | 0.59 秒 | 1,736,317 | 18.8 MiB | 0.34 秒 | 15.3 MiB | 208 MiB |
| 2048 | 2,223,181 | 0.047 秒 | 1.08 秒 | 3,498,652 | 34.3 MiB | 0.66 秒 | 27.4 MiB | 233 MiB |
| 4096 | 4,679,543 | 0.128 秒 | 2.23 秒 | 7,285,540 | 67.2 MiB | 2.33 秒 | 53.1 MiB | 290 MiB |
| 512+1024+2048 | 3,834,697 | 0.073 秒 | 1.89 秒 | 6,014,351 | 59.5 MiB | 1.14 秒 | 47.7 MiB | 260 MiB |
| 1024 を 4 マテリアルで共有 | 1,080,047 | 0.021 秒 | 0.64 秒 | 1,781,401 | 24.1 MiB | 0.38 秒 | 20.4 MiB | 216 MiB |

Base64 により画像データは約 4/3 倍になる。生成ファイルには復元ランタイムの固定分も含まれる。生成時は IR の Base64 文字列と生成コードが同時にメモリ上にある。

## Issue #10 および #25 への引き継ぎ

- アーマチュアの拡張ポイント `create_armatures()` は維持している。
- 画像ペイロードは Base64 のまま埋め込んでいる。圧縮、分割、メモリ削減は Issue #25 で扱う。
- 生成画像の `PIXEL_F32LE` は非圧縮のため、PNG より大きくなりやすい。
