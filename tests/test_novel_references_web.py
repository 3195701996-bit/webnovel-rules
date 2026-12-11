"""Paragraph references exercised through the normal Chrome reader and a local Flask shelf."""
from novel_reader_controls import reveal_reader_tools
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import pytest

from engine.app_utils import cache_key_of

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect

SURVEY = "第一章 河岸测线"
LOG = "第二章 岩芯编录"
INDEX = "第三章 测点索引"
QUOTE = "将🧭方位角换算为真北读数，图注保留 <em>层理</em>。"
LONG = "".join(f"🧭测站{i:03d}核验岩层倾角。" for i in range(360))
LOG_LINES = [f"钻孔{i:02d}。" + "核验岩性、层位和采样深度。" * 7 for i in range(45)]
ORIGINAL = [(SURVEY, ["东岸基准点。", QUOTE, LONG]), (LOG, LOG_LINES), (INDEX, ["图幅交接表。"])]
BOOK_TITLE = "河岸地质测绘手册"


@dataclass
class Book:
    page: playwright.Page
    base: str
    key: str
    directory: Path
    sections: list
    chapters: list

    @property
    def api(self):
        return f"{self.base}/api/books/{self.key}"

    def cache(self, index):
        return self.directory / (cache_key_of(self.chapters[index - 1]["url"]) + ".cache")

    def progress(self):
        response = self.page.request.get(self.api + "/progress")
        assert response.ok, response.text()
        return response.json()

    @contextmanager
    def saved(self, title, *, inside=False):
        def matches(response):
            if response.url != self.api + "/progress" or response.request.method != "POST":
                return False
            pos = response.request.post_data_json
            return pos["name"] == title and (not inside or 0 < pos["pct"] < 100)

        with self.page.expect_response(matches) as saved:
            yield
        assert saved.value.ok, saved.value.text()

    def enter(self, index=None):
        url = f"{self.base}/reader/{self.key}"
        title = self.sections[index - 1][0] if index else self.progress()["name"]
        with self.saved(title):
            self.page.goto(url if index is None else f"{url}?ch={index}")
        expect(self.page.locator("#paper h1")).to_have_text(title)


@pytest.fixture
def shelf(reader_browser, tmp_path, monkeypatch):
    from server import novel_api, state

    base, page = reader_browser
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    books, errors, forbidden = [], [], []
    page.set_default_timeout(5000)
    page.on("pageerror", lambda exc: errors.append(str(exc)))

    def observe(request):
        if (request.method != "GET" and re.search(r"/(?:bookmarks|chapter)(?:/|$)", request.url)
                or request.url.endswith(("/download-missing", "/check-update"))):
            forbidden.append((request.method, request.url))

    page.on("request", observe)

    def add(sections):
        text = "\n".join(line for title, lines in sections for line in [title, *lines])
        response = page.request.post(base + "/api/books/import", params={"filename": BOOK_TITLE + ".txt"},
                                     headers={"Content-Type": "text/plain"}, data=text.encode())
        assert response.status == 201, response.text()
        key = response.json()["key"]
        directory = tmp_path / "books" / key
        chapters = json.loads((directory / "_state.json").read_bytes())["chapters"]
        assert [c["name"] for c in chapters] == [title for title, _ in sections]
        book = Book(page, base, key, directory, sections, chapters)
        books.append(book)
        return book

    yield add
    for book in books:
        marks = page.request.get(book.api + "/bookmarks")
        assert marks.ok and marks.json()["items"] == []
    assert not errors
    assert not forbidden


def button(root, label):
    return root.get_by_role("button", name=label, exact=True)


def references(page):
    reveal_reader_tools(page)
    toc = button(page, "目录")
    if toc.is_visible() and toc.get_attribute("aria-expanded") != "true":
        toc.click()
    button(page, "段落引用").click()
    dialog = page.get_by_role("dialog", name="段落引用", exact=True)
    expect(dialog).to_be_visible()
    return dialog


