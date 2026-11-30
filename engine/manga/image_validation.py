"""Inspect decoded page pixels with the same size limits for imports and diagnostics."""
from io import BytesIO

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


def page_info(data, label, formats):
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
                    return result
        raise ValueError(f'无法读取漫画页：{label}') from exc
    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError(f'无法读取漫画页：{label}') from exc
    return info
