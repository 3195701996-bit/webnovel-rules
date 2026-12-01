"""#056. Real Chrome reading an original, locally imported survey notebook."""
from novel_reader_controls import open_chapter_steps, reveal_reader_tools
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw

expect = pytest.importorskip("playwright.sync_api").expect


@dataclass(frozen=True)
class Display:
    chapter: str
    chart: str
    station: str
    note: str
    target: str


# Independent expected text. The station plate contains both spellings of a rare
# character. The OCR target deliberately puts two different readings of 发 together.
ORIGINAL = Display("東岸测線", "西岸图幅", "🧭测站㓆𠗣，北岸转點①。",
                   "①测站讀數取三次中位值。", "头发发展")
SIMPLE = Display("东岸测线", "西岸图幅", "🧭测站㓆㓆，北岸转点①。",
                 "①测站读数取三次中位值。", "头发发展")
TRAD = Display("東岸測線", "西岸圖幅", "🧭測站𠗣𠗣，北岸轉點①。",
               "①測站讀數取三次中位值。", "頭髮發展")
OPTIONS = ["原文", "简体", "繁體"]
BOOK = "河岸航测标靶记录"
LONG = "".join(f"{n:03d}号桩㓆𠗣，测线取北。 " for n in range(540)).strip()


def survey_epub():
    """Draw a crosshair and archive it with two authored field notes."""
    png = BytesIO()
    plate = Image.new("RGB", (48, 32), "white")
    draw = ImageDraw.Draw(plate)
    draw.line((0, 16, 47, 16), fill="black")
    draw.line((24, 0, 24, 31), fill="black")
    plate.save(png, format="PNG")
    data = BytesIO()
    with ZipFile(data, "w") as book:
        book.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="survey.opf"/></rootfiles></container>')
        book.writestr("survey.opf", f"""<package><metadata><title>{BOOK}</title></metadata>
          <manifest><item id="a" href="bank.xhtml" media-type="application/xhtml+xml"/>
          <item id="b" href="chart.xhtml" media-type="application/xhtml+xml"/>
          <item id="pic" href="cross.png" media-type="image/png"/></manifest>
          <spine><itemref idref="a"/><itemref idref="b"/></spine></package>""")
        book.writestr("cross.png", png.getvalue())
        book.writestr("bank.xhtml", f"""<html><body><h1>{ORIGINAL.chapter}</h1>
          <p>{ORIGINAL.station}</p><p>{LONG}</p></body></html>""")
        book.writestr("chart.xhtml", f"""<html xmlns:epub="http://www.idpf.org/2007/ops"><body>
          <h1>{ORIGINAL.chart}</h1><p>{ORIGINAL.station} OCR「{ORIGINAL.target}」。</p>
          <p>〔插图 1〕</p><img src="cross.png" alt="十字靶"/>
          <aside epub:type="footnote"><p>{ORIGINAL.note}</p></aside></body></html>""")
    return data.getvalue()


@pytest.fixture
def survey(reader_browser, tmp_path, monkeypatch):
    from server import novel_api, state

    base, page = reader_browser
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    reply = page.request.post(base + "/api/books/import", params={"filename": BOOK + ".epub"},
                              data=survey_epub(), headers={"Content-Type": "application/epub+zip"})
    assert reply.status == 201, reply.text()
    key = reply.json()["key"]
    errors, dictionaries = [], []

    def observe(request):
        if "/api/reader/han/" in request.url:
            dictionaries.append((request.method, request.url, request.post_data))

    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", observe)
    page.set_default_timeout(5000)
    yield page, f"{base}/reader/{key}", dictionaries
    assert not errors
    allowed = {("GET", f"{base}/api/reader/han/{mode}.tsv", None) for mode in ("s2t", "t2s")}
    assert set(dictionaries) <= allowed


def button(root, name):
    return root.get_by_role("button", name=name, exact=True)


def settings(page):
    reveal_reader_tools(page)
    button(page, "阅读设置").click()
    dialog = page.get_by_role("dialog", name="阅读设置")
    expect(dialog.get_by_role("combobox", name="阅读字形")).to_be_focused()
    return dialog


def close_settings(page):
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog", name="阅读设置")).to_be_hidden()
    expect(button(page, "阅读设置")).to_be_focused()


def choose(page, label):
    picker = settings(page).get_by_role("combobox", name="阅读字形")
    picker.select_option(label=label)
    close_settings(page)


