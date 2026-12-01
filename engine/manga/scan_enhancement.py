"""Descreen one low-resolution page without resizing it or modifying the book."""
from io import BytesIO

from PIL import Image, ImageChops, ImageFilter

from .image_validation import MAX_PAGE
from .page_decode import ORIENTATIONS, open_page

MAX_SCAN_PIXELS = 8_000_000
SCAN_TYPES = ("image/png", "image/jpeg", "image/webp")


def _descreen(art, alpha):
    # Screen dots oscillate around the local paper tone. Edges that survive
    # smoothing carry lettering and contours, so retain the original ink there.
    smooth = art.filter(ImageFilter.GaussianBlur(1))
    # A colour boundary can have constant luminance. Protect it if any
    # channel has a sustained edge, including blue/red lettering.
    edge = Image.new("L", art.size)
    for band in smooth.getbands():
        channel = smooth.getchannel(band)
        light = channel.filter(ImageFilter.MaxFilter(3))
        dark = channel.filter(ImageFilter.MinFilter(3))
        edge = ImageChops.lighter(edge, ImageChops.subtract(light, dark))
    edge = edge.point([min(255, max(0, (contrast - 6) * 12)) for contrast in range(256)])
    if alpha is not None:
        # Keep translucent ink and its neighbours intact, including hidden RGB.
        opaque = alpha.point([0] * 255 + [255]).filter(ImageFilter.MinFilter(5))
        edge = ImageChops.lighter(edge, ImageChops.invert(opaque))
    return Image.composite(art, smooth, edge)


def enhance_scan_page(data):
    if not data or len(data) > MAX_PAGE:
        raise ValueError("漫画页为空或超过大小限制")
    # The Android BitmapFactory fallback decodes only frame one.
    if data[:4] == b"RIFF" and data[8:16] == b"WEBPVP8X" and len(data) > 20 and data[20] & 2:
        raise ValueError("动态页无法增强，可继续查看原图")
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[24:25] == b"\x10":
        raise ValueError("高位深扫描页暂不支持增强")
    try:
        image, orientation = open_page(data, max_pixels=MAX_SCAN_PIXELS, formats=("JPEG", "PNG", "WEBP"))
        with image:
            if getattr(image, "is_animated", False):
                raise ValueError("动态页无法增强，可继续查看原图")
            if image.mode == "CMYK" and image.info.get("icc_profile"):
                raise ValueError("带 CMYK 配置文件的扫描页请查看原图")
            image.load()
            alpha = None
            if "A" in image.getbands() or "transparency" in image.info:
                alpha = image.convert("RGBA").getchannel("A")
            mono = image.mode in ("1", "L", "LA")
            mode = "L" if mono else "RGB"
            art = image if image.mode == mode else image.convert(mode)
            result = _descreen(art, alpha)
            if alpha is not None:
                result.putalpha(alpha)
            if orientation in ORIENTATIONS:
                result = result.transpose(ORIENTATIONS[orientation])
            result.info.clear()  # pixels already follow the display orientation
            profile = image.info.get("icc_profile")
            if profile:
                result.info["icc_profile"] = profile
            output = BytesIO()
            result.save(output, "PNG", compress_level=3)
            return output.getvalue()
    except (OSError, SyntaxError, Image.DecompressionBombError, KeyError) as exc:
        raise ValueError("无法解码此扫描页，请查看原图") from exc
