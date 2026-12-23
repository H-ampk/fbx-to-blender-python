# メッシュ再構築コード生成

## 目的

Issue #5 で抽出した中間データ構造（IR）から、Blender Python API でメッシュを再構築する Python スクリプトを生成する。生成したスクリプトは `bpy` だけを使い、元の FBX、IR JSON、変換ツール本体なしで Blender 内で単独実行できる。

この文書と実装は Issue #6（ロードマップ上の Issue E）に対応する。

## 処理の流れ

```text
FBX
  -> FBXImporter
  -> SceneExtractor
  -> SceneData（IR）
  -> validate_scene()
  -> PythonScriptGenerator
  -> model.py
  -> Blender で実行
  -> 3D モデルの再構築
```

IR JSON を直接入力にもできる。コード生成処理は `bpy` に依存しないため、通常の Python でも実行できる。

## アーキテクチャ

| モジュール | 役割 |
|---|---|
| `generators/helpers.py` | 文字列・数値・インデックスのリテラル化、リスト整形、構文検証 |
| `generators/mesh.py` | `MeshData` 1 件分のメッシュ構築コード |
| `generators/object.py` | `ObjectData` 1 件分のオブジェクト構築コード |
| `generators/hierarchy.py` | 親子関係の復元コード（Issue #7） |
| `generators/transform.py` | Transform の復元コードと行列の検証（Issue #7） |
| `generators/script.py` | 検証、診断収集、スクリプト全体の組み立て、ファイル出力 |

後続 Issue では、生成スクリプト内の拡張ポイントと、`PythonScriptGenerator` の組み立て処理へ追加する。

## API

```python
from fbx_to_blender_python.generators import (
    MeshCodeGenerator,
    ObjectCodeGenerator,
    PythonScriptGenerator,
)

generator = PythonScriptGenerator()
source = generator.generate(scene)          # str
path = generator.write(scene, "model.py")   # Path

source = generator.generate_from_json(ir_json_text)
source = generator.generate_from_json_file("model.json")

mesh_body = MeshCodeGenerator().generate(mesh)     # 関数本体の断片
object_body = ObjectCodeGenerator().generate(obj)  # 関数本体の断片
```

`PythonScriptGenerator.generate()` は最初に `validate_scene()` を実行する。エラーがある場合は `GenerationError` を送出する。`code` に `VALIDATION_FAILED` が入り、`details` に各エラーが入る。生成後は `compile()` で構文を検証する。

`write()` は同じディレクトリの一時ファイルへ UTF-8、改行 LF で書いてから置き換える。生成に失敗した場合、既存の出力ファイルは変更しない。

## 生成コードの構成

```python
import bpy
from mathutils import Matrix

COLLECTION_NAME = 'ReconstructedModel'
STATIC_DIAGNOSTICS = [...]

def _build_mesh_0000(meshes):
    vertices = [...]
    edges = [...]
    faces = [...]
    smooth_flags = [...]
    mesh = bpy.data.meshes.new('SharedMesh')
    mesh.from_pydata(vertices, edges, faces)
    mesh.update()
    ...
    meshes['mesh-0000'] = mesh

def create_meshes():
    meshes = {}
    _build_mesh_0000(meshes)
    return meshes

def create_objects(meshes, collection=None, diagnostics=None):
    objects = {}
    _create_object(objects, meshes, collection, diagnostics,
                   object_id='object-0000', name='SharedA', mesh_id='mesh-0000')
    return objects

def create_collection():
    ...

def main():
    ...
    collection = create_collection()
    meshes = create_meshes()
    restore_uv_layers(meshes, diagnostics)
    restore_normals(meshes, diagnostics)
    restore_color_attributes(meshes, diagnostics)
    objects = create_objects(meshes, collection, diagnostics)
    create_armatures(...)
    restore_hierarchy(...)
    restore_transforms(...)
    restore_pose_bones(...)
    apply_weights(...)            # restore_vertex_groups -> restore_vertex_weights
    restore_armature_modifiers(...)
    enable_armature_modifiers(...)
    restore_materials(...)
    create_shape_keys(...)
    bpy.context.view_layer.update()
    verify_transforms(...)
    return objects

if __name__ == "__main__":
    main()
```

