# UV・法線・カラー属性

## 目的

メッシュデータブロックの UV レイヤー、法線、カラー属性を IR へ抽出し、生成した Blender Python スクリプトで復元する。Issue #9 のマテリアル・テクスチャ復元の基盤となる。

この文書と実装は Issue #8（ロードマップ上の Issue G）に対応する。

## 処理の流れ

```text
Blender メッシュ
  -> UVExtractor / NormalExtractor / ColorAttributeExtractor
  -> MeshData
  -> validate_scene()
  -> PythonScriptGenerator
  -> 生成スクリプト
       create_meshes()
       restore_uv_layers(meshes, diagnostics)
       restore_normals(meshes, diagnostics)
       restore_color_attributes(meshes, diagnostics)
       create_objects(...)
       restore_hierarchy(...)
       restore_transforms(...)
```

表面情報はメッシュデータブロック単位で 1 回だけ復元する。同じ `mesh_id` を参照するオブジェクトは同じデータブロックを共有する。

## モジュール

| モジュール | 役割 |
|---|---|
| `extractors/uv.py` | UV レイヤーと明示的な UV シームの抽出 |
| `extractors/normal.py` | コーナー法線、カスタム法線、シャープエッジの抽出 |
| `extractors/color_attribute.py` | カラー属性の抽出 |
| `extractors/surface.py` | 一括読み出しとコーナー順の補助 |
| `generators/uv.py` | `restore_uv_layers` |
| `generators/normal.py` | `restore_normals` |
| `generators/color_attribute.py` | `restore_color_attributes` |
| `generators/surface.py` | コーナー対応付けと辺の対応付け |

## IR スキーマの拡張

既存の `UVLayerData`、`NormalData`、`ColorAttributeData` をそのまま使う。既存フィールドで表せない情報だけを、省略可能なフィールドとして追加した。

| 追加フィールド | 内容 | 既定値 |
|---|---|---|
| `NormalData.custom` | `True` はカスタム法線、`False` は計算法線、`None` は未記録 | `None` |
| `NormalData.encoded_custom_normals` | Blender の `custom_normal` 属性（`INT16_2D`）の生値 | `None` |
| `ColorAttributeData.active` | アクティブカラー属性 | `False` |
| `ColorAttributeData.active_render` | レンダリング用カラー属性 | `False` |
| `MeshData.sharp_edges` | シャープエッジの頂点ペア | `None` |
| `MeshData.seam_edges` | 明示的な UV シームの頂点ペア | `None` |

- 変更理由: 計算法線とカスタム法線の区別、カスタム法線の誤差なし復元、シャープエッジ、明示的な UV シーム、カラー属性の選択状態を保持するため。
- 既存 JSON との互換性: 追加フィールドがない JSON も読み込める。
- スキーマバージョン: `1.0.0` のまま。バージョンを上げると既存の `1.0.0` JSON が拒否されるため変更しない。
- マイグレーション: 不要。
- 制約: この拡張より前のツールが新しい JSON を読むと、`NormalData` と `ColorAttributeData` の追加フィールドは失われる。`MeshData` の追加フィールドは `unsupported` に残る。

`MeshData.unsupported` の `uv_layers`、`color_attributes`、`custom_normals` は `status: EXTRACTED` になる。旧 IR の `NOT_EXTRACTED` は引き続き未復元として診断する。

## UV

### 抽出

- `mesh.uv_layers` を順序どおりに読む。
- 座標は `layer.data[i].uv` をコーナー単位で保持する。
- アクティブ UV は `mesh.uv_layers.active_index`、レンダリング用 UV は `mesh.uv_layers.active_render_index`。
- 明示的なシームは `edge.use_seam` を頂点ペアで保持する。
- 座標を正規化、丸め、クランプしない。

### 復元

```python
layer = mesh.uv_layers.new(name=name)
layer.data.foreach_set('uv', values)
mesh.uv_layers.active_index = active
mesh.uv_layers.active_render_index = render
```

Blender 5.3.1 では UV レイヤーは最大 8 件。9 件目の `new()` は `None` を返す。超過分は `UV_LAYER_NOT_RESTORED` で診断する。

### シーム

コーナー間の UV 座標の不連続性は、コーナー単位の UV 座標としてそのまま保持する。明示的なシームフラグは `MeshData.seam_edges` に分けて保持し、辺の頂点ペアから対応付けて復元する。