def chapter(page, title):
    expect(page.locator("#paper h1")).to_have_text(title)


def assert_picture(root):
    picture = root.get_by_role("img", name="十字靶")
    picture.scroll_into_view_if_needed()
    assert picture.evaluate("async image => { await image.decode(); return image.naturalWidth; }") == 48
    return picture.get_attribute("src")


def download_text(page):
    reveal_reader_tools(page)
    with page.expect_download() as download:
        page.get_by_text("下载全文", exact=True).click()
    assert download.value.suggested_filename.endswith(".txt")
    return download.value.path().read_bytes()


def test_unmounted_chapter_is_found_by_displayed_and_original_title(reader_browser):
    base, page = reader_browser
    notes = [f"第{i}章 测站观测\n第{i}号观测记录。\n" for i in range(1, 204)]
    notes.append("第204章 地质测绘\n复核南岸采样记录。\n")
    saved = page.request.post(base + "/api/books/import", params={"filename": "南岸测绘记录.txt"},
                              data="".join(notes).encode(), headers={"Content-Type": "text/plain"})
    assert saved.status == 201, saved.text()
    page.goto(f"{base}/reader/{saved.json()['key']}?ch=1")
    rows = page.locator("#chapter-list .ch")
    expect(rows).to_have_count(200)
    expect(page.locator("#toc-chapter-204")).to_have_count(0)
    choose(page, "繁體")
    query = page.locator("#toc-search")
    for text in ("地質測繪", "地质测绘"):
        query.fill(text)
        expect(rows).to_have_count(1)
        expect(rows).to_have_id("toc-chapter-204")
        expect(rows).to_contain_text("地質測繪")
    rows.click()
    expect(page.locator("#paper .body")).to_contain_text("南岸採樣記錄")


def test_display_toc_preview_image_footnote_and_plain_text(survey):
    page, reader, dictionaries = survey
    page.goto(reader + "?ch=2")
    chapter(page, ORIGINAL.chart)
    expect(page).to_have_title(ORIGINAL.chart + " · " + BOOK)
    paper = page.locator("#paper")
    source = assert_picture(paper)
    first = paper.locator(".body > p").first
    expect(first).to_have_text(ORIGINAL.station + " OCR「头发发展」。")
    assert not dictionaries

    original = download_text(page)
    exported_text = original.decode("utf-8-sig")
    for excerpt in (ORIGINAL.station, LONG, ORIGINAL.target, ORIGINAL.note):
        assert excerpt in exported_text
    chapter_reads = []
    page.on("request", lambda request: chapter_reads.append(request.url)
            if "/chapter/" in request.url else None)
    for label, view in [("简体", SIMPLE), ("繁體", TRAD), ("原文", ORIGINAL)]:
        choose(page, label)
        chapter(page, view.chart)
        expect(first).to_have_text(view.station + " OCR「" + view.target + "」。")
        expect(paper.locator(".body > p").last).to_have_text(view.note)
        # The literal marker-like paragraph and the imported image occupy different rows.
        expect(paper.locator(".body > p").nth(1)).to_have_text("〔插圖 1〕" if view == TRAD else "〔插图 1〕")
        assert assert_picture(paper) == source
        toc = page.get_by_role("group", name="章节目录")
        expect(toc.get_by_role("link").first).to_contain_text(view.chapter)
        if view == TRAD:
            page.get_by_label("临时翻阅已下载章节").check()
            toc.get_by_role("link").last.click()
            preview = page.get_by_role("dialog", name=view.chart)
            expect(preview).to_contain_text(view.station + " OCR「頭髮發展」。")
            expect(preview).to_contain_text(view.note)
            assert assert_picture(preview) == source
            button(preview, "回到原处").click()
        if view != ORIGINAL:
            assert download_text(page) == original
    assert not chapter_reads
    assert [url.rsplit("/", 1)[1] for _, url, _ in dictionaries] == ["t2s.tsv", "s2t.tsv"]


def search(page, query, mode=None):
    button(page, "书签与正文查找").click()
    dialog = page.get_by_role("dialog", name="书签与正文查找")
    dialog.get_by_role("searchbox").fill(query)
    with page.expect_response(lambda r: urlsplit(r.url).path.endswith("/text-search")) as response:
        button(dialog, "查找").click()
    assert response.value.ok, response.value.text()
    params = parse_qs(urlsplit(response.value.url).query, keep_blank_values=True)
    assert params["q"] == [query]
    assert params.get("han") == ([mode] if mode else None)
    return dialog


