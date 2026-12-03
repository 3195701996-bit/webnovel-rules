"""Inspect decoded page pixels with the same size limits for imports and diagnostics."""
from functools import lru_cache
from io import BytesIO
from pathlib import Path

MAX_PAGE = 48 << 20


def _native_page_info(data, allowed_formats, label):
    from java import jclass
    factory = jclass("android.graphics.BitmapFactory")
    bounds = jclass("android.graphics.BitmapFactory$Options")()
    bounds.inJustDecodeBounds = True
    factory.decodeByteArray(data, 0, len(data), bounds)
    fmt = str(bounds.outMimeType or "").removeprefix("image/").upper()
    width, height = bounds.outWidth, bounds.outHeight
    if fmt not in allowed_formats or min(width, height) <= 0:
        return None
    if width * height > 32_000_000:
        raise ValueError(f'单页分辨率过大：{label}')
    image = factory.decodeByteArray(data, 0, len(data))
    if image is None:
        return None
    image.recycle()
    return fmt, width, height


def oriented_size(image):
    if image.info.get('exif'):
        try:
            if image.getexif().get(274) in (5, 6, 7, 8):
                return image.size[::-1]
        except (ValueError, TypeError, IndexError, OSError, SyntaxError):
            # A valid page with unreadable camera metadata is still readable.
            return 0, 0
    return image.size


def page_info(data, label, formats, *, oriented=False):
    from PIL import Image, UnidentifiedImageError

    if len(data) > MAX_PAGE:
        raise ValueError(f'单页文件过大：{label}')
    try:
        with Image.open(BytesIO(data), formats=tuple(formats)) as image:
            if image.width * image.height > 32_000_000:
                raise ValueError(f'单页分辨率过大：{label}')
            info = image.format, image.width, image.height
            image.verify()
        with Image.open(BytesIO(data), formats=tuple(formats)) as image:
            image.load()
            if oriented:
                info = image.format, *oriented_size(image)
    except (UnidentifiedImageError, KeyError) as exc:
        # Chaquopy's Pillow may omit WebP or AVIF, both supported by recent Android readers.
        from engine.config import IS_MOBILE
        if IS_MOBILE:
            from PIL import features
            missing = set(formats).difference(Image.OPEN)
            if "WEBP" in formats and not features.check("webp"):
                missing.add("WEBP")
            if missing:
                result = _native_page_info(data, missing, label)
                if result:
                    # BitmapFactory reports stored dimensions. An EXIF-bearing
                    # WebP without a Pillow decoder is ambiguous for spread inference.
                    if oriented and result[0] == 'WEBP' and data[12:16] == b'VP8X' and data[20] & 8:
                        return result[0], 0, 0
                    return result
        raise ValueError(f'无法读取漫画页：{label}') from exc
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(f'无法读取漫画页：{label}') from exc
    return info


PAGE_FORMATS = ("JPEG", "PNG", "WEBP", "GIF", "AVIF")


@lru_cache(maxsize=4096)
def _readable(path, size, mtime_ns, ctime_ns):
    if not 0 < size <= MAX_PAGE:
        return False
    try:
        page_info(path.read_bytes(), path.name, PAGE_FORMATS)
        return True
    except (ValueError, OSError):
        return False


def cached_page_readable(path):
    path = Path(path)
    try:
        info = path.stat()
    except OSError:
        return False
    return _readable(path, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
