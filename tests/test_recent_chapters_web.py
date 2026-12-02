"""Normal detail, original-sentence bookmarks and single-chapter retry in installed Chrome."""
import json
import runpy
from pathlib import Path

import pytest

from novel_detail_web_actions import open_novel_tools
from test_novel_jump_history_web import chapter, open_dialog, search

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def harbor(reader_browser, tmp_path, monkeypatch):
    from engine import source_mgr
    from server import novel_api, state
    assets = Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets/recent_chapters"
    Harbor = runpy.run_path(str(assets / "harbor.py"))["Harbor"]
    monkeypatch.setattr(source_mgr, "SOURCES_DIR", str(tmp_path / "sources"))
    for module in [state, novel_api]:
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    book = Harbor(tmp_path / "books")
    try:
        yield (*reader_browser, book)
    finally:
        book.close()


@pytest.mark.parametrize("width", [320, 1280])
def test_recent_chapters_round_trip(harbor, tmp_path, width):
    base, page, book = harbor
    page.set_viewport_size(dict(width=width, height=800))
    reader = f"{base}/reader/{book.key}"
    api = f"{base}/api/books/{book.key}"
    cache40, cache41 = (book.cache(i).read_bytes() for i in (40, 41))
    page.goto(reader + "?ch=40")
    dialog = search(page, book.quote)
    dialog.get_by_role("button", name="保存书签").click()
    expect(dialog.get_by_role("status")).to_contain_text("1 枚书签")
    page.goto(base + "/library?tab=downloaded")
    page.get_by_role("link", name=book.title, exact=True).click()
    page.get_by_role("link", name="查看完整目录").click()
    open_novel_tools(page)
    page.get_by_role("button", name="复查最近章节").press("Enter")
    dialog = page.get_by_role("dialog", name="复查最近章节")
    expect(dialog.locator("select")).to_have_value("3")
    assert book.requests == []

    def run(revised, added, unavailable):
        dialog.get_by_role("button", name="开始复查").press("Enter")
        expect(dialog.get_by_role("status")).to_have_text(
            f"本次新发现修订 {revised} 章，新增 {added} 章。暂时无法核对 {unavailable} 章。", timeout=12000)
        expect(dialog.locator("section")).to_have_count(4)
        assert book.requests[-4:] == ["/", "/39.html", "/40.html", "/41.html"]

    run(1, 1, 1)
    expect(dialog.locator("section").filter(has_text=book.name(40))).to_contain_text("港口水尺为四十格。")
    expect(dialog.locator("section").filter(has_text=book.name(40))).to_contain_text("港口水尺为四十六格。")
    dialog.screenshot(path=tmp_path / f"recent-{width}.png")
    run(0, 0, 1)
    expect(dialog.locator("section").filter(has_text=book.name(40))).to_contain_text("已见修订")
    book.recover()
    run(0, 0, 0)
    assert book.requests == ["/", "/39.html", "/40.html", "/41.html"] * 3
    assert (book.cache(40).read_bytes(), book.cache(41).read_bytes()) == (cache40, cache41)
    assert not book.cache(42).exists()
    if width == 1280:
        dialog.locator("select").select_option("5")
        dialog.get_by_role("button", name="开始复查").click()
        expect(dialog.locator("section")).to_have_count(6)
        assert book.requests[-6:] == ["/", *(f"/{n}.html" for n in range(37, 42))]


    def read_bookmark():
        page.goto(reader + "?ch=41&catalog=local")
        chapter(page, book.name(41))
        expect(page.locator("#paper")).to_contain_text("本地旧册第41页")
        marks = open_dialog(page, "书签与正文查找")
        marks.get_by_role("button", name="从这里阅读").click()
        chapter(page, book.name(40))
        expect(page.locator("#paper mark")).to_have_text(book.quote)

    read_bookmark()
    assert page.request.post(api + "/chapter/40").ok
    read_bookmark()
    expect(page.locator("#paper")).to_contain_text("校订说明已补录")
    assert book.cache(41).read_bytes() == cache41


def test_imported_book_never_contacts_source(harbor):
    base, page, book = harbor
    path = book.directory / "_state.json"
    data = json.loads(path.read_bytes())
    data["local_import"] = {"format": "txt"}
    path.write_text(json.dumps(data))
    page.goto(f"{base}/novel_detail?key={book.key}")
    open_novel_tools(page)
    expect(page.get_by_role("button", name="复查最近章节")).to_have_count(0)
    assert page.request.post(f"{base}/api/books/{book.key}/check-update?mode=recent").status == 409
    assert not book.requests