def check_mark(page, view):
    chapter(page, view.chart)
    mark = page.locator("#paper mark")
    expect(mark).to_have_text(view.target[1:3])
    expect(mark).to_be_in_viewport()
    assert mark.evaluate("m => m.previousSibling.textContent") == view.station + " OCR「" + view.target[0]
    assert mark.evaluate("m => m.nextSibling.textContent") == "展」。"


@pytest.mark.parametrize(("label", "view", "query", "mode"), [
    ("原文", ORIGINAL, "发发", None),
    ("简体", SIMPLE, "发发", "t2s"),
    ("繁體", TRAD, "发发", "s2t"),
    ("繁體", TRAD, "髮發", "s2t"),
], ids=["original", "simplified", "traditional-source-query", "traditional-display-query"])
def test_bookmark_uses_original_code_points_and_contextual_mark(survey, label, view, query, mode):
    page, reader, _ = survey
    page.goto(reader + "?ch=1")
    chapter(page, ORIGINAL.chapter)
    choose(page, label)
    chapter(page, view.chapter)
    dialog = search(page, query, mode)
    expect(dialog.locator("li mark")).to_have_text("发发")
    with page.expect_response(lambda r: r.url.endswith("/bookmarks") and r.request.method == "POST") as saved:
        button(dialog, "保存书签").click()
    anchor = saved.value.request.post_data_json["anchor"]
    assert saved.value.ok and anchor["quote"] == "发发"
    assert anchor["start"] == len(ORIGINAL.station + " OCR「头")
    expect(dialog.get_by_role("status")).to_contain_text("1 枚书签")
    bookmarks = page.request.get(saved.value.url)
    assert bookmarks.ok
    stored, = bookmarks.json()["items"]
    assert (stored["quote"], stored["start"], stored["url"]) == ("发发", anchor["start"], anchor["url"])
    button(dialog, "关闭").click()

    dialog = search(page, query, mode)
    button(dialog, "从这里阅读").click()
    check_mark(page, view)
    reveal_reader_tools(page)
    button(page, "← 上一章").click()
    chapter(page, view.chapter)
    button(page, "书签与正文查找").click()
    expect(dialog.locator("li mark")).to_have_text("发发")
    button(dialog, "从这里阅读").click()
    check_mark(page, view)


@pytest.fixture
def chrome_profile(survey, tmp_path):
    page, reader, _ = survey
    base = reader.split("/reader/")[0]
    browser_type = page.context.browser.browser_type

    @contextmanager
    def launch():
        channel = "chrome" if browser_type.name == "chromium" else None
        with browser_type.launch_persistent_context(tmp_path / "profile", channel=channel) as context:
            context.route("**/*", lambda route: route.continue_()
                          if route.request.url.startswith(base + "/") else route.abort())
            tab = context.pages[0]
            errors = []
            tab.set_default_timeout(5000)
            tab.on("pageerror", lambda exc: errors.append(str(exc)))
            yield tab
            assert not errors

    return launch


@pytest.mark.parametrize(("label", "view"), [("简体", SIMPLE), ("繁體", TRAD)])
def test_cold_start_restores_only_this_chrome_profile(survey, chrome_profile, label, view):
    page, reader, _ = survey
    with chrome_profile() as first:
        first.goto(reader + "?ch=1")
        chapter(first, ORIGINAL.chapter)
        choose(first, label)
        expect(first.locator("#paper .body > p").first).to_have_text(view.station)

    # Launch another Chrome process on the same profile. No localStorage injection.
    with chrome_profile() as reopened:
        reopened.goto(reader)
        expect(reopened.locator("#paper .body > p").first).to_have_text(view.station)
        picker = settings(reopened).get_by_role("combobox", name="阅读字形")
        expect(picker.locator("option:checked")).to_have_text(label)
    page.goto(reader)
    expect(page.locator("#paper .body > p").first).to_have_text(ORIGINAL.station)
    expect(settings(page).get_by_role("combobox", name="阅读字形").locator("option:checked")).to_have_text("原文")