def field(dialog, label):
    return dialog.get_by_role("textbox", name=label, exact=True)


def copy_reference(book, dialog, paragraph=None):
    picker = dialog.get_by_role("combobox", name="引用段落")
    if paragraph is not None:
        picker.select_option(str(paragraph))
    with book.page.expect_response(book.api + "/references") as created:
        button(dialog, "复制段落引用").click()
    response = created.value
    assert response.ok, response.text()
    assert response.request.method == "POST"
    anchor = response.request.post_data_json["anchor"]
    result = response.json()
    assert result["reference"].startswith("wnref:1:")
    assert result["paragraph"] == anchor["paragraph"]
    expect(field(dialog, "已生成的段落引用")).to_have_value(result["reference"])
    return anchor, result


def resolve(book, control, reference, *, confirmed=False, cursor=""):
    with book.page.expect_response(book.api + "/references/resolve") as response:
        control.click()
    reply = response.value
    request = reply.request
    assert request.method == "POST"
    body = request.post_data_json
    assert body["reference"] == reference
    assert body.get("confirm_other_edition", False) is confirmed
    assert body.get("cursor", "") == cursor
    return reply


def open_reference(book, dialog, reference):
    field(dialog, "粘贴段落引用").fill(reference)
    return resolve(book, button(dialog, "打开段落引用"), reference)


def scroll_and_save(book, locator, script):
    with book.saved(book.page.locator("#paper h1").inner_text(), inside=True):
        locator.evaluate(script)
    assert 0 < book.progress()["pct"] < 100


def local_position(book):
    return book.page.evaluate("key => JSON.parse(localStorage.getItem('reader:' + key))", book.key)


@contextmanager
def unchanged(book):
    """Observe *every* browser progress POST, even writes that restore the same values."""
    before, local = book.progress(), local_position(book)
    writes = []

    def record(request):
        if request.method == "POST" and request.url.endswith("/progress"):
            writes.append(request.post_data_json)

    book.page.on("request", record)
    try:
        yield
        # Ordinary scroll saves are debounced for 600 ms. Include this interval so a
        # delayed write caused by opening/closing a dialog cannot pass the check.
        book.page.wait_for_timeout(750)
        assert not writes
        assert book.progress() == before
        assert local_position(book) == local
        expect(book.page.locator("#paper h1")).to_have_text(before["name"])
    finally:
        book.page.remove_listener("request", record)


def marked(book, index, paragraph, quote):
    page = book.page
    expect(page.locator("#paper h1")).to_have_text(book.sections[index - 1][0])
    mark = page.locator("#paper .body > p").nth(paragraph).locator("mark")
    expect(mark).to_have_text(quote)
    expect(mark).to_be_in_viewport()
    assert book.progress()["chapter_url"] == book.chapters[index - 1]["url"]
    return mark


def original_reference(book):
    book.enter(1)
    dialog = references(book.page)
    anchor, result = copy_reference(book, dialog, 1)
    assert result["quote"] == QUOTE
    assert (anchor["url"], anchor.get("start", 0)) == (book.chapters[0]["url"], 0)
    button(dialog, "关闭").click()
    return result["reference"]


def log_position(book, index):
    book.enter(index)
    paragraph = book.page.locator("#paper .body > p").nth(18)
    scroll_and_save(book, paragraph,
                    "p => p.scrollIntoView({block:'center', behavior:'instant'})")


