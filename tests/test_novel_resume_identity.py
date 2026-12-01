"""Reading positions belong to a chapter, even after the TOC is replaced."""
from novel_reader_controls import reveal_reader_tools
import json

import pytest
from engine.app_utils import cache_key_of


@pytest.fixture
def library(tmp_path, monkeypatch):
    import app
    from server import novel_api as api, state
    books = tmp_path / "books"
    directory = books / "sample"
    directory.mkdir(parents=True)
    progress = tmp_path / "progress.json"
    for module in (api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(progress))
    def catalog(*pairs):
        chapters = [dict(url=url, name=name) for url, name in pairs]
        filename = directory / "_state.json"
        filename.write_text(json.dumps(dict(book={"name": "样书"}, chapters=chapters, completed=[])))
        state.invalidate_book_state(str(filename))
        for url, name in pairs:
            text = "\n".join(f"{url} 段落 {i}" for i in range(180))
            (directory / (cache_key_of(url) + ".cache")).write_text(name + "\n" + text)
    catalog(("a", "开篇"), ("b", "归来"))
    return app.app.test_client(), progress, catalog


def test_reorder_reissue_and_old_client(library):
    client, path, catalog = library
    url = "/api/books/sample/progress"
    assert client.post(url, json=dict(idx=2, pct=67, name="归来", chapter_url="b")).status_code == 200
    catalog(("x", "归来"), ("a", "开篇"), ("b", "改名后的归来"))
    p = client.get(url).json
    assert (p["idx"], p["pct"], p["name"]) == (3, 67, "改名后的归来")
    assert client.get("/api/books").json["books"][0]["read_idx"] == 3
    chapter = client.get("/api/books/sample/chapter/2?chapter_url=b").json
    assert (chapter["url"], chapter["index"]) == ("b", 3)
    # A reader opened before the edit is still reading the same resource.
    assert client.post(url, json=dict(idx=2, pct=80, name="归来", chapter_url="b")).status_code == 200
    raw = path.read_bytes()
    catalog(("x", "归来"), ("a", "开篇"))
    assert client.get(url).json["needs_selection"]
    shelf = client.get("/api/books").json["books"][0]
    assert shelf["read_idx"] == 0 and "目录" in shelf["read_note"]
    assert client.post(url, json=dict(idx=2, pct=0, name="归来", chapter_url="b")).status_code == 409
    assert client.get("/api/books/sample/chapter/2?chapter_url=b").status_code == 409
    assert path.read_bytes() == raw
    assert client.post(url, json=dict(idx=2, pct=3, name="开篇")).status_code == 200
    assert client.get(url).json["chapter_url"] == "a"


def test_legacy_record_never_chooses_between_names(library):
    client, path, catalog = library
    path.write_text(json.dumps({"sample":{"idx":2, "name":"归来", "pct":44}}))
    before = path.read_bytes()
    catalog(("b", "归来"), ("a", "开篇"))
    p = client.get("/api/books/sample/progress").json
    assert (p["idx"], p["pct"]) == (1, 44)
    catalog(("a", "归来"), ("b", "归来"))
    assert client.get("/api/books/sample/progress").json["needs_selection"]
    assert path.read_bytes() == before


def test_browser_restores_position_and_protects_removed_chapter(library, reader_browser):
    from playwright.sync_api import expect
    base, page = reader_browser
    client, progress, catalog = library
    assert client.post("/api/books/sample/progress", json={"idx":2, "chapter_url":"b", "pct":63}).status_code == 200
    catalog(("b", "改名"), ("a", "开篇"))
    with page.expect_response(lambda res: res.request.method == "POST" and res.url.endswith("/progress")) as saved:
        page.goto(base + "/reader/sample")
    assert saved.value.ok
    expect(page.locator("#paper h1")).to_have_text("改名")
    record = json.loads(progress.read_text())["sample"]
    assert record["idx"] == 1 and record["chapter_url"] == "b" and abs(record["pct"] - 63) <= 1
    page.goto("about:blank")
    catalog(("a", "开篇"))
    page.goto(base + "/reader/sample")
    expect(page.locator("#paper")).to_contain_text("目录选择")
    assert json.loads(progress.read_text())["sample"]["chapter_url"] == "b"
    with page.expect_response(lambda res: res.request.method == "POST" and res.url.endswith("/progress")):
        page.locator('.reader-side .ch[data-ch-idx="1"]').click()
    record = json.loads(progress.read_text())["sample"]
    assert (record["chapter_url"], record["pct"]) == ("a", 0)
    page.goto(base + "/reader/sample?ch=42&chapter_url=a")
    expect(page.locator("#paper h1")).to_have_text("开篇")


@pytest.mark.parametrize("width", [390, 1280])
def test_reader_typography_survives_reload_and_keeps_paragraph(library, reader_browser, width):
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 720})
    page.goto(base + "/reader/sample")
    paper = page.locator("#paper")
    paragraph = paper.locator(".body > p").nth(65)
    paragraph.wait_for()
    reveal_reader_tools(page)
    page.locator("#m-settings" if width == 390 else "#desktop-settings").click()
    # Put the same paragraph through a reflow as a reader far into a chapter.
    paragraph.evaluate("""p => {
        p.scrollIntoView({block:'start',behavior:'instant'});
        const edge = Math.max(0,document.querySelector('.topbar').getBoundingClientRect().bottom);
        window.scrollBy({top:p.getBoundingClientRect().top-edge+4,behavior:'instant'})
    }""")
    for key, value in [('gap', '2em'), ('margin', '40px'), ('weight', '700'), ('align', 'start')]:
        page.locator('#novel-' + key).select_option(value)
    def check_styles():
        assert paper.evaluate("el=>getComputedStyle(el).paddingLeft") == "40px"
        actual = paragraph.evaluate("""p => { const s = getComputedStyle(p); return [
            s.fontWeight,s.textAlign,parseFloat(s.marginBlockEnd)/parseFloat(s.fontSize)] }""")
        assert actual == ['700', 'start', 2]
    check_styles()
    assert paragraph.evaluate("""p => {
        const edge = Math.max(0,document.querySelector('.topbar').getBoundingClientRect().bottom)
        const b = p.getBoundingClientRect(); return b.top <= edge+1 && b.bottom >= edge
    }""")
    page.reload()
    paragraph.wait_for()
    check_styles()
    reveal_reader_tools(page)
    page.locator("#m-settings" if width == 390 else "#desktop-settings").click()
    assert page.locator("#novel-margin").input_value() == "40px"
