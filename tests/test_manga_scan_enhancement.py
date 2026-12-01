from io import BytesIO

import pytest
from PIL import Image, ImageChops, ImageDraw, ImageStat

from engine.manga.scan_enhancement import enhance_scan_page

ENDPOINT = "/api/manga/scan-enhancement"


def encoded(image, fmt="PNG", **options):
    output = BytesIO()
    image.save(output, fmt, **options)
    return output.getvalue()


def scan_sheet(number=1):
    """A test chart with 1 px printing dots, hairlines, dark type, and solid colour."""
    sheet = Image.new("RGB", (256, 320), "#fcf7ec")
    field = Image.frombytes("L", (224, 180), bytes([48, 208] * 112 + [208, 48] * 112) * 90)
    sheet.paste(field, (16, 60))
    pen = ImageDraw.Draw(sheet)
    pen.text((16, 18), f"PRINT STUDY    /    SHEET {number:02}", fill="#1c2735", stroke_width=0)
    pen.rectangle((44, 86, 53, 205), fill="#121212")
    pen.line((70, 86, 70, 205), fill="#121212")
    for i, rgb in enumerate(("#a04138", "#408578", "#436ba1")):
        pen.rectangle((16 + i*76, 252, 82 + i*76, 278), fill=rgb)
    pen.text((16, 292), "Line, tone and registration", fill="#1c2735")
    return sheet


def test_descreen_reduces_tone_error_and_preserves_ink_and_colour():
    original = scan_sheet()
    area = (80, 80, 216, 210)
    with Image.open(BytesIO(enhance_scan_page(encoded(original)))) as result:
        assert result.format == "PNG" and result.size == original.size
        for image, low, high in ((original, 79, 81), (result, 0, 4)):
            tone = image.crop(area).convert("L")
            rms = ImageStat.Stat(ImageChops.difference(tone, Image.new("L", tone.size, 128))).rms[0]
            assert low <= rms <= high
        assert result.getpixel((44, 110)) == original.getpixel((44, 110))
        assert result.getpixel((70, 110))[0] < 55
        for x in (40, 118, 192):
            assert result.getpixel((x, 260)) == original.getpixel((x, 260))


@pytest.mark.parametrize("fmt", ["JPEG", "WEBP", "PNG"])
def test_display_orientation_exact_and_no_rotation_tag(fmt):
    art = Image.new("RGB", (96, 48), "white")
    art.paste("red", (0, 0, 48, 48))
    exif = Image.Exif()
    exif[274] = 6
    with Image.open(BytesIO(enhance_scan_page(encoded(art, fmt, exif=exif)))) as image:
        assert image.size == (48, 96) and image.getexif().get(274, 1) == 1
        assert image.getpixel((24, 24))[1] <= 2 and image.getpixel((24, 72))[1] >= 250


def test_keeps_translucent_ink_and_palette_alpha():
    page = scan_sheet().convert("P", palette=Image.Palette.ADAPTIVE)
    page.info["transparency"] = page.getpixel((40, 260))
    with Image.open(BytesIO(enhance_scan_page(encoded(page)))) as image:
        assert image.mode == "RGBA"
        assert image.getchannel("A").tobytes() == page.convert("RGBA").getchannel("A").tobytes()
        assert image.getpixel((40, 260)) == page.convert("RGBA").getpixel((40, 260))


def test_request_limits_errors_and_recovery(isolated_comic_library, monkeypatch):
    from engine.manga import image_validation, scan_enhancement
    from server.manga_api import _scan_preview_slot

    client, _ = isolated_comic_library
    raw = encoded(scan_sheet())

    def post(data, mime="image/png"):
        return client.post(ENDPOINT, data=data, content_type=mime)

    for data, mime, status in [(b"xx", "application/json", 415), (b"", "image/png", 422),
                               (b"bad", "image/jpeg", 422), (raw[:100], "image/png", 422)]:
        response = post(data, mime)
        assert response.status_code == status and response.json["error"]
    animated = encoded(scan_sheet(), save_all=True, append_images=[scan_sheet(2)], duration=80)
    assert "动态" in post(animated).json["error"]
    with monkeypatch.context() as patch:
        patch.setattr(image_validation, "MAX_PAGE", len(raw)-1)
        assert post(raw).status_code == 413
    with monkeypatch.context() as patch:
        patch.setattr(scan_enhancement, "MAX_SCAN_PIXELS", 32)
        assert post(raw).status_code == 422
    with _scan_preview_slot:
        assert post(raw).status_code == 429
    response = post(raw)
    assert response.status_code == 200 and response.mimetype == "image/png"
    assert response.cache_control.no_store and response.data == enhance_scan_page(raw)


def test_equal_luminance_colour_edges_remain_sharp():
    src = Image.new("RGB", (80, 32), (255, 0, 0))
    src.paste((0, 130, 0), (40, 0, 80, 32))
    with Image.open(BytesIO(enhance_scan_page(encoded(src)))) as image:
        for x in (39, 40):
            assert image.getpixel((x, 16)) == src.getpixel((x, 16))


def test_grayscale_stays_gray_and_high_bit_depth_fails_explicitly():
    gray = scan_sheet().convert("L")
    with Image.open(BytesIO(enhance_scan_page(encoded(gray)))) as image:
        assert image.mode == "L" and image.size == gray.size
    with pytest.raises(ValueError, match="高位深"):
        enhance_scan_page(encoded(Image.new("I;16", (8, 8), 16384)))