def assert_resume_after_leaving(book):
    before = book.progress()
    paragraph = book.page.locator("#paper .body > p").nth(18)
    position = paragraph.evaluate("""p => ({
        top:p.getBoundingClientRect().top, lineHeight:parseFloat(getComputedStyle(p).lineHeight)})""")
    # A real navigation fires visibilitychange/pagehide, including the reader's beacon.
    book.page.goto(book.base + "/library")
    keys = ("chapter_url", "name", "idx", "pct")
    saved = {k: before[k] for k in keys}
    assert {k: local_position(book)[k] for k in keys} == saved
    assert {k: book.progress()[k] for k in keys} == saved
    book.enter()
    expect(book.page.locator("#paper h1")).to_have_text(before["name"])
    # The reader includes the bottom dock clearance in its percentage range.
    # Verify the actual saved text remains within a rendered line as well as
    # checking the displayed progress; a paper-height ratio is a different metric.
    actual = book.page.locator("#paper .body > p").nth(18).bounding_box()["y"]
    assert abs(actual - position["top"]) <= position["lineHeight"]
    reveal_reader_tools(book.page)
    expect(book.page.get_by_role("slider", name="章内进度")).to_have_value(str(before["pct"]))


def test_real_clipboard_reflow_and_reordered_exact_jump(shelf, tmp_path):
    book = shelf(ORIGINAL)
    page = book.page
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=book.base)
    book.enter(1)
    paragraph = page.locator("#paper .body > p").nth(2)
    reveal_reader_tools(page)
    # Put the middle of a long paragraph under the top bar. Measure the first
    # visible glyph independently, counting astral compass symbols once.
    scroll_and_save(book, paragraph, """p => {
        const r = new Range(); r.setStart(p.firstChild, 1800); r.collapse(true);
        window.scrollBy({top:r.getBoundingClientRect().top - 65, behavior:'instant'});
    }""")
    visible = paragraph.evaluate("""p => {
        const bar = document.querySelector('.topbar');
        const edge = getComputedStyle(bar).position === 'sticky' ? bar.getBoundingClientRect().bottom : 0;
        const r = new Range(); let units = 0, points = 0;
        for (const glyph of p.textContent) {
            r.setStart(p.firstChild, units); r.setEnd(p.firstChild, units + glyph.length);
            if (r.getBoundingClientRect().bottom > edge) return points;
            units += glyph.length; points++;
        }
    }""")
    assert visible > 100 and "🧭" in LONG[:visible]
    page.evaluate("navigator.clipboard.writeText('测绘剪贴板校验')")
    with unchanged(book):
        dialog = references(page)
        expect(dialog.get_by_role("combobox", name="引用段落")).to_have_value("2")
        expect(dialog.get_by_role("spinbutton", name="起始字符")).to_have_value(str(visible + 1))
        anchor, result = copy_reference(book, dialog)
        assert anchor["start"] == visible
        assert result["title"] == SURVEY and LONG[visible:].startswith(result["quote"])
        reference = result["reference"]
        page.wait_for_function("async ref => await navigator.clipboard.readText() === ref", arg=reference)
        button(dialog, "关闭").click()

    book.enter(2)
    font = page.locator("#paper .body")
    original_size = font.evaluate("p => getComputedStyle(p).fontSize")
    reveal_reader_tools(page)
    button(page, "阅读设置").click()
    button(page, "A+").click()
    page.keyboard.press("Escape")
    assert font.evaluate("p => getComputedStyle(p).fontSize") != original_size
    # Change the *stored* TOC while the reader still holds the original ordering.
    path = book.directory / "_state.json"
    state = json.loads(path.read_bytes())
    state["chapters"] = [book.chapters[2], book.chapters[1], book.chapters[0]]
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    dialog = references(page)
    paste = field(dialog, "粘贴段落引用")
    paste.press("ControlOrMeta+v")
    expect(paste).to_have_value(reference)
    with book.saved(SURVEY):
        response = resolve(book, button(dialog, "打开段落引用"), reference)
    payload = response.json()
    assert response.ok and payload["mode"] == "exact" and not payload["next"]
    assert payload["quote"] == result["quote"]
    assert len(payload["items"]) == 1 and payload["items"][0]["start"] == visible
    expect(dialog).to_be_hidden()
    mark = marked(book, 1, 2, result["quote"])
    assert mark.evaluate("""m => {
        const r = new Range(); r.selectNodeContents(m.parentElement); r.setEndBefore(m);
        return [...r.toString()].length;
    }""") == visible
    expect(page.locator("#chapter-list .current")).to_contain_text(SURVEY)
    assert book.progress()["idx"] == 3
    page.screenshot(path=tmp_path / "reference-exact.png")