### コーナー対応

`mesh.from_pydata()` の後、各面の `loop_start` と `loop.vertex_index` を IR の面の頂点順と比較する。一致すれば同じコーナー番号を使う。回転または反転だけの差異は対応付ける。対応付けできない場合は `CORNER_MAPPING_FAILED` の `RuntimeError` で停止する。Blender 5.3.1 の検証では、すべて同じコーナー順だった。

### 制約

- UV のピン留め（`pin_uv`）は保持しない。存在する場合は `UV_PIN_NOT_EXTRACTED` を出す。
- `uv_layer_clone` と `uv_layer_stencil` は保持しない。

## 法線

### 抽出

- コーナー法線は `mesh.corner_normals` から `NormalData(domain="LOOP")` へ保持する。
- 頂点法線と面法線は Blender が再計算する値であり、IR では別配列にしない。統合テストで比較する。
- カスタム法線かどうかは `mesh.has_custom_normals` で判定する。`sharp_face` 属性は計算法線のメッシュにも存在するため、判定には使わない。
- カスタム法線がある場合は、`custom_normal` 属性の `INT16_2D` 生値も保持する。
- シャープエッジは `edge.use_edge_sharp` を頂点ペアで保持する。
- スムーズフラグは従来どおり `smooth_flags`。

### 復元

1. `create_meshes()` でスムーズフラグを設定する。
2. `restore_normals()` でシャープエッジを設定する。
3. `custom=True` の場合だけカスタム法線を設定する。

カスタム法線の内部表現は、スムーズフラグとシャープエッジから決まる局所空間に依存する。そのため、シャープエッジを先に設定する。Blender 5.3.1 では、内部表現をそのまま書き込むと復号後の法線が一致した。

内部表現がない場合は `mesh.normals_split_custom_set()` を使う。この場合は再符号化による小さな誤差が生じる。

`custom=False` または `custom=None` の法線はカスタム法線として設定しない。

法線はメッシュのローカル空間の値である。負のスケールを持つオブジェクトでも、ローカル空間の法線を復元する。

## カラー属性

### 抽出と復元

- `mesh.color_attributes` を順序どおりに読む。
- データ型 `FLOAT_COLOR` / `BYTE_COLOR` とドメイン `POINT` / `CORNER` を保持する。
- アクティブ属性は `active_color_index`、レンダリング用属性は `render_color_index`。
- 復元は `mesh.color_attributes.new(name=..., type=..., domain=...)` と `data.foreach_set('color', values)`。

### 色空間

| 項目 | 内容 |
|---|---|
| `color` | リニア色空間 |
| `color_srgb` | sRGB 色空間 |
| IR の `ColorAttributeData.colors` | リニア色空間（`color`） |

抽出と復元の両方で `color` を使う。色空間変換は行わない。

Blender 5.3.1 では、`FLOAT_COLOR` の要素へ `item.color = (...)` と代入すると負の値が 0 に丸められた。`foreach_set('color', ...)` では負の値が保持されたため、生成コードは `foreach_set` を使う。

`BYTE_COLOR` は 8 bit に量子化される。元の値を量子化した時点の誤差と、ツールによる復元誤差は区別する。Blender 5.3.1 では、量子化済みの `BYTE_COLOR` を `color` 経由で往復させた復元誤差は 0 だった。

## バリデーション

エラー（生成を中止）:

- UV 座標数とコーナー数の不一致、UV 座標の次元、非有限値
- 法線数と domain の不一致、法線ベクトルの次元、非有限値
- カスタム法線内部表現の不正
- カラー属性の要素数不一致、RGBA の次元、非有限値
- UV レイヤー名、カラー属性名の重複
- アクティブ属性やレンダリング用属性の重複指定
- シャープエッジ、シームの不正な頂点

警告（部分復元）:

- 未対応のカラー属性型、未対応のドメイン
- UV レイヤー数の上限超過
- UV レイヤーとカラー属性の名前衝突
- 対応する辺がないシャープエッジ、シーム
- 長さ 0 のカスタム法線

## 診断情報

