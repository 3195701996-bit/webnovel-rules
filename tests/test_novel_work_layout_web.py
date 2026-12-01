"""Reading and management entry points on the same novel at touch and desktop widths."""
from novel_reader_controls import reveal_reader_tools
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from novel_detail_web_actions import open_novel_tools
from test_short_chapters_web import write_book

expect = pytest.importorskip("playwright.sync_api").expect

TITLE = "沿岸航行手记"
INTRO = "冬天的第一次航行，从旧码头出发。"


@pytest.mark.parametrize("width,height", [(360, 800), (1366, 900)])
def test_detail_catalog_tools_and_explicit_progress(reader_browser, monkeypatch, tmp_path, width, height):
    from server import novel_api, state

    base, page = reader_browser
    books = tmp_path / "books"
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    rows = [(f"第{i}章 沿岸观测", f"第{i}次轮班。潮位落至三尺。") for i in range(1, 244)]
    path = write_book(books, "harbor", TITLE, rows)
    data = json.loads(path.read_text())
    data["book"].update(author="陈帆", intro=INTRO * 12)
    path.write_text(json.dumps(data), encoding="utf-8")
    assert page.request.post(base + "/api/books/harbor/progress", data=dict(idx=240, pct=31)).ok
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type in ("error", "warning") else None)
    page.set_viewport_size(dict(width=width, height=height))
    page.goto(base + "/novel_detail?key=harbor&catalog=local")
    title = page.get_by_role("heading", name=TITLE, exact=True)
    heading = page.get_by_role("heading", name="本地目录", exact=True)
    expect(title).to_be_in_viewport()
    expect(page).to_have_title(TITLE)
    expect(page.get_by_role("button", name="继续阅读", exact=False)).to_be_in_viewport()
    expect(page.get_by_role("button", name="定位在读")).to_be_visible()
    expect(heading).to_be_in_viewport()
    assert page.evaluate("scrollY === 0")
    assert not page.get_by_role("button", name="清洗预览").count()
    assert not page.locator("#intro-text").is_visible()
    if width > 1000:
        assert heading.bounding_box()["x"] > title.bounding_box()["x"] + title.bounding_box()["width"]
    page.screenshot(path=tmp_path / f"novel-detail-{width}.png")
    page.locator("#intro summary").press("Enter")
    expect(page.locator("#intro-text")).to_have_text(INTRO * 12)
    page.locator("#intro summary").press("Enter")
    open_novel_tools(page)
    expect(page.get_by_role("button", name="清洗预览")).to_be_visible()
    expect(page.get_by_role("link", name="导出划线笔记")).to_be_visible()
    page.locator("#novel-tools summary").press("Enter")
    page.get_by_role("link", name="目录", exact=True).press("Enter")
    expect(heading).to_be_focused()
    page.get_by_label("查找章节（章名或目录序号）").fill("243")
    expect(page.locator("#chap-list .chap-item")).to_have_count(1)
    page.get_by_role("button", name="定位在读").press("Enter")
    current = page.locator('#chap-list a[data-ch-idx="240"]')
    expect(current).to_be_focused()
    expect(current).to_be_in_viewport()
    page.set_viewport_size(dict(width=320, height=700))
    page.evaluate("document.documentElement.style.fontSize = '200%'")
    open_novel_tools(page)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.get_by_role("button", name="清洗预览").evaluate("e => e.scrollWidth <= e.clientWidth")
    page.locator("#novel-tools summary").press("Enter")
    page.get_by_label("查找章节（章名或目录序号）").fill("3")
    page.locator('#chap-list a[data-ch-idx="3"]').press("Enter")
    expect(page.locator("#paper h1")).to_have_text("第3章 沿岸观测")
    assert parse_qs(urlsplit(page.url).query)["ch"] == ["3"]
    reveal_reader_tools(page)
    page.get_by_role("link", name="返回作品目录").press("Enter")
    expect(page.get_by_label("查找章节（章名或目录序号）")).to_have_value("3")
    expect(page.locator('#chap-list a[data-ch-idx="3"]')).to_be_focused()
    assert not errors
