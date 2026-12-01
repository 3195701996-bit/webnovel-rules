"""Fit a comic page to the reader's pixel grid and dither at the final resolution."""
from io import BytesIO

from PIL import Image, ImageChops

from .image_validation import MAX_PAGE
from .page_decode import ORIENTATIONS, open_page

PALETTES = ("gray4", "gray16", "color")
# Bayer thresholds distribute the quantization error while preserving solid ink and paper.
_BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))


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
        image, orientation = open_page(data, target=(width, height))
        with image:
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
            if orientation in ORIENTATIONS:
                scaled = scaled.transpose(ORIENTATIONS[orientation])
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
