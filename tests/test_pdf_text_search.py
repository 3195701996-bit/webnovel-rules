import hashlib
import io
import os
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect
from test_pdf_columns import show_tools

from engine import pdf_search

ASSETS = (
    Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets/pdf154"
)
# Visible-page coordinates from the authored positions and the physical 90-degree rotation.
BOXES = [
    (0.177, 0.150, 0.395, 0.180),
    (0.630, 0.572, 0.848, 0.602),
    (0.820, 0.177, 0.850, 0.395),
    (0.398, 0.630, 0.428, 0.848),
]


def test_batches_keep_origin_and_do_not_join_columns(monkeypatch):
    monkeypatch.setattr(pdf_search, "HIT_BATCH", 1)
    file = ASSETS / "survey.pdf"
    cursor, hits, missing = [1, 0], [], []
    while cursor:
        result = pdf_search.search(file, "SURVEY MARK", *cursor, 3)
        hits.extend(result["hits"])
        missing.extend(result["unavailable"])
        cursor = result["next"]
    assert [hit["page"] for hit in hits] == [1, 1, 2, 2] and missing == [3]
    for hit, box in zip(hits, BOXES):
        assert hit["text"] == "Survey mark"
        assert hit["rects"][0] == pytest.approx(box, abs=0.002)
    assert not pdf_search.search(file, "mark A East:", 1, 0, 3)["hits"]
    wrapped = pdf_search.search(file, "航道净空复核", 1, 0, 3)["hits"][0]
    assert wrapped["text"] == "航道净\n空复核" and len(wrapped["rects"]) == 2
    assert wrapped["rects"][0][3] < wrapped["rects"][1][1]
    assert pdf_search.search(ASSETS / "scan.pdf", "Survey mark", 1, 0, 1) == {
        "unavailable": [1],
        "hits": [],
        "next": None,
    }


def open_book(page, base, name):
    page.goto(base + "/library?tab=downloaded")
    with page.expect_file_chooser() as chooser:
        page.locator("label.shelf-import").filter(
            has=page.locator("#local-book-file")
        ).click()
    raw = (ASSETS / name).read_bytes()
    chooser.value.set_files(
        {"name": name, "mimeType": "application/pdf", "buffer": raw}
    )
    page.get_by_role("link", name="打开作品").click()
    key = "local_pdf_" + hashlib.sha256(raw).hexdigest()
    expect(page.locator("body")).to_have_attribute("data-key", key)
    return key, raw


def check_highlight(page, expected):
    sheet = page.locator("#hit-sheet")
    expect(sheet).to_be_visible()
    shot = Image.open(io.BytesIO(sheet.screenshot())).convert("RGB")
    pixels = shot.load()

    def is_highlight(rgb):
        red, green, blue = rgb
        return red > 220 and 155 < green < 244 and blue < 215 and red - green > 19

    gold = [
        (x, y)
        for y in range(shot.height)
        for x in range(shot.width)
        if is_highlight(pixels[x, y])
    ]
    assert gold
    xx, yy = zip(*gold)
    assert [
        min(xx) / shot.width,
        min(yy) / shot.height,
        max(xx) / shot.width,
        max(yy) / shot.height,
    ] == pytest.approx(expected, abs=0.012)
    # The transparent highlight covers real glyph ink as well as white paper.
    assert (
        sum(
            80 < r < 180 and 40 < g < 125 and b < 35
            for r, g, b in shot.crop(
                (min(xx) + 1, min(yy) + 1, max(xx) - 1, max(yy) - 1)
            ).getdata()
        )
        > 4
    )


def test_search_copy_and_return_to_saved_column(reader_browser):
    base, page = reader_browser
    page.set_viewport_size({"width": 390, "height": 800})
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
    key, raw = open_book(page, base, "survey.pdf")
    show_tools(page)
    page.get_by_role("button", name="双栏阅读").click()
    for _ in range(2):
        page.get_by_role("button", name="下一步").click()
    start = "第 1 / 3 页 · 右上"
    expect(page.locator("output")).to_have_text(start)
    page.get_by_role("button", name="查找文字").click()
    page.get_by_label("在原件中查找").fill("survey mark")
    page.get_by_role("button", name="查找", exact=True).click()
    rows = page.locator("#search-hits button")
    expect(rows).to_have_count(4)
    expect(page.locator("#missing-pages")).to_contain_text("第 3 页")
    rows.first.click()
    for i, box in enumerate(BOXES):
        expect(page.locator("#which-hit")).to_have_text(
            f"第 {i // 2 + 1} 页 · 第 {i + 1} 处"
        )
        check_highlight(page, box)
        if i == 2 and (out := os.environ.get("WR_PDF154_EVIDENCE")):
            page.screenshot(path=Path(out) / "web-rotated.png")
        if i < 3:
            page.get_by_role("button", name="下一处").click()
    page.get_by_role("button", name="复制命中文字").click()
    assert page.evaluate("navigator.clipboard.readText()") == "Survey mark"
    page.get_by_role("button", name="结果列表").click()
    page.get_by_label("在原件中查找").fill("潮位复测")
    page.get_by_role("button", name="查找", exact=True).click()
    expect(rows).to_have_count(2)
    rows.last.click()
    page.get_by_role("button", name="返回阅读位置").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator("output")).to_have_text(start)
    page.reload()
    show_tools(page)
    expect(page.locator("output")).to_have_text(start)
    assert page.request.get(base + "/api/books/" + key + "/original").body() == raw
    page.get_by_role("button", name="查找文字").click()
    page.go_back()
    expect(page.get_by_role("dialog")).to_have_count(0)
    expect(page.locator("output")).to_have_text(start)


def test_scan_page_is_not_a_text_miss(reader_browser):
    base, page = reader_browser
    key, raw = open_book(page, base, "scan.pdf")
    show_tools(page)
    page.get_by_role("button", name="查找文字").click()
    page.get_by_label("在原件中查找").fill("Survey mark")
    page.get_by_role("button", name="查找", exact=True).click()
    expect(page.locator("#search-status")).to_have_text("文档没有可检索的文字层")
    expect(page.locator("#missing-pages")).to_contain_text("此页不可检索")
    expect(page.locator("#search-hits button")).to_have_count(0)
    assert page.request.get(base + "/api/books/" + key + "/original").body() == raw


def test_search_api_validates_cursor_and_reports_individual_scan_pages(
    tmp_path, monkeypatch
):
    from app import app
    from server import novel_api

    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path / "books"))
    monkeypatch.setattr(pdf_search, "PAGE_BATCH", 1)
    client = app.test_client()
    raw = (ASSETS / "survey.pdf").read_bytes()
    key = client.post("/api/books/import?filename=chart.pdf", data=raw).json["key"]
    endpoint = f"/api/pdf/{key}/text-search"
    for invalid in (
        [],
        {"q": " "},
        {"q": "x" * 201},
        {"q": "a", "offset": -1},
        {"q": "a", "page": True},
        {"q": "a", "page": 4},
    ):
        assert client.post(endpoint, json=invalid).status_code == 400
    for page in (1, 2, 3):
        response = client.post(endpoint, json={"q": "missing term", "page": page})
        assert response.status_code == 200
        assert response.json == {
            "hits": [],
            "unavailable": [3] if page == 3 else [],
            "next": [page + 1, 0] if page < 3 else None,
        }
    assert client.get(f"/api/books/{key}/original").data == raw