def glyph_point(passage, address):
    """Measure a code point in the rendered paragraph, independently of reader layout helpers."""
    return passage.evaluate("""(p, address) => {
      const chars = Array.from(p.textContent);
      const offset = chars.slice(0, address).join('').length;
      const range = new Range();
      range.setStart(p.firstChild, offset);
      range.setEnd(p.firstChild, offset + chars[address].length);
      const rect = range.getBoundingClientRect();
      const flow = p.closest('.reader-flow').getBoundingClientRect();
      return {x: rect.x + rect.width / 2, y: rect.y + rect.height / 2,
        top: flow.top, bottom: flow.bottom, left: flow.left, right: flow.right,
        count: chars.length, units: p.textContent.length};
    }""", address)


def scroll_to_station(page, passage):
    address = LONG.index("272号")
    dy = glyph_point(passage, address)["y"] - 110
    page.evaluate("dy => window.scrollBy({top: dy, behavior:'instant'})", dy)
    return address


@pytest.fixture
def delayed_cold_start(survey, chrome_profile):
    _, reader, _ = survey
    with chrome_profile() as first:
        first.goto(reader + "?ch=1")
        chapter(first, ORIGINAL.chapter)
        choose(first, "繁體")
        expect(first.locator("#paper .body > p").first).to_have_text(TRAD.station)

    @contextmanager
    def open_reader():
        with chrome_profile() as page:
            held = []
            page.route("**/api/reader/han/s2t.tsv", lambda route: held.append(route))
            with page.expect_request("**/api/reader/han/s2t.tsv"):
                page.goto(reader, wait_until="domcontentloaded")
            chapter(page, ORIGINAL.chapter)
            expect(page.locator("#paper .body > p").first).to_have_text(ORIGINAL.station)
            assert len(held) == 1
            yield page, held[0]

    return open_reader


def test_cold_start_allows_original_while_saved_traditional_table_is_pending(survey, chrome_profile, delayed_cold_start):
    _, reader, _ = survey
    with delayed_cold_start() as (page, route):
        # Normal navigation works before the dictionary response has even started.
        open_chapter_steps(page)
        button(page, "下一章 →").click()
        first_line = page.locator("#paper .body > p").first
        expect(first_line).to_have_text(ORIGINAL.station + " OCR「头发发展」。")
        picker = settings(page).get_by_role("combobox", name="阅读字形")
        expect(picker.locator("option:checked")).to_have_text("繁體")
        picker.select_option(label="原文")
        close_settings(page)
        with page.expect_event("requestfinished", predicate=lambda r: r.url.endswith("/s2t.tsv")):
            route.continue_()
        # A subsequent search exercises the effective mode after the stale response.
        result = search(page, "发发")
        expect(result.locator("li mark")).to_have_text("发发")
        button(result, "关闭").click()
        expect(first_line).to_have_text(ORIGINAL.station + " OCR「头发发展」。")
        picker = settings(page).get_by_role("combobox", name="阅读字形")
        expect(picker.locator("option:checked")).to_have_text("原文")

    with chrome_profile() as final:
        requests = []
        final.on("request", lambda req: requests.append(req.url) if "/api/reader/han/" in req.url else None)
        final.goto(reader)
        expect(final.locator("#paper .body > p").first).to_have_text(ORIGINAL.station + " OCR「头发发展」。")
        assert not requests


def test_late_cold_start_conversion_preserves_new_reading_position(delayed_cold_start):
    with delayed_cold_start() as (page, route):
        page.set_viewport_size({"width": 320, "height": 640})
        passage = page.locator("#paper .body > p").nth(1)
        address = scroll_to_station(page, passage)
        assert abs(glyph_point(passage, address)["y"] - 110) < 2
        route.continue_()
        expect(page.locator("#paper .body > p").first).to_have_text(TRAD.station)
        assert abs(glyph_point(passage, address)["y"] - 110) <= 40


def test_failed_dictionary_retries_in_settings(survey):
    page, reader, dictionaries = survey
    page.goto(reader + "?ch=1")
    chapter(page, ORIGINAL.chapter)
    assert not dictionaries
    page.route("**/api/reader/han/s2t.tsv", lambda route: route.fulfill(status=503), times=1)
    dialog = settings(page)
    dialog.get_by_role("combobox", name="阅读字形").select_option(label="繁體")
    retry = button(dialog, "重试")
    expect(retry).to_be_visible()
    expect(page.locator("#paper .body > p").first).to_have_text(ORIGINAL.station)
    close_settings(page)
    result = search(page, "发发")
    expect(result.locator("li mark")).to_have_text("发发")
    button(result, "关闭").click()
    settings(page)
    retry.click()
    expect(page.locator("#paper .body > p").first).to_have_text(TRAD.station)
    expect(retry).to_be_hidden()
    assert [url.rsplit("/", 1)[1] for _, url, _ in dictionaries] == ["s2t.tsv", "s2t.tsv"]