| コード | 内容 |
|---|---|
| `UV_LAYER_NOT_RESTORED` | UV レイヤーを作成できない |
| `UV_LAYER_RENAMED` | UV レイヤー名が変更された |
| `UV_SEAM_NOT_RESTORED` | UV シームに対応する辺がない |
| `CORNER_MAPPING_FAILED` | コーナーを対応付けられない（実行時エラー） |
| `CUSTOM_NORMALS_NOT_RESTORED` | カスタム法線を復元できない |
| `CUSTOM_NORMALS_REENCODED` | 内部表現がないためベクトルから再符号化する（INFO） |
| `NORMALS_CUSTOM_FLAG_UNKNOWN` | 旧 IR でカスタム法線かどうか不明（INFO） |
| `SHARP_EDGE_NOT_RESTORED` | シャープエッジに対応する辺がない |
| `UNSUPPORTED_COLOR_TYPE` | 未対応のカラー属性型 |
| `UNSUPPORTED_COLOR_DOMAIN` | 未対応のドメイン |
| `COLOR_ATTRIBUTE_RENAMED` | カラー属性名が変更された |
| `UV_PIN_NOT_EXTRACTED` | UV のピン留めを保持しない |

復元できた表面情報には未復元警告を出さない。アーマチュアなどの未復元診断は維持する。部分的にしか復元できない表面情報がある場合は `PARTIAL_SCENE_RECONSTRUCTION` を出す。

## テスト

- 単体テスト: `tests/unit/test_uv_extractor.py`、`test_uv_generator.py`、`test_normal_extractor.py`、`test_normal_generator.py`、`test_color_attribute_extractor.py`、`test_color_attribute_generator.py`
- 統合テスト: `tests/integration/test_surface_attribute_reconstruction.py`
- フィクスチャ: `tests/fixtures/generate_surface_attribute_models.py`

直接作成したモデルと、FBX へ書き出して再インポートしたモデルを分けて検証する。FBX テストでは、再インポート後の Blender データを比較基準にし、FBX 往復で失われた情報を別に記録する。

許容誤差は `1e-4`。法線方向の角度誤差も `1e-4` ラジアン。カスタム法線は内部表現をそのまま復元するため、既定の許容誤差を変更していない。

Blender 5.3.1 では、検証した全ケースで UV、法線、カラー属性の最大誤差は 0 だった。

## FBX 形式による制約

Blender 5.3.1 の既定設定で FBX へ書き出し、再インポートした場合、次の変化を確認した。これらはツールの変換前に起きている。

- アクティブ UV とレンダリング用 UV の選択が先頭レイヤーに戻る。
- 明示的な UV シームが失われる。
- スムーズフラグとシャープエッジが変わり、カスタム法線が付与される場合がある。
- カラー属性が `BYTE_COLOR` / `CORNER` になる。
- アクティブカラー属性とレンダリング用カラー属性の選択が先頭に戻る。
- 負の値や 1 を超える `FLOAT_COLOR` は `BYTE_COLOR` の範囲に丸められる。

## 性能計測

201 x 201 頂点の格子（頂点数 40401、面数 40000）に UV レイヤー 1 件と `FLOAT_COLOR` / `CORNER` のカラー属性を付けて計測した。

| 項目 | 値 |
|---|---|
| 抽出時間 | 約 0.53 秒 |
| コード生成時間（tracemalloc あり） | 約 26.8 秒 |
| 生成 Python ファイルサイズ | 23,830,622 バイト |
| 生成時 tracemalloc ピーク | 約 1,788 MiB |
| Blender での再構築時間（tracemalloc あり） | 約 19.5 秒 |
| 再構築時 tracemalloc ピーク | 約 1,645 MiB |
| 再構築前後の Blender プロセス RSS | 約 172 MiB -> 約 331 MiB |

tracemalloc のピークには構文検証時のコンパイラ内部メモリが含まれる。

## Issue #9 への引き継ぎ

- UV レイヤー名、順序、アクティブ UV、レンダリング用 UV は `MeshData.uv_layers` にある。
- カラー属性名は `MeshData.color_attributes` にある。色はリニア色空間。
- マテリアル復元は `restore_materials(meshes, objects, diagnostics)` に追加する。`main()` では表面情報の復元後に呼ばれる。
- マテリアルとスロットの復元は Issue #9 で実装した。詳細は [material_texture_reconstruction.md](material_texture_reconstruction.md) を参照する。
