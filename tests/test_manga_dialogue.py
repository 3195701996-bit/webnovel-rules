"""Dialogue boxes from real pixels, edition-local coordinates and optional host OCR."""

import io
import shutil

import pytest
from PIL import Image, ImageDraw, ImageFont

from engine.manga import dialogue


def balloon_page():
    page = Image.new("RGB", (960, 720), "#334556")
    draw = ImageDraw.Draw(page)
    font = ImageFont.load_default(size=32)
    for x, y, text in [
        (28, 70, "Harbor lights"),
        (530, 70, "Silver moon"),
        (160, 380, "Time to sail"),
    ]:
        draw.ellipse((x, y, x + 390, y + 140), fill="white")
        draw.text((x + 70, y + 48), text, font=font, fill="black")
    result = io.BytesIO()
    page.save(result, "PNG")
    return result.getvalue()


def test_original_boxes_in_reading_order_and_empty_page():
    if not shutil.which("tesseract"):
        pytest.skip("requires host Tesseract with English data")
    raw = balloon_page()
    boxes = dialogue.recognize(raw, "en", "ltr")
    assert [r["text"] for r in boxes] == [
        "Harbor lights",
        "Silver moon",
        "Time to sail",
    ]
    rtl = dialogue.recognize(raw, "en", "rtl")
    assert rtl == [boxes[1], boxes[0], boxes[2]]
    assert all(
        0 <= r["x"] < r["x"] + r["w"] <= 1 and 0 <= r["y"] < r["y"] + r["h"] <= 1
        for r in boxes
    )
    buf = io.BytesIO()
    Image.new("L", (300, 300), 255).save(buf, "PNG")
    assert not dialogue.recognize(buf.getvalue(), "en", "ltr")


def test_source_unavailable_bounds_and_invalid_language(monkeypatch):
    import app

    client = app.app.test_client()
    path = "/api/manga/dialogue"
    img = balloon_page()

    def post(raw, query="", mime="image/png"):
        return client.post(path + query, data=raw, content_type=mime)

    assert post(b"{}", "", "application/json").status_code == 415
    assert post(b"x" * (dialogue.MAX_BYTES + 1)).status_code == 413
    assert post(b"not an image").status_code == 400
    assert post(img, "?lang=missing").status_code == 400
    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert "未安装" in post(img).json["error"]