def test_clipboard_denied_manual_copy_and_paste(shelf, tmp_path):
    book = shelf(ORIGINAL)
    page = book.page
    page.set_viewport_size({"width": 390, "height": 740})
    book.enter(1)
    # Deny Chrome's Clipboard API without replacing navigator.clipboard or its methods.
    page.context.grant_permissions([], origin=book.base)
    assert page.evaluate("async () => (await navigator.permissions.query({name:'clipboard-write'})).state") == "denied"
    with unchanged(book):
        dialog = references(page)
        _, result = copy_reference(book, dialog, 1)
        status = dialog.get_by_role("status")
        expect(status).to_contain_text(re.compile("手动|手工"))
        output = field(dialog, "已生成的段落引用")
        assert output.evaluate("el => el.readOnly")
        expect(output).to_be_focused()
        status.scroll_into_view_if_needed()
        dialog.screenshot(path=tmp_path / "reference-manual-copy.png")
        output.press("ControlOrMeta+a")
        output.press("ControlOrMeta+c")
        paste = field(dialog, "粘贴段落引用")
        paste.press("ControlOrMeta+v")
        expect(paste).to_have_value(result["reference"])
    response = resolve(book, button(dialog, "打开段落引用"), result["reference"])
    assert response.ok and response.json()["mode"] == "exact"
    expect(dialog).to_be_hidden()
    marked(book, 1, 1, QUOTE)


def candidates(dialog):
    return dialog.get_by_role("list", name="引用候选位置").get_by_role("listitem")


@contextmanager
def only_resolve_request(book):
    requests = []
    intervals = []

    def record(request):
        if request.resource_type in ("xhr", "fetch"):
            if request.method == "POST" and request.url == book.base + "/api/reading-stats/intervals":
                intervals.append(request.post_data_json)
            else:
                requests.append((request.method, request.url))

    book.page.on("request", record)
    try:
        yield
        assert requests == [("POST", book.api + "/references/resolve")]
        # Opening a dialog ends the preceding foreground interval. That independent
        # write may finish here and must contain no chapter, quotation or reference.
        for batch in intervals:
            assert set(batch) == {"intervals"} and batch["intervals"]
            assert all(set(row) == {"id", "kind", "start_ms", "end_ms"} and row["kind"] == "novel"
                       for row in batch["intervals"])
    finally:
        book.page.remove_listener("request", record)


def original_quote(dialog):
    figure = dialog.get_by_role("figure", name="原引用")
    expect(figure.get_by_text("原引用", exact=True)).to_be_visible()
    excerpt = figure.locator("blockquote")
    expect(excerpt).to_be_visible()
    expect(excerpt).to_have_text(QUOTE)
    expect(excerpt.locator("em")).to_have_count(0)


def other_edition(book, dialog, reference):
    with only_resolve_request(book):
        challenge = open_reference(book, dialog, reference)
        assert challenge.status == 409 and challenge.json()["code"] == "other_edition"
        assert challenge.json()["quote"] == QUOTE
        original_quote(dialog)
    expect(button(dialog, "确认在此版本查找")).to_be_visible()
    expect(candidates(dialog)).to_have_count(0)


