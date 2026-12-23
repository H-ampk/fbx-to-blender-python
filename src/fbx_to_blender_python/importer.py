"""Blender 標準の FBX インポーターを呼び出すモジュール。

ファイル検証は通常の Python でも実行できる。実際の読み込みは Blender 内の
`bpy.ops.import_scene.fbx()` を使う。頂点座標などの詳細抽出は extractors が行う。
"""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any


FBX_BINARY_MAGIC = b"Kaydara FBX Binary"
ALLOWED_AXES = ("X", "Y", "Z", "-X", "-Y", "-Z")
OBJECT_CATEGORIES = ("MESH", "ARMATURE", "EMPTY", "CAMERA", "LIGHT", "OTHER")


class FBXImportError(Exception):
    """FBX インポート処理の基底例外。"""

    def __init__(
        self,
        message: str,
        *,
        code: str,
        leftover_objects: list[str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.leftover_objects = leftover_objects or []


class FBXFileNotFoundError(FBXImportError):
    def __init__(self, filepath: Path) -> None:
        super().__init__(f"FBX ファイルが存在しません: {filepath}", code="FILE_NOT_FOUND")


class FBXInvalidExtensionError(FBXImportError):
    def __init__(self, filepath: Path) -> None:
        super().__init__(
            f"拡張子が .fbx ではありません: {filepath}",
            code="INVALID_EXTENSION",
        )


class FBXEmptyFileError(FBXImportError):
    def __init__(self, filepath: Path) -> None:
        super().__init__(f"FBX ファイルが空です: {filepath}", code="EMPTY_FILE")


class FBXUnreadableFileError(FBXImportError):
    def __init__(self, filepath: Path, reason: str) -> None:
        super().__init__(
            f"FBX ファイルを読み込めません: {filepath} ({reason})",
            code="UNREADABLE",
        )


class FBXCorruptFileError(FBXImportError):
    def __init__(self, filepath: Path, reason: str) -> None:
        super().__init__(
            f"FBX ファイルが不正または破損しています: {filepath} ({reason})",
            code="CORRUPT_FBX",
        )


class FBXInvalidOptionsError(FBXImportError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="INVALID_OPTIONS")


class FBXBlenderAPIError(FBXImportError):
    def __init__(self, message: str, leftover_objects: list[str] | None = None) -> None:
        super().__init__(message, code="BLENDER_API", leftover_objects=leftover_objects)


class FBXEmptyImportError(FBXImportError):
    def __init__(self, filepath: Path, leftover_objects: list[str] | None = None) -> None:
        super().__init__(
            f"FBX のインポート結果が空です: {filepath}",
            code="EMPTY_IMPORT",
            leftover_objects=leftover_objects,
        )


def _axis_name(axis: str) -> str:
    return axis[-1]


@dataclass
class ImportOptions:
    """Blender 5.3.1 の `import_scene.fbx` で確認した設定。"""

    global_scale: float = 1.0
    use_manual_orientation: bool = False
    axis_forward: str = "-Z"
    axis_up: str = "Y"
    bake_space_transform: bool = False
    use_anim: bool = True
    anim_offset: float = 1.0
    use_custom_normals: bool = True
    use_custom_props: bool = True
    use_custom_props_enum_as_string: bool = True
    ignore_leaf_bones: bool = False
    force_connect_children: bool = False
    automatic_bone_orientation: bool = False
    primary_bone_axis: str = "Y"
    secondary_bone_axis: str = "X"
    use_prepost_rot: bool = True

    def validate(self) -> None:
        if self.global_scale <= 0:
            raise FBXInvalidOptionsError("global_scale は 0 より大きい必要があります。")
        for field_name in ("axis_forward", "axis_up", "primary_bone_axis", "secondary_bone_axis"):
            value = getattr(self, field_name)
            if value not in ALLOWED_AXES:
                raise FBXInvalidOptionsError(f"{field_name} が不正です: {value}")
        if _axis_name(self.axis_forward) == _axis_name(self.axis_up):
            raise FBXInvalidOptionsError("axis_forward と axis_up に同じ軸は指定できません。")
        if _axis_name(self.primary_bone_axis) == _axis_name(self.secondary_bone_axis):
            raise FBXInvalidOptionsError(
                "primary_bone_axis と secondary_bone_axis に同じ軸は指定できません。"
            )

    def to_operator_kwargs(self) -> dict[str, Any]:
        self.validate()
        return {
            "global_scale": self.global_scale,
            "use_manual_orientation": self.use_manual_orientation,
            "axis_forward": self.axis_forward,
            "axis_up": self.axis_up,
            "bake_space_transform": self.bake_space_transform,
            "use_anim": self.use_anim,
            "anim_offset": self.anim_offset,
            "use_custom_normals": self.use_custom_normals,
            "use_custom_props": self.use_custom_props,
            "use_custom_props_enum_as_string": self.use_custom_props_enum_as_string,
            "ignore_leaf_bones": self.ignore_leaf_bones,
            "force_connect_children": self.force_connect_children,
            "automatic_bone_orientation": self.automatic_bone_orientation,
            "primary_bone_axis": self.primary_bone_axis,
            "secondary_bone_axis": self.secondary_bone_axis,
            "use_prepost_rot": self.use_prepost_rot,
        }


@dataclass
class ImportedObjectInfo:
    """通常の Python でも扱える、インポート済みオブジェクトの要約。"""

    name: str
    object_type: str
    category: str
    parent_name: str | None
    children_names: list[str] = field(default_factory=list)


@dataclass
class ImportResult:
    """インポート結果。`blender_objects` は Blender 内でのみ有効。"""

    filepath: Path
    success: bool
    objects: list[ImportedObjectInfo]
    object_count: int
    root_object_names: list[str]
    warnings: list[str]
    duration_seconds: float
    leftover_objects: list[str] = field(default_factory=list)
    blender_objects: list[Any] = field(default_factory=list, repr=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "filepath": str(self.filepath),
            "success": self.success,
            "objects": [asdict(item) for item in self.objects],
            "object_count": self.object_count,
            "root_object_names": list(self.root_object_names),
            "warnings": list(self.warnings),
            "duration_seconds": self.duration_seconds,
            "leftover_objects": list(self.leftover_objects),
        }


def classify_object_type(object_type: str) -> str:
    if object_type in {"MESH", "ARMATURE", "EMPTY", "CAMERA", "LIGHT"}:
        return object_type
    return "OTHER"


def validate_fbx_path(filepath: str | Path) -> Path:
    """存在、拡張子、読み込み可否、空ファイル、バイナリヘッダを検証する。"""
    path = Path(filepath)
    if not path.exists():
        raise FBXFileNotFoundError(path)
    if not path.is_file():
        raise FBXUnreadableFileError(path, "ファイルではありません")
    if path.suffix.lower() != ".fbx":
        raise FBXInvalidExtensionError(path)
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise FBXUnreadableFileError(path, str(exc)) from exc
    if size == 0:
        raise FBXEmptyFileError(path)
    try:
        with path.open("rb") as handle:
            header = handle.read(len(FBX_BINARY_MAGIC))
    except OSError as exc:
        raise FBXUnreadableFileError(path, str(exc)) from exc
    if header != FBX_BINARY_MAGIC:
        raise FBXCorruptFileError(path, "バイナリ FBX ヘッダではありません")
    return path.resolve()


def _require_bpy() -> Any:
    try:
        import bpy
    except ImportError as exc:
        raise FBXBlenderAPIError("bpy は Blender 内でのみ利用できます。") from exc
    return bpy


def _object_pointers(bpy_module: Any) -> set[int]:
    return {obj.as_pointer() for obj in bpy_module.data.objects}


def _new_objects(bpy_module: Any, before: set[int]) -> list[Any]:
    return [obj for obj in bpy_module.data.objects if obj.as_pointer() not in before]


def _build_object_infos(objects: list[Any]) -> tuple[list[ImportedObjectInfo], list[str], list[str]]:
    imported_names = {obj.name for obj in objects}
    children_map: dict[str, list[str]] = {obj.name: [] for obj in objects}
    infos: list[ImportedObjectInfo] = []
    warnings: list[str] = []
    roots: list[str] = []

    for obj in objects:
        parent_name = obj.parent.name if obj.parent is not None else None
        if parent_name in children_map:
            children_map[parent_name].append(obj.name)
        if parent_name is None or parent_name not in imported_names:
            roots.append(obj.name)
        category = classify_object_type(obj.type)
        if category == "OTHER":
            warnings.append(f"未対応のオブジェクトを保持しています: {obj.name} ({obj.type})")
        infos.append(
            ImportedObjectInfo(
                name=obj.name,
                object_type=obj.type,
                category=category,
                parent_name=parent_name,
            )
        )

    for info in infos:
        info.children_names = sorted(children_map[info.name])
    infos.sort(key=lambda item: item.name)
    return infos, sorted(roots), warnings


class FBXImporter:
    """FBX を検証し、Blender 標準インポーターで読み込む。"""

    def import_file(
        self,
        filepath: str | Path,
        options: ImportOptions | None = None,
    ) -> ImportResult:
        path = validate_fbx_path(filepath)
        import_options = options or ImportOptions()
        operator_kwargs = import_options.to_operator_kwargs()
        bpy = _require_bpy()

        before = _object_pointers(bpy)
        started = time.perf_counter()
        try:
            result = bpy.ops.import_scene.fbx(filepath=str(path), **operator_kwargs)
        except Exception as exc:
            leftover = [obj.name for obj in _new_objects(bpy, before)]
            raise FBXBlenderAPIError(
                f"Blender の FBX インポートに失敗しました: {path} ({exc})",
                leftover_objects=leftover,
            ) from exc

        duration = time.perf_counter() - started
        if "FINISHED" not in result:
            leftover = [obj.name for obj in _new_objects(bpy, before)]
            raise FBXBlenderAPIError(
                f"Blender の FBX インポートが完了しませんでした: {path} ({sorted(result)})",
                leftover_objects=leftover,
            )

        bpy.context.view_layer.update()
        imported = _new_objects(bpy, before)
        if not imported:
            raise FBXEmptyImportError(path)

        infos, roots, warnings = _build_object_infos(imported)
        return ImportResult(
            filepath=path,
            success=True,
            objects=infos,
            object_count=len(infos),
            root_object_names=roots,
            warnings=warnings,
            duration_seconds=duration,
            blender_objects=imported,
        )


def import_fbx(filepath: str | Path, options: ImportOptions | None = None) -> ImportResult:
    """既存コード向けの薄い入口。"""
    return FBXImporter().import_file(filepath, options)
