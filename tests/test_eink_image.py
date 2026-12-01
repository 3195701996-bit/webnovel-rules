"""Pixel and format checks on synthetic surveying graphics, independent of reader layout."""
from io import BytesIO

import pytest
from PIL import Image, ImageChops, ImageStat

from engine.manga.eink_image import render_eink_page
from engine.manga.page_decode import _webp_orientation


def encoded(image, fmt="PNG", **options):
    stream = BytesIO()
    image.save(stream, fmt, **options)
    return stream.getvalue()


@pytest.mark.parametrize("palette,step,mode", [("gray4", 85, "L"), ("gray16", 17, "L"), ("color", 17, "RGB")])
def test_gradient_has_requested_ink_levels_and_retains_midtones(palette, step, mode):
    src = Image.new("RGB", (320, 320), (82, 143, 214))
    src.paste("white", (0, 0, 64, 320))
    src.paste("black", (256, 0, 320, 320))
    with Image.open(BytesIO(render_eink_page(encoded(src), 320, 320, palette))) as result:
        assert result.format == "PNG" and result.mode == mode and result.size == (320, 320)
        for band in result.split():
            assert set(band.getdata()) <= set(range(0, 256, step))
            assert band.crop((0, 0, 64, 320)).getextrema() == (255, 255)
            assert band.crop((256, 0, 320, 320)).getextrema() == (0, 0)
        target = src.convert(mode).getpixel((100, 100))
        mean = ImageStat.Stat(result.crop((64, 0, 256, 320))).mean
        assert mean == pytest.approx(target if isinstance(target, tuple) else [target], abs=3)


def test_transparency_as_paper_proportions_and_extreme_aspect():
    src = Image.new("RGBA", (120, 60), (0, 255, 0, 0))
    src.paste((255, 0, 0, 255), (30, 0, 90, 60))
    page = Image.open(BytesIO(render_eink_page(encoded(src), 480, 320, "color")))
    assert ImageChops.difference(page, Image.new("RGB", page.size, "white")).getbbox()[1::2] == (40, 280)
    assert page.getpixel((1, 100)) == (255, 255, 255)
    assert page.getpixel((240, 160)) == (255, 0, 0)
    tall = Image.new("L", (1, 6000), 0)
    page = Image.open(BytesIO(render_eink_page(encoded(tall), 320, 320, "gray4")))
    assert page.getpixel((159, 200)) == 0 and page.getpixel((160, 200)) == 255


@pytest.mark.parametrize("fmt", ["JPEG", "WEBP"])
def test_native_and_embedded_orientation_against_asymmetric_fiducial(fmt):
    src = Image.new("RGB", (128, 64), "white")
    src.paste("black", (0, 0, 64, 64))
    exif = Image.Exif()
    exif[274] = 6
    raw = encoded(src, fmt, exif=exif)
    if fmt == "WEBP":
        assert _webp_orientation(raw) == 6
    result = Image.open(BytesIO(render_eink_page(raw, 320, 320, "gray16")))
    assert result.getpixel((128, 35)) == 0 and result.getpixel((128, 290)) == 255
    assert result.getpixel((40, 40)) == 255 and result.getpixel((280, 40)) == 255


def test_reduce_fine_screen_before_dither_does_not_generate_large_moire_bands():
    side = 1024
    a = bytes([0, 255]) * (side // 2)
    b = bytes([255, 0]) * (side // 2)
    halftone = Image.frombytes("L", (side, side), (a + b) * (side // 2))
    result = Image.open(BytesIO(render_eink_page(encoded(halftone), 353, 353, "gray4")))
    for x in range(16, 320, 32):
        for y in range(16, 320, 32):
            assert ImageStat.Stat(result.crop((x, y, x + 16, y + 16))).mean[0] == pytest.approx(127.5, abs=3)


@pytest.mark.parametrize("params", [(319, 320, "color"), (320, 4200, "color"), (320, 320, "RGB")])
def test_invalid_settings_and_unreadable_source(params):
    with pytest.raises(ValueError):
        render_eink_page(b"bad", *params)
    with pytest.raises(ValueError, match="解码"):
        render_eink_page(b"bad", 320, 320, "gray16")