def test_edition_confirmation_cancel_and_paginated_context(shelf, tmp_path):
    original = shelf(ORIGINAL)
    reference = original_reference(original)
    west, east = "第121章 西岸复测", "第122章 东岸复测"
    # One empty scan window, followed by enough real matching paragraphs to fill two pages.
    empty = [(f"第{i}章 岩样标本{i:03d}", ["填写岩样编号。"]) for i in range(2, 121)]
    entries = [(title, [f"🧭测点{i:02d}北桩。{QUOTE}复核线{i:02d}。" for i in ids] + LOG_LINES[:25])
               for title, ids in [(west, range(19)), (east, range(19, 38))]]
    edition = shelf([(LOG, LOG_LINES), *empty, *entries])
    assert edition.key != original.key
    edition.cache(10).unlink()  # An uncached chapter must never prompt a source download.
    page = edition.page
    page.clock.install()
    log_position(edition, 1)
    requests = []
    page.on("request", lambda r: requests.append(r.post_data_json)
            if r.url == edition.api + "/references/resolve" else None)
    with unchanged(edition):
        dialog = references(page)
        other_edition(edition, dialog, reference)
        button(dialog, "确认在此版本查找").scroll_into_view_if_needed()
        dialog.screenshot(path=tmp_path / "reference-other-edition.png")
        button(dialog, "取消").click()
        expect(button(dialog, "确认在此版本查找")).to_be_hidden()
        expect(dialog.get_by_role("figure", name="原引用")).to_be_hidden()
        expect(field(dialog, "粘贴段落引用")).to_be_focused()
        assert len(requests) == 1
        other_edition(edition, dialog, reference)
        result = resolve(edition, button(dialog, "确认在此版本查找"), reference, confirmed=True)
        assert result.ok
        payload = result.json()
        assert payload["items"] == [] and payload["next"] and payload["missing"] == 1
        more = button(dialog, "更多候选位置")
        rows = candidates(dialog)
        seen, cursors = [], []
        while True:
            assert payload["mode"] == "matches"
            seen.extend(payload["items"])
            expect(rows).to_have_count(len(seen))
            cursor = payload["next"]
            if not cursor:
                break
            assert cursor not in cursors
            cursors.append(cursor)
            response = resolve(edition, more, reference, confirmed=True, cursor=cursor)
            assert response.ok, response.text()
            payload = response.json()
        assert len(cursors) >= 2 and len(seen) == 38
        expect(more).to_be_hidden()
        expected = [(title, p, i) for title, offset in ((west, 0), (east, 19))
                    for p, i in enumerate(range(offset, offset + 19))]
        for text, anchor, (title, p, i) in zip(rows.all_inner_texts(), seen, expected, strict=True):
            prefix, suffix = f"🧭测点{i:02d}北桩。", f"复核线{i:02d}。"
            assert (anchor["title"], anchor["paragraph"], anchor["quote"], anchor["start"]) == (title, p, QUOTE, len(prefix))
            assert anchor["before"].endswith(prefix) and anchor["after"].startswith(suffix)
            assert title in text and re.search(rf"第\s*{p + 1}\s*段", text)
            assert prefix + QUOTE + suffix in text
        assert len(requests) == 3 + len(cursors)
        # Let the reader's 20 s progress heartbeat fire while the last page is open.
        page.clock.fast_forward(21_000)
        chosen = rows.filter(has_text=re.compile(rf"{east}\s*·\s*第\s*18\s*段"))
        chosen.scroll_into_view_if_needed()
        dialog.screenshot(path=tmp_path / "reference-contexts.png")
    with edition.saved(east):
        button(chosen, "从这里阅读").click()
    mark = marked(edition, 122, 17, QUOTE)
    expect(mark.locator("..")).to_contain_text("🧭测点36北桩。")
    assert_resume_after_leaving(edition)


@pytest.fixture
def revised(shelf):
    book = shelf(ORIGINAL)
    reference = original_reference(book)
    log_position(book, 2)
    return book, reference


