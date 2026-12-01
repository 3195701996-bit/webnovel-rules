"""Read back real Markdown and PNG downloads from an isolated novel in Chrome."""
import json
import os
from pathlib import Path

import pytest
from PIL import Image
from test_novel_annotations import book, cache, put, select

from server import novel_api, state

PRIVATE = "复核人的私密备注"
FIRST = "北岸观测🧭与潮差e\u0301。"
LAST = "最后一行的独立符号🌙。"
LONG = FIRST * 90 + "\n" + LAST
SHORT = "测量员合上笔记，潮水把最后一道脚印带回了海里。"


@pytest.fixture
def export_shelf(reader_browser, tmp_path, monkeypatch):
    from app import app

    base, page = reader_browser
    for mod in (novel_api, state):
        monkeypatch.setattr(mod, "BOOKS_DIR", str(tmp_path))
    client = app.test_client()
    path, directory, _, second = book(tmp_path, lines=[FIRST * 90, LAST])
    state_file = directory / "_state.json"
    meta = json.loads(state_file.read_text())
    meta["book"]["name"] = "潮汐与海图"
    state_file.write_text(json.dumps(meta, ensure_ascii=False))
    cache(directory, second["url"], "附录\n\n" + SHORT)
    api = path + "/annotations"
    # Save appendix first to ensure that export order comes from the book.
    appendix = put(client, api, dict(select(client, path, SHORT, index=2), note="附录意见"))
    mark = put(client, api, dict(select(client, path, LONG), note=PRIVATE))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(7000)
    yield base, page, client, api, mark, appendix
    assert not errors


def open_from_book(base, page):
    page.goto(base + "/novel_detail?key=survey")
    page.get_by_text("更多工具", exact=True).click()
    page.get_by_role("link", name="导出划线笔记").click()
    page.get_by_role("button", name="全选本书").wait_for()


def download(page, name):
    with page.expect_download() as got:
        page.get_by_role("link", name=name, exact=True).click()
    result = got.value
    return result.suggested_filename, Path(result.path())


@pytest.mark.parametrize("width", [320, 1280])
def test_markdown_selection_privacy_and_scope(export_shelf, width):
    base, page, _, _, mark, appendix = export_shelf
    page.set_viewport_size({"width": width, "height": 780})
    open_from_book(base, page)
    page.get_by_label("章节", exact=True).select_option(appendix["url"])
    page.get_by_role("button", name="全选本章").click()
    page.get_by_label("章节", exact=True).select_option(mark["url"])
    page.get_by_role("button", name="全选本章").click()
    assert page.locator("#count").text_content() == "已选 2 条"
    assert page.get_by_role("button", name="预览图卡").is_disabled()
    page.get_by_role("button", name="预览 Markdown").press("Enter")
    filename, path = download(page, "保存 Markdown")
    content = path.read_text(encoding="utf-8")
    assert filename.endswith(".md") and "潮汐与海图" in filename
    assert content.index("测绘记录") < content.index("附录")
    assert FIRST in content and LAST in content and SHORT in content
    assert PRIVATE not in content and "附录意见" not in content
    assert "urn:survey:" not in content
    page.get_by_label("附上我的想法").check()
    assert page.locator("#preview").is_hidden()
    page.get_by_role("button", name="预览 Markdown").click()
    _, path = download(page, "保存 Markdown")
    assert PRIVATE in path.read_text(encoding="utf-8")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("link", name="返回作品").click()
    assert "/novel_detail?key=survey" in page.url


def test_long_card_all_pages_and_revoked_preview(export_shelf):
    base, page, client, api, mark, _ = export_shelf
    page.set_viewport_size({"width": 360, "height": 780})
    page.add_init_script("""(() => {
      window.painted = [];
      const orig = CanvasRenderingContext2D.prototype.fillText;
      CanvasRenderingContext2D.prototype.fillText = function(text, ...args) {
        window.painted.push([this.font, text, args[1]]);
        return orig.call(this, text, ...args);
      };
    })();""")
    open_from_book(base, page)
    page.get_by_role("checkbox", name=FIRST[:4], exact=False).check()
    page.get_by_label("附上我的想法").check()
    page.get_by_role("button", name="预览图卡").click()
    page.get_by_role("heading", name="图卡预览").wait_for()
    pages = int(page.locator("#card-counter").inner_text().split("/")[-1])
    assert pages > 1
    for n in range(1, pages + 1):
        if n > 1:
            page.get_by_role("button", name="下一张").click()
        filename, path = download(page, f"保存第 {n} 张 PNG")
        assert filename.endswith(f"-{n}.png")
        with Image.open(path) as bitmap:
            assert bitmap.format == "PNG" and bitmap.size == (1080, 1350)
            assert len(bitmap.convert("L").getcolors()) > 25
    cmd = page.evaluate("painted")
    combined = "".join(text for font, text, _ in cmd if "Georgia" in font)
    assert combined == LONG.replace("\n", "")
    assert any(text == PRIVATE for _, text, _ in cmd)
    assert all(0 < y < 1340 for _, _, y in cmd)
    assert page.get_by_role("button", name="下一张").is_disabled()
    # A stale draft must never silently produce a file with another writer's comment.
    assert client.post(api + "/" + mark["id"], json={
        "revision": mark["revision"], "note": "外部修改", "color": "rose"
    }).status_code == 200
    page.get_by_role("button", name="预览 Markdown").click()
    page.get_by_role("button", name="重新读取笔记").wait_for()
    assert page.locator("#preview").is_hidden() and not page.locator("#save-file").get_attribute("href")
    page.get_by_role("button", name="重新读取笔记").click()
    page.get_by_text("已选 0 条", exact=True).wait_for()
    assert not page.get_by_role("checkbox", name=FIRST[:4], exact=False).is_checked()


def test_open_from_reader_and_download_one_short_card(export_shelf, tmp_path):
    base, page, _, _, _, appendix = export_shelf
    page.goto(base + "/reader/survey?ch=2")
    page.locator("#paper .body > p").first.wait_for()
    page.keyboard.press("Alt+Shift+n")
    page.get_by_role("dialog", name="划线笔记").get_by_role("link", name="导出划线笔记").click()
    assert "origin=reader" in page.url
    page.get_by_label("章节", exact=True).select_option(appendix["url"])
    page.get_by_role("button", name="全选本章").click()
    page.get_by_role("button", name="预览图卡").click()
    _, png = download(page, "保存 PNG 图卡")
    assert page.locator("#card-pages").is_hidden()
    with Image.open(png) as bitmap:
        assert bitmap.width == 1080 and 420 <= bitmap.height < 1350
        bitmap.save(Path(os.environ.get("WR_NOTE_CARD_EVIDENCE", tmp_path)) / "sample-note.png")
    page.get_by_role("link", name="返回阅读器").click()
    assert page.url == base + "/reader/survey?ch=2"
    page.get_by_text(SHORT, exact=True).wait_for()