メッシュ構築関数名は連番から作る。メッシュ名やオブジェクト名は Python の変数名に使わない。参照は `meshes[mesh_id]` と `objects[object_id]` で管理する。

生成したメッシュ、オブジェクト、コレクションには、内部識別子を示すカスタムプロパティ `fbx_to_blender_mesh_id`、`fbx_to_blender_object_id`、`fbx_to_blender_collection` を付ける。

## 復元する情報

- 頂点座標（ローカル座標）
- 辺（孤立辺を含む）
- 面（三角形、四角形、N-gon。頂点順序と向きを保持し、自動三角形分割しない）
- 面ごとのスムーズフラグ
- UV レイヤー、UV シーム、シャープエッジ、カスタム法線、カラー属性（Issue #8）
- メッシュ名とオブジェクト名（`.001` などの接尾辞を含む）
- 共有メッシュ参照

孤立頂点、孤立辺、空メッシュにも対応する。`mesh.validate()` は形状を変更しうるため呼ばない。

スムーズフラグ数と面数が一致しない場合、生成時に `SMOOTH_FLAG_COUNT_MISMATCH` または `VALIDATION_FAILED` で中止する。実行時にも `_apply_smooth_flags()` が件数を確認し、不一致なら `RuntimeError` を送出する。IR の `smooth_flags` が空で面がある場合も、フラグを推測せず中止する。

同じ `mesh_id` を参照するオブジェクトは同じメッシュデータブロックを共有する。形状が同じでも `mesh_id` が異なれば別のデータブロックを作る。どのオブジェクトからも参照されないメッシュは `use_fake_user = True` にして保持する。

## 対象外のオブジェクトと未復元情報

Issue #7 以降は EMPTY も生成し、Transform と親子関係を復元する。詳細は [transform_reconstruction.md](transform_reconstruction.md) を参照する。

抽出済みの ARMATURE はアーマチュアとして生成する。未抽出の ARMATURE、CAMERA、LIGHT、OTHER は、MESH、EMPTY、ARMATURE と同じ階層にある場合だけ EMPTY で代替し、`OBJECT_SUBSTITUTED` を出力する。それ以外は生成せず、`OBJECT_NOT_RESTORED` を出力する。未対応の Transform や親子関係がある場合は `PARTIAL_SCENE_RECONSTRUCTION` などを出力する。IR の Transform 情報は変更しない。

シェイプキー、頂点グループ、モディファイア、アーマチュア、アニメーションが IR に存在する場合も、未復元として診断を出す。UV、法線、カラー属性は Issue #8 で復元する。マテリアルとテクスチャは Issue #9 で復元する。旧 IR で未抽出のまま残っている場合や、一部を復元できない場合だけ診断を出す。

## 既存シーン

生成スクリプトは既存のオブジェクト、マテリアル、ユーザー設定を削除・変更しない。生成モデルは毎回新しく作る専用コレクション `ReconstructedModel` にまとめる。同名のコレクションやオブジェクトが既にある場合は、Blender の標準的な命名処理で `.001` などが付く。オブジェクト名が変わった場合は `OBJECT_RENAMED` を出力する。

## 安全性と決定性

- 名前と識別子は `repr()` による Python 文字列リテラルとして埋め込む。引用符、改行、制御文字、単独サロゲートはエスケープされる。
- 座標は往復可能な最短の `repr(float)` で埋め込む。
- 非有限値、負のインデックス、型の不正は生成時に拒否する。
- 生成順序は IR の並び順に従う。時刻や絶対パスは埋め込まない。
- 生成スクリプトはファイル入出力や通信を行わない。

## CLI

```powershell
& $blender --background --factory-startup `
  --python main.py -- `
  --input model.fbx `
  --output model.py
