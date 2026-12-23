"""画像データブロックの抽出。

元画像のバイト列を取得できる場合はそのまま保持する。
生成画像や未保存の編集画像は、Blender のピクセルバッファを float32 で保持する。
"""

from __future__ import annotations

import array
import base64
import hashlib
import sys
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any

from fbx_to_blender_python.extractors.helpers import diagnostic
from fbx_to_blender_python.schema import Diagnostic, ImagePayloadData, TextureData, make_id

UNSUPPORTED_SOURCES = {"SEQUENCE", "MOVIE", "TILED", "VIEWER"}
UNSUPPORTED_FORMATS = {"OPEN_EXR_MULTILAYER", "FFMPEG"}


def _basename(filepath: str) -> str | None:
    if not filepath:
        return None
    text = filepath.replace("\\", "/")
    name = PurePosixPath(text).name or PureWindowsPath(filepath).name
    return name or None


def _resolve_path(filepath: str) -> Path | None:
    if not filepath:
        return None
    resolved = filepath
    try:
        import bpy

        resolved = bpy.path.abspath(filepath)
    except Exception:
        if filepath.startswith("//"):
            return None
    return Path(resolved)


def _pixel_bytes(image: Any) -> bytes:
    width, height = int(image.size[0]), int(image.size[1])
    buffer = array.array("f", bytes(4 * width * height * 4))
    image.pixels.foreach_get(buffer)
    if sys.byteorder != "little":
        buffer.byteswap()
    return buffer.tobytes()


class TextureExtractor:
    """画像データブロックを TextureData と共有ペイロードへ変換する。"""

    def __init__(self, *, source_format: str = "FBX") -> None:
        self.source_format = source_format
        self.diagnostics: list[Diagnostic] = []
        self.payloads: list[ImagePayloadData] = []
        self._payload_by_hash: dict[tuple[str, str], str] = {}

    def extract(self, image: Any, texture_id: str) -> TextureData:
        name = str(image.name)
        source = str(getattr(image, "source", "FILE"))
        file_format = str(getattr(image, "file_format", "") or "") or None
        size = getattr(image, "size", (0, 0))
        width, height = int(size[0]), int(size[1])
        channels = int(getattr(image, "channels", 0) or 0)
        depth = int(getattr(image, "depth", 0) or 0)
        bit_depth = depth // channels if channels > 0 and depth > 0 else None
        colorspace = getattr(image, "colorspace_settings", None)
        filepath = str(getattr(image, "filepath", "") or "")
        packed = getattr(image, "packed_file", None)
        data = TextureData(
            texture_id=texture_id,
            name=name,
            file_format=file_format,
            color_space=str(colorspace.name) if colorspace is not None else None,
            width=width,
            height=height,
            relative_path=_basename(filepath),
            alpha_mode=str(getattr(image, "alpha_mode", "") or "") or None,
            channels=channels or None,
            bit_depth=bit_depth,
            is_float=bool(getattr(image, "is_float", False)),
            color_space_interop=_interop(colorspace),
            use_fake_user=bool(getattr(image, "use_fake_user", False)),
        )

        if source in UNSUPPORTED_SOURCES or file_format in UNSUPPORTED_FORMATS or bool(getattr(image, "is_multiview", False)):
            data.source_type = "UNSUPPORTED"
            data.status = "UNSUPPORTED"
            self._diag(
                "TEXTURE_SOURCE_UNSUPPORTED",
                f"画像 {name} のソース {source} / 形式 {file_format} は未対応のため画像データを抽出しません。",
                data,
                source=source,
            )
            return data

        dirty = bool(getattr(image, "is_dirty", False))
        if source == "GENERATED":
            data.source_type = "GENERATED"
            data.generated = {
                "generated_type": str(getattr(image, "generated_type", "BLANK")),
                "generated_color": [float(v) for v in getattr(image, "generated_color", (0.0, 0.0, 0.0, 1.0))],
                "use_generated_float": bool(getattr(image, "use_generated_float", False)),
            }
            self._store_pixels(image, data)
            return data

        if packed is not None:
            data.source_type = "FBX_EMBEDDED" if self.source_format == "FBX" else "PACKED"
            if dirty:
                self._store_pixels(image, data)
                return data
            try:
                raw = bytes(packed.data)
            except Exception as exc:
                self._fail(data, f"画像 {name} のパック済みデータを読めません: {exc}")
                return data
            if not raw:
                self._fail(data, f"画像 {name} のパック済みデータが空です。")
                return data
            data.payload_id = self._payload(raw, "ORIGINAL_BYTES", file_format)
            data.status = "AVAILABLE"
            return data

        path = _resolve_path(filepath)
        if path is None or not path.is_file():
            data.source_type = "MISSING"
            data.status = "MISSING"
            self._diag(
                "TEXTURE_FILE_NOT_FOUND",
                f"画像 {name} のファイルが見つかりません。画像データなしで復元します。",
                data,
                file_name=data.relative_path,
            )
            return data

        data.source_type = "EXTERNAL_FILE"
        if dirty:
            self._store_pixels(image, data)
            return data
        try:
            raw = path.read_bytes()
        except OSError as exc:
            self._fail(data, f"画像 {name} のファイルを読めません: {exc}")
            return data
        if not raw:
            self._fail(data, f"画像 {name} のファイルが空です。")
            return data
        data.payload_id = self._payload(raw, "ORIGINAL_BYTES", file_format)
        data.status = "AVAILABLE"
        return data

    def _store_pixels(self, image: Any, data: TextureData) -> None:
        if not data.width or not data.height:
            self._fail(data, f"画像 {data.name} のサイズが不正なためピクセルを抽出できません。")
            return
        try:
            raw = _pixel_bytes(image)
        except Exception as exc:
            self._fail(data, f"画像 {data.name} のピクセルを読めません: {exc}")
            return
        data.payload_id = self._payload(raw, "PIXEL_F32LE", data.file_format)
        data.status = "AVAILABLE"
        if data.source_type != "GENERATED":
            self._diag(
                "TEXTURE_PIXELS_FROM_BUFFER",
                f"画像 {data.name} は未保存の編集があるため、元のバイト列ではなくピクセルバッファを保持します。",
                data,
            )

    def _payload(self, raw: bytes, encoding: str, file_format: str | None) -> str:
        digest = hashlib.sha256(raw).hexdigest()
        key = (digest, encoding)
        existing = self._payload_by_hash.get(key)
        if existing is not None:
            return existing
        payload_id = make_id("payload", len(self.payloads))
        self.payloads.append(
            ImagePayloadData(
                payload_id=payload_id,
                sha256=digest,
                data=base64.b64encode(raw).decode("ascii"),
                size_bytes=len(raw),
                encoding=encoding,
                file_format=file_format,
            )
        )
        self._payload_by_hash[key] = payload_id
        return payload_id

    def _fail(self, data: TextureData, message: str) -> None:
        data.status = "FAILED"
        data.payload_id = None
        self._diag("TEXTURE_EMBED_FAILED", message, data)

    def _diag(self, code: str, message: str, data: TextureData, **context: Any) -> None:
        self.diagnostics.append(diagnostic("WARNING", code, message, texture_id=data.texture_id, **context))


def _interop(colorspace: Any) -> str | None:
    if colorspace is None:
        return None
    value = getattr(colorspace, "interop_id", None)
    if value is None:
        return None
    text = str(value)
    return text if text and text != "NONE" else None


def extract_textures(*args: object, **kwargs: object) -> None:
    raise NotImplementedError("TextureExtractor を使用してください。")
