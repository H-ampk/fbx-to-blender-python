"""画像データブロックの復元ランタイム。bpy には依存しない。"""

from __future__ import annotations

TEXTURE_RUNTIME = '''
_IMAGE_SUFFIXES = {
    'PNG': '.png',
    'JPEG': '.jpg',
    'OPEN_EXR': '.exr',
    'TARGA': '.tga',
    'TARGA_RAW': '.tga',
    'TIFF': '.tif',
    'BMP': '.bmp',
    'HDR': '.hdr',
    'WEBP': '.webp',
    'AVIF': '.avif',
    'DPX': '.dpx',
    'CINEON': '.cin',
    'JPEG2000': '.jp2',
    'IRIS': '.rgb',
}


def _decode_image_payload(payload_id, diagnostics):
    payload = IMAGE_PAYLOADS.get(payload_id)
    if payload is None:
        _diagnose(diagnostics, 'WARNING', 'TEXTURE_RESTORE_FAILED', f"画像ペイロード {payload_id} がありません。", payload_id=payload_id)
        return None
    try:
        raw = base64.b64decode(payload['data'].encode('ascii'), validate=True)
    except (ValueError, UnicodeEncodeError) as exc:
        _diagnose(diagnostics, 'WARNING', 'TEXTURE_RESTORE_FAILED', f"画像ペイロード {payload_id} を復号できません: {exc}", payload_id=payload_id)
        return None
    if hashlib.sha256(raw).hexdigest() != payload['sha256']:
        _diagnose(diagnostics, 'WARNING', 'TEXTURE_RESTORE_FAILED', f"画像ペイロード {payload_id} の SHA-256 が一致しません。", payload_id=payload_id)
        return None
    return raw


def _image_suffix(texture):
    suffix = _IMAGE_SUFFIXES.get(texture.get('file_format') or '')
    if suffix:
        return suffix
    name = texture.get('relative_path') or texture.get('name') or ''
    dot = name.rfind('.')
    if dot >= 0:
        candidate = name[dot:].lower()
        if candidate.isascii() and 2 <= len(candidate) <= 6 and candidate[1:].isalnum():
            return candidate
    return '.img'


def _load_image_bytes(texture, raw, diagnostics):
    folder = tempfile.TemporaryDirectory(prefix='blender_texture_')
    image = None
    try:
        path = Path(folder.name) / ('image' + _image_suffix(texture))
        path.write_bytes(raw)
        image = bpy.data.images.load(str(path), check_existing=False)
        _restore_colorspace(image, texture, diagnostics)
        _restore_alpha_mode(image, texture, diagnostics)
        image.pack()
        if image.packed_file is None:
            _diagnose(diagnostics, 'WARNING', 'TEXTURE_RESTORE_FAILED', f"画像 {texture['name']!r} をパックできません。", texture_id=texture['texture_id'])
    except Exception as exc:
        _diagnose(diagnostics, 'WARNING', 'TEXTURE_RESTORE_FAILED', f"画像 {texture['name']!r} を読み込めません: {exc}", texture_id=texture['texture_id'])
        image = None
    finally:
        folder.cleanup()
    return image


def _load_image_pixels(texture, raw, diagnostics):
    width = int(texture['width'])
    height = int(texture['height'])
    try:
        values = array.array('f')
        values.frombytes(raw)
        if sys.byteorder != 'little':
            values.byteswap()
        if len(values) != width * height * 4:
            raise ValueError('pixel count mismatch')
        image = bpy.data.images.new(
            texture['name'],
            width,
            height,
            alpha=True,
            float_buffer=bool(texture.get('is_float')),
        )
        _restore_colorspace(image, texture, diagnostics)
        _restore_alpha_mode(image, texture, diagnostics)
        if texture.get('is_float') and (texture.get('alpha_mode') or 'STRAIGHT') == 'STRAIGHT':
            # Blender 5.3.1 は float 画像を乗算済み EXR としてパックする。
            # STRAIGHT のまま保存すると再読み込み時に RGB へアルファが掛かる。
            image.alpha_mode = 'CHANNEL_PACKED'
            texture['_alpha_adjusted'] = True
            _diagnose(
                diagnostics,
                'INFO',
                'TEXTURE_ALPHA_MODE_ADJUSTED',
                f"画像 {texture['name']!r} は float ピクセルを保存後も保つため、アルファモードを CHANNEL_PACKED にしました。",
                texture_id=texture['texture_id'],
            )
        image.pixels.foreach_set(values)
        image.update()
        # パック後に filepath を書き換えると float 画像の値が変わるため、先に設定する。
        image.filepath_raw = '//' + (texture.get('relative_path') or texture['name'])
        image.pack()
        if image.packed_file is None:
            _diagnose(diagnostics, 'WARNING', 'TEXTURE_RESTORE_FAILED', f"画像 {texture['name']!r} をパックできません。", texture_id=texture['texture_id'])
        return image
    except Exception as exc:
        _diagnose(diagnostics, 'WARNING', 'TEXTURE_RESTORE_FAILED', f"画像 {texture['name']!r} のピクセルを復元できません: {exc}", texture_id=texture['texture_id'])
        return None


def _available_colorspaces(settings):
    try:
        return [item.identifier for item in settings.bl_rna.properties['name'].enum_items]
    except Exception:
        return []


def _restore_colorspace(image, texture, diagnostics):
    requested = texture.get('color_space')
    if not requested:
        return
    settings = image.colorspace_settings
    if settings.name == requested:
        return
    try:
        settings.name = requested
        return
    except Exception:
        pass
    original = settings.name
    available = _available_colorspaces(settings)
    interop = texture.get('color_space_interop')
    if interop:
        for candidate in available:
            try:
                settings.name = candidate
            except Exception:
                continue
            if getattr(settings, 'interop_id', None) == interop:
                _diagnose(
                    diagnostics,
                    'INFO',
                    'COLORSPACE_MAPPED',
                    f"画像 {texture['name']!r} の色空間 {requested!r} はこの環境にないため、同じ interop_id の {candidate!r} を使います。",
                    texture_id=texture['texture_id'],
                )
                return
        settings.name = original
    _diagnose(
        diagnostics,
        'WARNING',
        'COLORSPACE_UNSUPPORTED',
        f"画像 {texture['name']!r} の色空間 {requested!r} はこの Blender 環境で利用できません。",
        texture_id=texture['texture_id'],
        color_space=requested,
    )


def _restore_alpha_mode(image, texture, diagnostics):
    mode = texture.get('alpha_mode')
    if texture.get('_alpha_adjusted'):
        return
    if not mode or image.alpha_mode == mode:
        return
    try:
        image.alpha_mode = mode
    except Exception:
        _diagnose(
            diagnostics,
            'WARNING',
            'TEXTURE_RESTORE_FAILED',
            f"画像 {texture['name']!r} のアルファモード {mode!r} を設定できません。",
            texture_id=texture['texture_id'],
        )


def _placeholder_image(texture):
    image = bpy.data.images.new(texture['name'], 1, 1, alpha=True)
    image.source = 'FILE'
    image.filepath = '//' + (texture.get('relative_path') or texture['name'])
    return image


def create_images(diagnostics):
    """埋め込み画像から画像データブロックを作る。元の画像ファイルは使わない。"""
    images = {}
    decoded = {}
    for texture in TEXTURES:
        texture_id = texture['texture_id']
        payload_id = texture.get('payload_id')
        image = None
        if payload_id is not None:
            if payload_id not in decoded:
                decoded[payload_id] = _decode_image_payload(payload_id, diagnostics)
            raw = decoded[payload_id]
            if raw is not None:
                encoding = IMAGE_PAYLOADS[payload_id]['encoding']
                if encoding == 'PIXEL_F32LE':
                    image = _load_image_pixels(texture, raw, diagnostics)
                else:
                    image = _load_image_bytes(texture, raw, diagnostics)
        if image is None:
            if payload_id is None:
                code = {
                    'MISSING': 'TEXTURE_FILE_NOT_FOUND',
                    'UNSUPPORTED': 'TEXTURE_SOURCE_UNSUPPORTED',
                }.get(texture.get('status'), 'TEXTURE_RESTORE_FAILED')
                _diagnose(
                    diagnostics,
                    'WARNING',
                    code,
                    f"画像 {texture['name']!r} は画像データがないため、欠損画像として復元します。",
                    texture_id=texture_id,
                )
            image = _placeholder_image(texture)
        else:
            image.name = texture['name']
            relative = '//' + (texture.get('relative_path') or texture['name'])
            if image.filepath != relative:
                image.filepath_raw = relative
            if list(image.size) != [texture.get('width'), texture.get('height')] and texture.get('width'):
                _diagnose(
                    diagnostics,
                    'WARNING',
                    'TEXTURE_RESTORE_FAILED',
                    f"画像 {texture['name']!r} のサイズが一致しません: expected={texture.get('width')}x{texture.get('height')} actual={image.size[0]}x{image.size[1]}",
                    texture_id=texture_id,
                )
        _restore_colorspace(image, texture, diagnostics)
        _restore_alpha_mode(image, texture, diagnostics)
        if texture.get('use_fake_user'):
            image.use_fake_user = True
        if image.name != texture['name']:
            _diagnose(
                diagnostics,
                'INFO',
                'TEXTURE_RENAMED',
                f"同名画像が既に存在するため、{texture['name']!r} は {image.name!r} として生成しました。",
                texture_id=texture_id,
            )
        image['fbx_to_blender_texture_id'] = texture_id
        images[texture_id] = image
    return images
'''