```

生成スクリプトの実行:

```powershell
& $blender --background --factory-startup `
  --python-exit-code 1 `
  --python model.py
```

IR JSON から生成する場合は Blender が不要:

```powershell
python main.py --input-ir model.json --output model.py
```

`--input model.json` も IR JSON として扱う。`--output-ir model.json` と `--output model.json` による IR 出力は従来どおり使える。`--output model.py --output-ir model.json` を同時に指定すると両方を書き出す。

| 終了コード | 内容 |
|---|---|
| 0 | 成功 |
| 1 | 入力、バリデーション、生成、書き出しの失敗 |
| 2 | FBX 入力を Blender 外で実行した |

## テスト

- 単体テスト: `tests/unit/test_mesh_generator.py`、`test_object_generator.py`、`test_script_generator.py`。最小限の fake bpy で生成コードを実行する。
- 統合テスト: `tests/integration/test_mesh_reconstruction.py`。独自モデルを FBX へ出力し、CLI でコードを生成し、生成スクリプトだけを隔離ディレクトリへ置いて別の Blender プロセスで実行する。

統合テストでは、再構築時に元 FBX と IR JSON を削除し、隔離ディレクトリには `model.py` だけを置く。`PYTHONPATH` を空にし、変換ツールが import されていないことも確認する。

比較項目は、メッシュ数、MESH オブジェクト数、頂点数、辺数、面数、ローカル頂点座標、辺の接続、面の頂点順序、面の向き、スムーズフラグ、共有メッシュ参照、オブジェクト名である。頂点座標の許容誤差は `1e-4`。

Blender 5.3.1 では、検証した全ケースで辺のインデックス順序とトポロジーの両方が一致した。テストは両者を分けて記録する。

## 性能計測

Issue #5 と同じ 201 x 201 頂点の格子（頂点数 40401、辺数 80400、面数 40000）で計測した。環境は Windows、Blender 5.3.1、生成側は Python 3.14.6。

| 項目 | 値 |
|---|---|
| Python コード生成時間（tracemalloc なし） | 約 1.8 秒 |
| Python コード生成時間（tracemalloc あり） | 約 5.6 秒 |
| 生成時 tracemalloc ピーク | 約 654 MiB |
| Python ファイルサイズ | 5,096,372 バイト |
| Blender でのコード実行時間（tracemalloc あり） | 約 5.1 秒 |
| 実行時 tracemalloc ピーク | 約 552 MiB |
| 実行前後の Blender プロセス RSS | 約 171 MiB -> 約 291 MiB |
| 再構築後の頂点数 / 辺数 / 面数 | 40401 / 80400 / 40000 |

tracemalloc のピークには、構文検証時のコンパイラ内部メモリが含まれる。実際のプロセス増加量は RSS の差を目安にする。

今回は計測を優先し、Base64 圧縮やバイナリ形式などの最適化は行っていない。大規模モデルでファイルサイズや実行時間が問題になる場合は、後続 Issue として提案する。

## ライセンス

MIT ライセンスは変換ツール本体にのみ適用する。生成された Python スクリプトに含まれるモデルデータには、元モデルの利用規約が引き続き適用される。この旨は生成スクリプトの冒頭にも記す。実際のモデルを再構築できる生成済みスクリプトはリポジトリへ含めない。

## Issue #8 での拡張

`restore_uv_layers`、`restore_normals`、`restore_color_attributes` を追加した。互換用の `restore_uvs` は `restore_uv_layers` を呼ぶ。詳細は [surface_attributes.md](surface_attributes.md) を参照する。

## Issue #7 での拡張

`restore_transforms(objects, diagnostics)` と `restore_hierarchy(objects, diagnostics)` は Issue #7 で実装した。`objects` は `object_id` から Blender オブジェクトへの辞書である。詳細と Issue #8 への引き継ぎは [transform_reconstruction.md](transform_reconstruction.md) にある。
