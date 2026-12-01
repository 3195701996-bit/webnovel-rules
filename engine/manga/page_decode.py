"""Shared raster decoder, including the embedded Android WebP fallback."""
from io import BytesIO
import sys

from PIL import Image, UnidentifiedImageError

MAX_INPUT_PIXELS = 32_000_000
ORIENTATIONS = {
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


def _native_webp(data, target, max_pixels):
    from java import jclass

    decoder = jclass("android.graphics.BitmapFactory")
    options = jclass("android.graphics.BitmapFactory$Options")()
    options.inJustDecodeBounds = True
    decoder.decodeByteArray(data, 0, len(data), options)
    w, h = options.outWidth, options.outHeight
    if min(w, h) <= 0 or w * h > max_pixels:
        raise ValueError("WebP 图片尺寸无效或过大")
    options.inJustDecodeBounds = False
    # Retain at least two source pixels per rendered pixel for antialiasing.
    sample = 1
    while target and max(w, h) >= 4 * sample * max(target):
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


def open_page(data, *, target=None, max_pixels=MAX_INPUT_PIXELS, formats=("JPEG", "PNG", "WEBP", "GIF")):
    try:
        image = Image.open(BytesIO(data), formats=formats)
    except (UnidentifiedImageError, KeyError):
        # The offline Android reader can decode before the HTTP service configures its data root.
        if ((sys.platform == "android" or hasattr(sys, "getandroidapilevel"))
                and "WEBP" in formats and data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
            return _native_webp(data, target, max_pixels)
        raise
    if image.width * image.height > max_pixels:
        image.close()
        raise ValueError("漫画页分辨率过大")
    try:
        orientation = image.getexif().get(274, 1)
    except (ValueError, TypeError, IndexError, OSError, SyntaxError):
        orientation = 1
    return image, orientation if isinstance(orientation, int) else 1