def show_revised(book, reference, lines):
    book.cache(1).write_text("\n".join(lines), encoding="utf-8")
    dialog = references(book.page)
    response = open_reference(book, dialog, reference)
    assert response.ok, response.text()
    payload = response.json()
    assert payload["mode"] == "matches" and not payload["next"]
    assert payload["quote"] == QUOTE
    rows = candidates(dialog)
    expect(rows).to_have_count(len(payload["items"]))
    return dialog, rows


@pytest.mark.parametrize("duplicate", [False, True], ids=["single-match", "two-offsets"])
def test_revised_matches_require_context_choice(revised, duplicate):
    book, reference = revised
    line = f"🧭三角点。{QUOTE}编号甲。"
    if duplicate:
        line += f"🧭另一个基准点。{QUOTE}编号乙。"
    with unchanged(book):
        dialog, rows = show_revised(book, reference, ["检查层理。", "下游样点。", line])
        expect(rows).to_have_count(2 if duplicate else 1)
        for row in rows.all():
            expect(row).to_contain_text(SURVEY)
            expect(row).to_contain_text(re.compile(r"第\s*3\s*段"))
            expect(row.locator("mark")).to_have_text(QUOTE)
        # Both occurrences are in the same paragraph. Read the text immediately
        # following each marked quote to distinguish them.
        tails = rows.locator("mark").evaluate_all("marks => marks.map(m => m.nextSibling.textContent.slice(0,4))")
        assert tails == (["编号甲。", "编号乙。"] if duplicate else ["编号甲。"])
    occurrence = button(rows.last, "从这里阅读")
    expect(occurrence).to_have_accessible_description(
        re.compile(rf"{SURVEY}.*第\s*3\s*段.*第\s*{line.rindex(QUOTE) + 1}\s*个字符.*{re.escape(QUOTE)}", re.DOTALL))
    with book.saved(SURVEY):
        occurrence.click()
    expect(dialog).to_be_hidden()
    mark = marked(book, 1, 2, QUOTE)
    assert mark.evaluate("m => m.previousSibling.textContent") == line[:line.rindex(QUOTE)]


@pytest.mark.parametrize("move_quote", [False, True], ids=["revision-only", "moved-quote"])
def test_candidate_changed_after_listing_cannot_overwrite_progress(revised, move_quote):
    book, reference = revised
    lines = ["核验底图。", f"🧭三角点。{QUOTE}编号甲。"]
    with unchanged(book):
        dialog, rows = show_revised(book, reference, lines)
        expect(rows).to_have_count(1)
        # One edit preserves the exact glyph offsets. The other leaves a valid
        # bookmark relocation elsewhere, which a paragraph reference must reject.
        updated = ["补测底图。", *lines] if move_quote else [*lines, "补记一条测线。"]
        book.cache(1).write_text("\n".join(updated), encoding="utf-8")
        with book.page.expect_response(book.api + "/locations/resolve") as checked:
            button(rows.first, "从这里阅读").click()
        assert checked.value.ok
        anchor = checked.value.request.post_data_json["anchor"]
        found = checked.value.json()["items"]
        assert len(found) == 1 and found[0]["revision"] != anchor["revision"]
        assert found[0]["paragraph"] == anchor["paragraph"] + int(move_quote)
        expect(dialog.get_by_role("status")).to_contain_text(re.compile("变|修订|过期|失效"))
    assert_resume_after_leaving(book)


def test_no_match_and_leaving_dialog_preserve_reading_position(revised, tmp_path):
    book, reference = revised
    with unchanged(book), only_resolve_request(book):
        dialog, rows = show_revised(book, reference, ["三角点坐标已撤销。"])
        expect(rows).to_have_count(0)
        expect(dialog.get_by_role("status")).to_contain_text(re.compile("未找到|没有找到|没有匹配|未匹配"))
        original_quote(dialog)
        dialog.get_by_role("figure", name="原引用").scroll_into_view_if_needed()
        dialog.screenshot(path=tmp_path / "reference-no-match.png")
    assert_resume_after_leaving(book)
