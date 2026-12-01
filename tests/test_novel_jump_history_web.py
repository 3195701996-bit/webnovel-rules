"""Per-open jump history in Chrome, against a Flask shelf containing a local survey EPUB."""

from novel_reader_controls import reveal_reader_tools
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from engine.app_utils import cache_key_of
from engine.local_books import import_local_novel

expect = pytest.importorskip("playwright.sync_api").expect

A, B, C, D = TITLES = ("设站方法", "水准测线", "闭合差复核", "仪器归档")
MATCH = "北岸转点"
BOOKMARK = "基座复位"
LONG_PARAGRAPH = 5


def survey_epub():
    """Each paper page and search result has a known address in reader-visible text."""
    output = BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("META-INF/container.xml",
                         '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
        manifest = '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
        spine, toc, pages = [], [], []
        for i, title in enumerate(TITLES, 1):
            path = f"section-{i}.xhtml"
            manifest += f'<item id="s{i}" href="{path}" media-type="application/xhtml+xml"/>'
            spine.append(f'<itemref idref="s{i}"/>')
            toc.append(f'<li><a href="{path}">{title}</a></li>')
            lines = [f"测点 {n}。" + "两次读数均已复核。" * 9 for n in range(46)]
            if title == B:
                lines[LONG_PARAGRAPH] = "测线起点。" + "🧭转点高程复测。" * 900 + MATCH
            if title == D:
                lines = ["复核脚架。", BOOKMARK + "后收回标尺。"]
            target = {A: 12, B: LONG_PARAGRAPH, C: 24, D: 1}[title]
            pages.append(f'<li><a href="{path}#plate">P-{i}</a></li>')
            body = "".join(f'<p id="plate">{line}</p>' if j == target else f"<p>{line}</p>"
                           for j, line in enumerate(lines))
            archive.writestr(path, f"<html><body><h1>{title}</h1>{body}</body></html>")
        archive.writestr("book.opf", "<package><metadata><title>河岸测绘手记</title></metadata>"
                         f'<manifest>{manifest}</manifest><spine>{"".join(spine)}</spine></package>')
        archive.writestr("nav.xhtml", '<html xmlns:epub="http://www.idpf.org/2007/ops"><body>'
                         f'<nav epub:type="toc"><ol>{"".join(toc)}</ol></nav>'
                         f'<nav epub:type="page-list"><ol>{"".join(pages)}</ol></nav></body></html>')
    output.seek(0)
    return output


@dataclass
class Shelf:
    base: str
    key: str
    directory: Path
    chapters: list

    @property
    def reader(self):
        return f"{self.base}/reader/{self.key}"

    def progress(self, page):
        response = page.request.get(f"{self.base}/api/books/{self.key}/progress")
        assert response.ok
        data = response.json()
        return data["chapter_url"], data.get("idx", 0), data.get("pct", 0)

    def cache(self, title):
        chapter = self.chapters[TITLES.index(title)]
        return self.directory / (cache_key_of(chapter["url"]) + ".cache")


@pytest.fixture
def survey(reader_browser, tmp_path, monkeypatch):
    from server import novel_api, state

    base, page = reader_browser
    books = tmp_path / "books"
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    key = import_local_novel(books, "河岸测绘手记.epub", survey_epub())["key"]
    directory = books / key
    chapters = json.loads((directory / "_state.json").read_bytes())["chapters"]
    assert [c["name"] for c in chapters] == list(TITLES)
    errors, source_requests = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def observe(request):
        if ("/chapter/" in request.url and request.method != "GET") or request.url.endswith(
            ("/download-missing", "/check-update")
        ):
            source_requests.append((request.method, request.url))

    page.on("request", observe)
    page.set_default_timeout(5000)
    yield page, Shelf(base, key, directory, chapters)
    assert not errors
    assert not source_requests


def chapter(page, title):
    expect(page.locator("#paper h1")).to_have_text(title)


def open_dialog(page, name):
    reveal_reader_tools(page)
    toggle = page.get_by_role("button", name="目录", exact=True)
    if toggle.is_visible() and toggle.get_attribute("aria-expanded") != "true":
        toggle.click()
    page.get_by_role("button", name=name, exact=True).click()
    dialog = page.get_by_role("dialog", name=name, exact=True)
    expect(dialog).to_be_visible()
    return dialog


@contextmanager
def saved_chapter(page, title):
    # Wait for the browser's write before inspecting server-side resume on another connection.
    def matches(response):
        req = response.request
        return (req.method == "POST" and response.url.endswith("/progress")
                and req.post_data_json.get("name") == title)

    with page.expect_response(matches) as saved:
        yield
    assert saved.value.ok


def paper_page(page, title):
    dialog = open_dialog(page, "纸书页码")
    with saved_chapter(page, title):
        dialog.get_by_role("button", name=re.compile(f"^P-{TITLES.index(title) + 1}")).click()
    chapter(page, title)
    expect(dialog).to_be_hidden()


def search(page, term):
    dialog = open_dialog(page, "书签与正文查找")
    dialog.get_by_role("searchbox").fill(term)
    dialog.get_by_role("button", name="查找", exact=True).click()
    expect(dialog.locator("li mark")).to_have_text(term)
    return dialog


def history(page, titles, current=None):
    dialog = open_dialog(page, "最近跳转")
    rows = dialog.locator("li button")
    expect(rows).to_have_count(len(titles))
    if titles:
        expect(rows).to_contain_text(titles)
    selected = dialog.locator('li button[aria-current="location"]')
    if current is None:
        expect(selected).to_have_count(0)
    else:
        expect(rows.nth(current)).to_have_attribute("aria-current", "location")
        expect(selected).to_have_count(1)
    expect(dialog.get_by_role("button", name="后退")).to_be_enabled(enabled=current is not None and current > 0)
    expect(dialog.get_by_role("button", name="前进")).to_be_enabled(
        enabled=current is not None and current < len(titles) - 1)
    return dialog


def traverse(page, dialog, action, title):
    with saved_chapter(page, title):
        dialog.get_by_role("button", name=action, exact=True).click()
    expect(dialog).to_be_hidden()
    chapter(page, title)


def test_search_paper_bookmark_history_and_branch_pruning(survey, tmp_path):
    page, shelf = survey
    page.goto(shelf.reader)
    chapter(page, A)
    dialog = search(page, BOOKMARK)
    dialog.get_by_role("button", name="保存书签").click()
    expect(dialog.get_by_role("status")).to_contain_text("1 枚书签")
    dialog.get_by_role("button", name="关闭").click()
    history(page, []).get_by_role("button", name="关闭").click()

    search(page, MATCH).get_by_role("button", name="从这里阅读").click()
    chapter(page, B)
    expect(page.locator("#paper mark")).to_have_text(MATCH)
    paper_page(page, C)
    titles = [A, B, C]
    traverse(page, history(page, titles, 2), "后退", B)
    dialog = history(page, titles, 1)
    dialog.screenshot(path=tmp_path / "novel-jump-history-web.png", animations="disabled")
    traverse(page, dialog, "后退", A)
    traverse(page, history(page, titles, 0), "前进", B)
    traverse(page, history(page, titles, 1), "前进", C)
    dialog = history(page, titles, 2)
    dialog.locator("li button").filter(has_text=A).click()
    expect(dialog).to_be_hidden()
    chapter(page, A)
    traverse(page, history(page, titles, 0), "前进", B)

    dialog = open_dialog(page, "书签与正文查找")
    expect(dialog.locator("li mark")).to_have_text(BOOKMARK)
    dialog.get_by_role("button", name="从这里阅读").click()
    chapter(page, D)
    expect(page.locator("#paper mark")).to_have_text(BOOKMARK)
    traverse(page, history(page, [A, B, D], 2), "后退", B)
    chapter_url, idx, pct = shelf.progress(page)
    assert (chapter_url, idx) == (shelf.chapters[1]["url"], 2)
    assert 0 < pct < 100

    page.goto("about:blank")
    page.goto(shelf.reader)
    chapter(page, B)
    history(page, []).get_by_role("button", name="关闭").click()
    # Normal resume has one-percent precision. Read the rendered viewport independently.
    restored = page.locator("#paper").evaluate("p => scrollY * 100 / (p.scrollHeight - innerHeight)")
    assert abs(restored - pct) <= 1
    bookmarks = open_dialog(page, "书签与正文查找")
    expect(bookmarks.locator("li mark")).to_have_text(BOOKMARK)


def test_reordered_history_follows_chapter_url_and_updates_toc(survey):
    page, shelf = survey
    page.goto(shelf.reader)
    chapter(page, A)
    paper_page(page, B)
    path = shelf.directory / "_state.json"
    state = json.loads(path.read_bytes())
    state["chapters"] = [shelf.chapters[i] for i in (3, 0, 2, 1)]
    path.write_text(json.dumps(state), encoding="utf-8")

    for action, origin, title, new_index in [("后退", 1, A, 2), ("前进", 0, B, 4)]:
        traverse(page, history(page, [A, B], origin), action, title)
        row = page.locator("#chapter-list .current")
        expect(row).to_have_attribute("data-ch-idx", str(new_index))
        expect(row).to_contain_text(title)
        assert shelf.progress(page)[:2] == (shelf.chapters[TITLES.index(title)]["url"], new_index)


def test_changed_chapter_preserves_view_resume_and_forward_branch(survey):
    page, shelf = survey
    page.goto(shelf.reader)
    chapter(page, A)
    paper_page(page, B)
    paper_page(page, C)
    titles = [A, B, C]
    traverse(page, history(page, titles, 2), "后退", B)
    before = shelf.progress(page)
    scroll = page.evaluate("scrollY")
    # Both the old paper label and the history item still point to an existing paragraph.
    # Only the revision distinguishes the changed text at the same URL and ordinal.
    cache = shelf.cache(C)
    original = cache.read_bytes()
    cache.write_bytes(original.replace("两次读数".encode(), "本次高程".encode()))
    dialog = open_dialog(page, "纸书页码")
    dialog.get_by_role("button", name=re.compile("^P-3")).click()
    expect(dialog.get_by_role("status")).to_contain_text("变")
    dialog.get_by_role("button", name="关闭").click()
    dialog = history(page, titles, 1)
    dialog.get_by_role("button", name="前进").click()
    expect(dialog.get_by_role("status")).to_contain_text("变")
    expect(dialog.locator('li button[aria-current="location"]')).to_contain_text(B)
    dialog.get_by_role("button", name="关闭").click()
    chapter(page, B)
    assert abs(page.evaluate("scrollY") - scroll) <= 1
    assert shelf.progress(page) == before
    cache.write_bytes(original)
    traverse(page, history(page, titles, 1), "前进", C)


# Range geometry is an independent oracle for a paragraph several screens long.
# The reader can restore the correct paragraph while still showing the wrong column.
GLYPH_BOX = """(p, offset) => {
    const r = new Range();
    // A search highlight splits a paragraph into multiple DOM text nodes.
    const nodes = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
    let node;
    while ((node = nodes.nextNode()) && offset >= node.length) offset -= node.length;
    r.setStart(node, offset);
    r.setEnd(node, offset + 1);
    const glyph = r.getBoundingClientRect();
    const flow = p.closest('.reader-flow').getBoundingClientRect();
    const header = document.querySelector('.topbar');
    const edge = getComputedStyle(header).position === 'sticky'
        ? Math.max(0, header.getBoundingClientRect().bottom) : 0;
    return {y: glyph.top - edge, line: parseFloat(getComputedStyle(p).lineHeight),
        onPage: glyph.left >= flow.left - 1 && glyph.right <= flow.right + 1 &&
                glyph.top >= flow.top - 1 && glyph.bottom <= flow.bottom + 1};
}"""


@pytest.mark.parametrize("layout", ["scroll", "paged"])
def test_reflow_restores_character_after_reading_further(survey, layout):
    page, shelf = survey
    page.set_viewport_size({"width": 390, "height": 780})
    page.goto(shelf.reader)
    chapter(page, A)
    if layout == "paged":
        reveal_reader_tools(page)
        page.get_by_role("button", name="阅读设置").click()
        page.get_by_label("阅读方式").select_option("paged")
        page.keyboard.press("Escape")
    paper_page(page, B)
    para = page.locator("#paper .body > p").nth(LONG_PARAGRAPH)
    if layout == "scroll":
        offset = 2100
        delta = para.evaluate(GLYPH_BOX, offset)["y"]
        page.evaluate('d => window.scrollBy({top:d - 2, behavior:"instant"})', delta)
        inset = para.evaluate(GLYPH_BOX, offset)["y"]
        assert abs(inset) <= 3
        paper_page(page, C)
    else:
        controls = page.get_by_role("navigation", name="屏幕翻页")
        for _ in range(3):
            controls.get_by_role("button", name="下一屏").click()
        offset = para.evaluate("""p => {
            const flow = p.closest('.reader-flow').getBoundingClientRect();
            const caret = document.caretRangeFromPoint(flow.left + 4, flow.top + 12);
            return caret?.startContainer === p.firstChild ? caret.startOffset : -1;
        }""")
        assert offset > 100 and para.evaluate(GLYPH_BOX, offset)["onPage"]
        # A traversal must also update the place being left, without appending another row.
        traverse(page, history(page, [A, B], 1), "后退", A)

    page.set_viewport_size({"width": 720, "height": 430})
    if layout == "scroll":
        traverse(page, history(page, [A, B, C], 2), "后退", B)
        box = para.evaluate(GLYPH_BOX, offset)
        assert abs(box["y"] - inset) <= box["line"] + 1
    else:
        traverse(page, history(page, [A, B], 0), "前进", B)
        assert para.evaluate(GLYPH_BOX, offset)["onPage"]
    expect(page.get_by_role("button", name="目录", exact=True)).to_have_attribute("aria-expanded", "false")


def test_list_selects_distinct_characters_in_the_same_paragraph(survey):
    page, shelf = survey
    page.goto(shelf.reader)
    chapter(page, A)
    paper_page(page, B)
    paragraph = page.locator("#paper .body > p").nth(LONG_PARAGRAPH)
    start_y = paragraph.evaluate(GLYPH_BOX, 0)["y"]
    prefix, match, _ = paragraph.text_content().partition(MATCH)
    assert match == MATCH
    character_number = len(prefix) + 1
    hit = len(prefix.encode("utf-16-le")) // 2
    assert hit > character_number  # Non-BMP compass symbols precede the search target.
    search(page, MATCH).get_by_role("button", name="从这里阅读").click()
    expect(page.locator("#paper mark")).to_have_text(MATCH)
    hit_y = paragraph.evaluate(GLYPH_BOX, hit)["y"]
    assert 0 <= hit_y < page.viewport_size["height"]
    paper_page(page, C)

    # The two rows have the same chapter URL, revision, paragraph number and title.
    # Selecting either one must show its own character, even after the mark is gone.
    current = 3
    for chosen, offset, expected_y in [(1, 0, start_y), (2, hit, hit_y)]:
        dialog = history(page, [A, B, B, C], current)
        row = dialog.locator("li button").nth(chosen)
        expect(row).to_contain_text(f"第 {LONG_PARAGRAPH + 1} 段")
        if offset:
            expect(row).to_have_accessible_name(re.compile(f"第 {character_number} 字符"))
        else:
            expect(row).not_to_contain_text("字符")
        row.click()
        expect(dialog).to_be_hidden()
        chapter(page, B)
        assert abs(paragraph.evaluate(GLYPH_BOX, offset)["y"] - expected_y) <= 2
        current = chosen


@pytest.mark.parametrize("pending", ["cancelled-search", "superseded-back"])
def test_late_reply_cannot_overwrite_later_jump(survey, pending):
    page, shelf = survey
    page.goto(shelf.reader)
    chapter(page, A)
    if pending == "cancelled-search":
        dialog = search(page, MATCH)
        pattern, button = "**/locations/resolve", "从这里阅读"
        titles = [A, C]
    else:
        paper_page(page, B)
        paper_page(page, C)
        titles = [A, B, C]
        traverse(page, history(page, titles, 2), "后退", B)
        dialog = history(page, titles, 1)
        pattern, button = "**/chapter/1?chapter_url=*", "后退"

    # Only delay delivery to Chrome. The held result is a successful real Flask response.
    held = []
    page.route(pattern, lambda route: held.append(route), times=1)
    with page.expect_request(pattern):
        dialog.get_by_role("button", name=button, exact=True).click()
    response = held[0].fetch()
    assert response.ok
    if pending == "cancelled-search":
        assert response.json()["chapter"]["name"] == B
        dialog.get_by_role("button", name="关闭").click()
        paper_page(page, C)
    else:
        assert response.json()["name"] == A
        traverse(page, dialog, "前进", C)
    before = shelf.progress(page)
    assert before[:2] == (shelf.chapters[2]["url"], 3)
    with page.expect_response(pattern) as late:
        held[0].fulfill(response=response)
    late.value.finished()
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")
    chapter(page, C)
    assert shelf.progress(page) == before
    traverse(page, history(page, titles, len(titles) - 1), "后退", titles[-2])


def test_short_chapter_read_preview_cancel_and_ordinary_turns(survey):
    page, shelf = survey
    page.goto(shelf.base + "/library?view=short-chapters&minutes=2")
    row = page.locator(".chapter").filter(has_text=D)
    expect(row).to_be_visible()
    assert shelf.progress(page) == ("", 0, 0)
    with page.expect_response(lambda r: "/chapter/" in r.url and "time_budget=" in r.url) as checked:
        row.click()
    assert checked.value.ok
    chapter(page, D)
    history(page, []).get_by_role("button", name="关闭").click()

    page.keyboard.press("ArrowLeft")
    chapter(page, C)
    page.locator("#paper .body > p").nth(12).evaluate("p => p.scrollIntoView()")
    page.get_by_label("临时翻阅已下载章节").check()
    page.get_by_role("link", name=re.compile(A)).click()
    preview = page.get_by_role("dialog", name=A)
    expect(preview.get_by_role("button", name="从这章开始读")).to_be_enabled()
    preview.get_by_role("button", name="回到原处").click()
    search(page, MATCH).get_by_role("button", name="关闭").click()
    open_dialog(page, "纸书页码").get_by_role("button", name="关闭").click()
    chapter(page, C)
    history(page, []).get_by_role("button", name="关闭").click()
    assert shelf.progress(page)[:2] == (shelf.chapters[2]["url"], 3)

    page.get_by_label("临时翻阅已下载章节").check()
    page.get_by_role("link", name=re.compile(A)).click()
    page.get_by_role("dialog", name=A).get_by_role("button", name="从这章开始读").click()
    chapter(page, A)
    page.get_by_role("link", name=re.compile(B)).click()
    chapter(page, B)
    traverse(page, history(page, [C, A, B], 2), "后退", A)


def test_history_keeps_50_positions_including_origin_and_prunes_before_eviction(survey):
    page, shelf = survey
    titles = [f"第{i}章 河岸测站 {i:02d}" for i in range(1, 58)]
    log = "\n".join(f"{title}\n水准尺读数 {i} 毫米。" for i, title in enumerate(titles, 1))
    imported = page.request.post(
        shelf.base + "/api/books/import", params={"filename": "河岸测站日志.txt"},
        data=log.encode(), headers={"Content-Type": "application/octet-stream"},
    )
    assert imported.status == 201, imported.text()
    page.goto(shelf.base + "/reader/" + imported.json()["key"])
    chapter(page, titles[0])

    for count, title in enumerate(titles[1:56], 2):
        page.get_by_role("link", name=re.compile(re.escape(title))).click()
        chapter(page, title)
        if count in (50, 51):
            history(page, titles[count - 50:count], 49).get_by_role("button", name="关闭").click()

    retained = titles[6:56]
    dialog = history(page, retained, 49)
    traverse(page, dialog, re.compile(re.escape(retained[0])), retained[0])
    traverse(page, history(page, retained, 0), "前进", retained[1])
    traverse(page, history(page, retained, 1), re.compile(re.escape(retained[-1])), retained[-1])
    traverse(page, history(page, retained, 49), "后退", retained[-2])

    # Replacing 56 with 57 from position 55 must keep 7 as the oldest reachable stop.
    page.get_by_role("link", name=re.compile(re.escape(titles[56]))).click()
    chapter(page, titles[56])
    dialog = history(page, retained[:-1] + [titles[56]], 49)
    traverse(page, dialog, re.compile(re.escape(retained[0])), retained[0])
