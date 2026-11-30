"""Fit a comic page to the reader's pixel grid and dither at the final resolution."""
from io import BytesIO

from PIL import Image, ImageChops, UnidentifiedImageError

from .image_validation import MAX_PAGE

PALETTES = ("gray4", "gray16", "color")
MAX_INPUT_PIXELS = 32_000_000
# Bayer thresholds distribute the quantization error while preserving solid ink and paper.
_BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
_ORIENTATIONS = {
    2: Image.Transpose.FLIP_LEFT_RIGHT, 3: Image.Transpose.ROTATE_180,
    4: Image.Transpose.FLIP_TOP_BOTTOM, 5: Image.Transpose.TRANSPOSE,
    6: Image.Transpose.ROTATE_270, 7: Image.Transpose.TRANSVERSE, 8: Image.Transpose.ROTATE_90,
}


def _webp_orientation(data):
    # BitmapFactory decodes stored pixels and drops the container EXIF metadata.
    offset = 12
    while offset + 8 <= len(data):
        kind = data[offset:offset + 4]
        size = int.from_bytes(data[offset + 4:offset + 8], "little")
        start = offset + 8
        if start + size > len(data):
            break
        if kind == b"EXIF" and size <= 1 << 20:
            meta = Image.Exif()
            try:
                meta.load(data[start:start + size])
                return meta.get(274, 1)
            except (ValueError, TypeError, IndexError, OSError, SyntaxError):
                break
        offset = start + size + (size & 1)
    return 1


def _native_webp(data, width, height):
    from java import jclass

    decoder = jclass("android.graphics.BitmapFactory")
    options = jclass("android.graphics.BitmapFactory$Options")()
    options.inJustDecodeBounds = True
    decoder.decodeByteArray(data, 0, len(data), options)
    w, h = options.outWidth, options.outHeight
    if min(w, h) <= 0 or w * h > MAX_INPUT_PIXELS:
        raise ValueError("WebP 图片尺寸无效或过大")
    options.inJustDecodeBounds = False
    # Retain at least two source pixels per rendered pixel for antialiasing.
    sample = 1
    while max(w, h) >= 4 * sample * max(width, height):
        sample *= 2
    options.inSampleSize = sample
    bitmap = decoder.decodeByteArray(data, 0, len(data), options)
    if bitmap is None:
        raise ValueError("系统解码器无法读取 WebP 漫画页")
    try:
        output = jclass("java.io.ByteArrayOutputStream")()
        if not bitmap.compress(jclass("android.graphics.Bitmap$CompressFormat").PNG, 100, output):
            raise ValueError("无法转换 WebP 漫画页")
        stream = BytesIO(bytes(output.toByteArray()))
    finally:
        bitmap.recycle()
    return Image.open(stream), _webp_orientation(data)


def _open_page(data, width, height):
    try:
        image = Image.open(BytesIO(data), formats=("JPEG", "PNG", "WEBP", "GIF"))
    except UnidentifiedImageError:
        from engine.config import IS_MOBILE
        if IS_MOBILE and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return _native_webp(data, width, height)
        raise
    try:
        orientation = image.getexif().get(274, 1)
    except (ValueError, TypeError, IndexError, OSError, SyntaxError):
        orientation = 1
    return image, orientation


def _quantized(image, levels):
    step = 255 // (levels - 1)
    w, h = image.size
    rows = [(bytes((2 * n + 1) * step // 32 for n in row) * ((w + 3) // 4))[:w] for row in _BAYER]
    threshold = Image.frombytes("L", (w, h), b"".join(rows) * (h // 4) + b"".join(rows[:h % 4]))
    lut = [value // step * step for value in range(256)]

    def band(channel):
        return ImageChops.add(channel, threshold).point(lut)

    if image.mode == "L":
        return band(image)
    return Image.merge("RGB", tuple(band(image.getchannel(c)) for c in "RGB"))


def render_eink_page(data, width, height, palette):
    if not (320 <= width <= 4096 and 320 <= height <= 4096 and palette in PALETTES):
        raise ValueError("墨水屏尺寸或色阶无效")
    if not data or len(data) > MAX_PAGE:
        raise ValueError("漫画页为空或超过大小限制")
    try:
        image, orientation = _open_page(data, width, height)
        with image:
            if image.width * image.height > MAX_INPUT_PIXELS:
                raise ValueError("漫画页分辨率过大")
            # Size in stored axes first, then rotate the small image. Fits every edge of a spread.
            box = (height, width) if orientation in (5, 6, 7, 8) else (width, height)
            scale = min(box[0] / image.width, box[1] / image.height)
            size = tuple(max(1, round(length * scale)) for length in image.size)
            if image.format == "JPEG":
                image.draft("RGB", box)
            alpha = image.has_transparency_data if hasattr(image, "has_transparency_data") else (
                "A" in image.getbands() or "transparency" in image.info)
            mode = "RGB" if palette == "color" else "L"
            # Pillow's P and 1 modes otherwise force nearest-neighbour resampling.
            working_mode = "RGBA" if alpha else mode
            source = image if image.mode == working_mode else image.convert(working_mode)
            scaled = source.resize(size, Image.Resampling.LANCZOS, reducing_gap=3)
            if source is not image:
                source.close()
            if orientation in _ORIENTATIONS:
                scaled = scaled.transpose(_ORIENTATIONS[orientation])
            if alpha:
                flattened = Image.new(mode, scaled.size, "white")
                flattened.paste(scaled.convert(mode), mask=scaled.getchannel("A"))
                scaled = flattened
    except (OSError, Image.DecompressionBombError, SyntaxError) as exc:
        raise ValueError("墨水屏副本无法解码漫画页") from exc
    ink = _quantized(scaled, 4 if palette == "gray4" else 16)
    scaled.close()
    canvas = Image.new(mode, (width, height), "white")
    canvas.paste(ink, ((width - ink.width) // 2, (height - ink.height) // 2))
    result = BytesIO()
    canvas.save(result, "PNG", compress_level=4)
    return result.getvalue()