@pytest.mark.parametrize("layout", ["scroll", "paged"])
def test_narrow_screen_preserves_passage_through_both_conversions(survey, layout, tmp_path):
    page, reader, _ = survey
    width, height = 320, 640
    page.set_viewport_size({"width": width, "height": height})
    page.goto(reader + "?ch=1")
    chapter(page, ORIGINAL.chapter)
    passage = page.locator("#paper .body > p").nth(1)
    expect(passage).to_have_text(LONG)
    if layout == "paged":
        settings(page).get_by_label("阅读方式").select_option("paged")
        close_settings(page)
        turns = page.get_by_role("navigation", name="屏幕翻页")
        for _ in range(14):
            button(turns, "下一屏").click()
        # Read the code-point address of an actual glyph near the top of this CSS column.
        address = passage.evaluate("""p => {
          const flow = p.closest('.reader-flow').getBoundingClientRect();
          const caret = document.caretRangeFromPoint(flow.left + 20, flow.top + 45);
          if (caret.startContainer !== p.firstChild) throw Error('Expected the survey paragraph');
          return Array.from(p.textContent.slice(0, caret.startOffset)).length;
        }""")
    else:
        address = scroll_to_station(page, passage)
    assert address > 1000

    for label, view in [("繁體", TRAD), ("简体", SIMPLE), ("原文", ORIGINAL)]:
        dialog = settings(page)
        picker = dialog.get_by_role("combobox", name="阅读字形")
        expect(picker.get_by_role("option")).to_have_text(OPTIONS)
        # Click the native control with normal actionability checks at 320px.
        # A forced click or select_option alone could mask an overlay or a clipped control.
        picker.click()
        picker.select_option(label=label)
        expect(picker.locator("option:checked")).to_have_text(label)
        chapter(page, view.chapter)
        if label == "繁體":
            page.screenshot(path=tmp_path / ("han-settings-" + layout + ".png"))
        box = picker.bounding_box()
        assert 0 <= box["x"] and box["x"] + box["width"] <= width + 1
        assert 0 <= box["y"] and box["y"] + box["height"] <= height + 1
        close_settings(page)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        # Recompute the DOM range from the same Unicode address in the current
        # text. Reusing the source UTF-16 offset would select a different survey station.
        point = glyph_point(passage, address)
        assert point["count"] == len(LONG)
        original_units = len(LONG.encode("utf-16-le")) // 2
        delta = {"繁體": LONG.count("㓆"), "简体": -LONG.count("𠗣"), "原文": 0}[label]
        assert point["units"] == original_units + delta
        assert point["left"] <= point["x"] <= point["right"]
        if layout == "paged":
            assert point["top"] <= point["y"] <= point["bottom"]
        else:
            assert abs(point["y"] - 110) <= 40


def test_late_dictionary_respects_new_chapter_and_new_selection(survey):
    page, reader, _ = survey
    page.goto(reader + "?ch=1")
    chapter(page, ORIGINAL.chapter)
    held = []
    page.route("**/api/reader/han/s2t.tsv", lambda route: held.append(route))
    with page.expect_request("**/api/reader/han/s2t.tsv"):
        choose(page, "繁體")
    # Move to another chapter and choose simplified while traditional is still in flight.
    open_chapter_steps(page)
    button(page, "下一章 →").click()
    chapter(page, ORIGINAL.chart)
    choose(page, "简体")
    first = page.locator("#paper .body > p").first
    expect(first).to_have_text(SIMPLE.station + " OCR「头发发展」。")
    assert len(held) == 1
    with page.expect_event("requestfinished", predicate=lambda r: r.url.endswith("/s2t.tsv")):
        held[0].continue_()
    result = search(page, "发发", "t2s")
    expect(result.locator("li mark")).to_have_text("发发")
    button(result, "关闭").click()
    expect(first).to_have_text(SIMPLE.station + " OCR「头发发展」。")
    picker = settings(page).get_by_role("combobox", name="阅读字形")
    expect(picker.locator("option:checked")).to_have_text("简体")
    picker.select_option(label="繁體")
    close_settings(page)
    expect(first).to_have_text(TRAD.station + " OCR「頭髮發展」。")
    chapter(page, TRAD.chart)
