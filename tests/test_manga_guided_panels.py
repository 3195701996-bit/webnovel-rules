from io import BytesIO

import pytest
from PIL import Image, ImageDraw, ImageOps

from engine.manga import guided_panels


def encoded(im, fmt="PNG", **kw):
    f = BytesIO()
    im.save(f, fmt, **kw)
    return f.getvalue()


def atlas(dark=False):
    image = Image.new("RGB", (400, 360), "#fff")
    pen = ImageDraw.Draw(image)
    for x, y, r, b in [(4, 4, 395, 165), (4, 186, 115, 352), (136, 186, 255, 352), (276, 186, 395, 352)]:
        pen.rectangle((x, y, r, b), outline="#111", width=3)
        pen.ellipse((x + 8, y + 8, x + 32, y + 32), outline="#334", width=3)
        pen.line((x + 20, b - 8, r - 12, b - 24), fill="#111", width=3)
    return ImageOps.invert(image) if dark else image


def covers(box, point):
    x, y = point
    return box["x"] < x < box["x"] + box["w"] and box["y"] < y < box["y"] + box["h"]


@pytest.mark.parametrize("fmt,dark", [("PNG", False), ("JPEG", False), ("PNG", True)])
def test_page_in_reading_order_with_full_width_top_and_shared_gutter(fmt, dark):
    from app import app

    c = app.test_client()
    raw = encoded(atlas(dark), fmt)
    for direction in ["ltr", "rtl"]:
        response = c.post(
            "/api/manga/panels?direction=" + direction, data=raw, content_type="image/" + fmt.lower()
        )
        assert response.status_code == 200 and response.cache_control.no_store
        boxes = response.json["panels"]
        centers = [(0.15, 0.75), (0.5, 0.75), (0.85, 0.75)]
        if direction == "rtl":
            centers.reverse()
        assert len(boxes) == 4 and all(covers(b, pt) for b, pt in zip(boxes, [(0.5, 0.25)] + centers))
        assert sum(b["w"] * b["h"] for b in boxes) == pytest.approx(1)


def test_borderless_panel_with_several_speech_lines_is_not_split_by_baselines():
    image = Image.new("L", (550, 170), 255)
    pen = ImageDraw.Draw(image)
    for rect in [(0, 0, 140, 169), (300, 0, 424, 169), (440, 0, 549, 169)]:
        pen.rectangle(rect, outline=0, width=2)
    for y in (18, 32, 46, 60):
        pen.text((158, y), "Who is the captain?", fill=12)
    pen.ellipse((195, 95, 218, 118), outline=0, width=2)
    pen.line((207, 118, 203, 155), fill=0, width=2)
    boxes = guided_panels.detect(encoded(image), "ltr")
    assert len(boxes) == 4 and covers(boxes[1], (0.4, 0.2)) and covers(boxes[1], (0.4, 0.85))


def test_tall_scroll_with_black_gutters_and_colored_borderless_art():
    image = Image.new("RGB", (180, 700), "#111")
    pen = ImageDraw.Draw(image)
    for y in (5, 255, 505):
        pen.rectangle((2, y, 177, y + 185), fill="#9ba", outline="#ddd", width=2)
        pen.polygon([(5, y + 133), (87, y + 56), (167, y + 162)], fill="#453")
    boxes = guided_panels.detect(encoded(image), "rtl")
    assert len(boxes) == 3 and all(covers(b, (0.5, y)) for b, y in zip(boxes, (0.12, 0.47, 0.85)))


def test_single_panel_transparency_bad_inputs_and_original_orientation():
    from app import app

    c = app.test_client()
    url = "/api/manga/panels"
    im = Image.new("RGBA", (250, 200), (0, 0, 0, 0))
    pen = ImageDraw.Draw(im)
    pen.rectangle((8, 8, 242, 192), outline="black", width=2)
    pen.ellipse((50, 40, 175, 175), fill="#707070")
    assert guided_panels.detect(encoded(im), "ltr") == []
    assert guided_panels.detect(encoded(Image.new("L", (100, 100), 255)), "ltr") == []
    for data, mime, status in [
        (b"not a picture", "image/png", 400),
        (b"{}", "application/json", 415),
        (b"x" * (guided_panels.MAX_BYTES + 1), "image/jpeg", 413),
        (encoded(Image.new("L", (960, 961))), "image/png", 400),
    ]:
        assert c.post(url, data=data, content_type=mime).status_code == status
    assert c.post(url + "?direction=wrong", data=encoded(im), content_type="image/png").status_code == 400
    image = atlas()
    rotated = image.transpose(Image.Transpose.ROTATE_90)
    exif = Image.Exif()
    exif[274] = 6
    boxes = guided_panels.detect(encoded(rotated, "JPEG", exif=exif), "ltr")
    assert len(boxes) == 4 and covers(boxes[0], (0.8, 0.25))


def test_slanted_split_uses_overlapping_bounds_to_preserve_the_whole_trapezoid():
    im = Image.new("L", (400, 320), 255)
    pen = ImageDraw.Draw(im)
    pen.polygon([(1, 1), (163, 1), (222, 318), (1, 318)], fill=200, outline=0, width=3)
    pen.polygon([(192, 1), (398, 1), (398, 318), (251, 318)], fill=175, outline=0, width=3)
    for y in range(20, 300, 24):
        pen.ellipse((10, y, 54, y + 9), fill=10)
        pen.rectangle((320, y, 375, y + 12), fill=30)
    panels = guided_panels.detect(encoded(im), "rtl")
    assert len(panels) == 2
    right, left = panels
    assert covers(right, (0.49, 0.02)) and covers(left, (0.55, 0.985))
    assert right["x"] > 0.3 and left["w"] < 0.7 and right["x"] < left["w"]


def test_note_printed_inside_gutter_keeps_rows_separate_and_tall_panel_intact():
    im = Image.new("L", (420, 440), 255)
    draw = ImageDraw.Draw(im)
    for box in [(5, 5, 414, 126), (5, 148, 283, 280), (5, 302, 283, 431), (304, 148, 414, 431)]:
        draw.rectangle(box, fill=200, outline=8, width=4)
    # Short printer's note occupies every scanline between the first two frames.
    for x in range(118, 185, 6):
        draw.line((x, 127, x + 2, 147), fill=68, width=2)
    # Ink from borders/art in the right-hand column continues past the lower gutter.
    draw.line((350, 210, 380, 400), fill=0, width=12)
    boxes = guided_panels.detect(encoded(im), "rtl")
    assert len(boxes) == 4
    assert covers(boxes[0], (0.45, 0.17))
    assert covers(boxes[1], (0.84, 0.4)) and covers(boxes[1], (0.84, 0.85))
    assert covers(boxes[2], (0.32, 0.49)) and covers(boxes[3], (0.32, 0.84))
