"""#126. Personal display names in the browser, using two locally authored survey logs."""

from novel_reader_controls import open_chapter_steps, reveal_reader_tools
from urllib.parse import parse_qs, urlsplit

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

BOOK = "河岸测绘交接簿"
FIRST = "第一章 苏𠮷工交班"
SECOND = "第二章 东岸复测"
SOURCE = "岚𠮷"
DISPLAY = "  东岸𠮷测长  "
# A later, longer overlap starts at 𠮷. The earlier match must win; its output is
# itself another source. Spaces in the two instrument codes are significant.
RULES = [
    ("苏", "苏组长"), ("苏𠮷工", SOURCE), ("𠮷工程师", "旁站员"),
    (SOURCE, DISPLAY), (" A.1 ", " 西标 "), (" a.1 ", "东标"),
]
LINE = "苏𠮷工程师和苏复测。尺号〈 A.1 〉〈 a.1 〉〈 AX1 〉〈A.1〉。"
ALIASED = "岚𠮷程师和苏组长复测。尺号〈 西标 〉〈东标〉〈 AX1 〉〈A.1〉。"
TRAD = "岚𠮷程師和苏组长複測。尺號〈 西标 〉〈东标〉〈 AX1 〉〈A.1〉。"
PREFIX = "🧭测线由苏复核，苏𠮷工交尺，"
SUFFIX = "记录后视读数。"
TARGET = PREFIX + SOURCE + SUFFIX
TRAD_TARGET = "🧭測線由苏组长複覈，岚𠮷交尺，" + DISPLAY + "記錄後視讀數。"
FIELD_NOTE = "两位成年测绘员在交班表上签名，按桩号分别复核尺常数。"
RAW = f"{FIRST}\n{FIELD_NOTE}\n{LINE}\n{SECOND}\n{TARGET}\n".encode()
STATIONS = [f"🧭第{i:02d}号界桩由唐𠮷复测。" for i in range(1, 32)]
OTHER = "\n".join(["第一章 西岸复测", *STATIONS, LINE]).encode()
WIDE = {"width": 1280, "height": 840}
NARROW = {"width": 390, "height": 780}


@pytest.fixture
def library(reader_browser, tmp_path, monkeypatch):
    from server import novel_api, state

    base, page = reader_browser
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))

    def import_book(title, content):
        reply = page.request.post(base + "/api/books/import", params={"filename": title + ".txt"},
                                  data=content, headers={"Content-Type": "text/plain"})
        assert reply.status == 201, reply.text()
        return reply.json()["key"]

    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.set_default_timeout(5000)
    yield base, page, import_book(BOOK, RAW), import_book("西岸尺号记录", OTHER)
    assert not errors


def button(root, name):
    return root.get_by_role("button", name=name, exact=True)


def open_editor(page):
    overlay = page.locator("#toc-overlay")
    if overlay.is_visible():
        overlay.click(position={"x": 10, "y": 10})
    reveal_reader_tools(page)
    button(page, "阅读设置").click()
    editor = page.locator("#novel-alias-editor")
    if not editor.locator("#novel-alias-source").is_visible():
        page.locator("#novel-alias-summary").click()
    expect(editor.locator("#novel-alias-source")).to_be_visible()
    return editor


def close_settings(page):
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog", name="阅读设置")).to_be_hidden()


def add(editor, rules):
    rows = editor.locator("#novel-alias-list > li")
    existing = rows.count()
    for count, (source, display) in enumerate(rules, existing + 1):
        editor.locator("#novel-alias-source").fill(source)
        editor.locator("#novel-alias-display").fill(display)
        editor.locator("#novel-alias-save").click()
        expect(rows).to_have_count(count)


def last_line(page, text):
    # Playwright text matching collapses whitespace. This checks every code point.
    expect(page.locator("#paper .body > p").last).to_have_js_property("textContent", text)


def download(page, link):
    with page.expect_download() as ready:
        link.press("Enter")
    assert ready.value.suggested_filename.endswith(".txt")
    return ready.value.path().read_bytes()


def reader(page, base, key):
    page.goto(f"{base}/reader/{key}")
    expect(page.locator("#paper .body > p").first).to_be_visible()


@pytest.mark.parametrize("viewport", [NARROW, WIDE], ids=["narrow", "wide"])
def test_literal_display_with_han_and_original_files(library, viewport, tmp_path):
    base, page, key, _ = library
    page.set_viewport_size(viewport)
    detail = f"{base}/novel_detail?key={key}"
    page.goto(detail)
    page.locator("#read-btn").click()
    expect(page).to_have_url(f"{base}/reader/{key}")
    expect(page).to_have_title(FIRST + " · " + BOOK)
    last_line(page, LINE)
    reveal_reader_tools(page)
    export = page.get_by_text("下载全文", exact=True)
    original_export = download(page, export)
    assert all(line in original_export.decode("utf-8-sig") for line in (LINE, TARGET))

    editor = open_editor(page)
    add(editor, RULES)
    close_settings(page)
    last_line(page, ALIASED)
    reveal_reader_tools(page)
    button(page, "阅读设置").click()
    page.get_by_role("combobox", name="阅读字形").select_option("s2t")
    last_line(page, TRAD)
    page.screenshot(path=tmp_path / "alias-editor.png", animations="disabled")
    close_settings(page)
    open_chapter_steps(page)
    button(page, "下一章 →").click()
    last_line(page, TRAD_TARGET)
    assert download(page, export) == original_export

    page.goto(detail)
    expect(page.locator(".chap-item").first).to_contain_text(FIRST)
    page.get_by_text("更多工具", exact=True).click()
    assert download(page, page.locator("#original-file")) == RAW
    directory = tmp_path / "books" / key
    assert (directory / "original.txt").read_bytes() == RAW
    caches = [path.read_text(encoding="utf-8") for path in directory.glob("*.cache")]
    assert len(caches) == 2
    assert {s.strip() for s in caches} == {FIELD_NOTE + "\n" + LINE, TARGET}


def test_reopening_retains_per_book_and_per_rule_choices(library, tmp_path):
    base, other_client, key, other = library
    browser_type = other_client.context.browser.browser_type

    def profile():
        channel = "chrome" if browser_type.name == "chromium" else None
        context = browser_type.launch_persistent_context(tmp_path / "profile", channel=channel, viewport=NARROW)
        context.route("**/*", lambda route: route.continue_()
                      if route.request.url.startswith(base + "/") else route.abort())
        context.set_default_timeout(5000)
        return context

    with profile() as context:
        page = context.pages[0]
        reader(page, base, key)
        editor = open_editor(page)
        add(editor, RULES[:2])
        editor.locator("#novel-alias-list > li").first.locator('[data-action="enabled"]').uncheck()
        close_settings(page)
        last_line(page, LINE.replace("苏𠮷工", SOURCE))
        editor = open_editor(page)
        editor.locator("#novel-alias-enabled").uncheck()
        close_settings(page)
        last_line(page, LINE)

    with profile() as reopened:
        page = reopened.pages[0]
        reader(page, base, key)
        last_line(page, LINE)
        editor = open_editor(page)
        expect(editor.locator("#novel-alias-enabled")).not_to_be_checked()
        rows = editor.locator("#novel-alias-list > li")
        expect(rows).to_have_count(2)
        editor.locator("#novel-alias-enabled").check()
        expect(rows.first.locator('[data-action="enabled"]')).not_to_be_checked()
        close_settings(page)
        last_line(page, LINE.replace("苏𠮷工", SOURCE))

        reader(page, base, other)
        last_line(page, LINE)
        editor = open_editor(page)
        expect(editor.locator("#novel-alias-list > li")).to_have_count(0)
        add(editor, [("苏𠮷工", "西队")])
        close_settings(page)
        last_line(page, LINE.replace("苏𠮷工", "西队"))
        reader(page, base, key)
        last_line(page, LINE.replace("苏𠮷工", SOURCE))

    reader(other_client, base, key)
    last_line(other_client, LINE)
    expect(open_editor(other_client).locator("#novel-alias-list > li")).to_have_count(0)


def locations(page):
    reveal_reader_tools(page)
    toc = button(page, "目录")
    if toc.is_visible() and toc.get_attribute("aria-expanded") == "false":
        toc.click()
    button(page, "书签与正文查找").click()
    return page.get_by_role("dialog", name="书签与正文查找")


def search(page, dialog, query, base, key, *, rules=RULES, han="s2t", cursor="", click_more=False):
    if not cursor:
        dialog.get_by_role("searchbox").fill(query)
    endpoint = f"{base}/api/books/{key}/text-search"
    with page.expect_response(lambda r: r.url.split("?")[0] == endpoint) as reply:
        button(dialog, "继续查找" if cursor or click_more else "查找").click()
    response = reply.value
    assert response.ok, response.text()
    request = response.request
    if rules:
        assert request.method == "POST" and request.url == endpoint
        body = request.post_data_json
        assert (body["q"], body["cursor"], body["han"]) == (query, cursor, han)
        assert sorted((r["source"], r["display"]) for r in body["aliases"]) == sorted(rules)
        assert all(set(r) == {"source", "display"} for r in body["aliases"])
    else:
        assert request.method == "GET" and request.post_data is None
        params = {"q": [query.strip()], "cursor": [cursor]}
        if han != "original":
            params["han"] = [han]
        assert parse_qs(urlsplit(request.url).query, keep_blank_values=True) == params
    return response.json()


@pytest.mark.parametrize("viewport", [NARROW, WIDE], ids=["narrow", "wide"])
def test_display_and_source_search_jump_and_bookmark(library, viewport, tmp_path):
    base, page, key, _ = library
    page.set_viewport_size(viewport)
    reader(page, base, key)
    editor = open_editor(page)
    add(editor, RULES)
    page.get_by_role("combobox", name="阅读字形").select_option("s2t")
    close_settings(page)
    last_line(page, TRAD)
    dialog = locations(page)
    # The query begins and ends inside a longer display name. Its source anchor
    # still covers both original characters, after a non-BMP compass and two aliases.
    hit, = search(page, dialog, "岸𠮷测", base, key)["items"]
    assert (hit["index"], hit["paragraph"], hit["start"], hit["quote"]) == (2, 0, len(PREFIX), SOURCE)
    assert (hit["before"], hit["after"], hit["title"]) == (PREFIX, SUFFIX, SECOND)
    expect(dialog.locator("li mark")).to_have_text(SOURCE)
    button(dialog, "从这里阅读").click()
    expect(dialog).to_be_hidden()
    mark = page.locator("#paper mark")
    expect(mark).to_have_js_property("textContent", DISPLAY)
    expect(mark).to_be_in_viewport()
    last_line(page, TRAD_TARGET)
    page.screenshot(path=tmp_path / "alias-search-jump.png", animations="disabled")

    # This raw-only phrase crosses the end of an alias and enters a Han-converted span.
    dialog = locations(page)
    raw_hit, = search(page, dialog, SOURCE + "记", base, key)["items"]
    assert (raw_hit["quote"], raw_hit["start"]) == (SOURCE + "记", len(PREFIX))
    button(dialog, "从这里阅读").click()
    expect(mark).to_have_js_property("textContent", DISPLAY + "記")
    expect(mark).to_be_in_viewport()

    dialog = locations(page)
    items = search(page, dialog, SOURCE, base, key)["items"]
    # One raw hit; two *different* source names also display as this query.
    assert [(i["index"], i["start"], i["quote"]) for i in items] == [
        (1, 0, "苏𠮷工"), (2, PREFIX.index("苏𠮷工"), "苏𠮷工"), (2, len(PREFIX), SOURCE)]
    row = dialog.get_by_role("listitem").filter(has=page.get_by_text(SOURCE, exact=True))
    with page.expect_response(lambda r: r.url.endswith("/bookmarks") and r.request.method == "POST") as saved:
        button(row, "保存书签").click()
    assert saved.value.ok, saved.value.text()
    assert saved.value.request.post_data_json["anchor"] == hit
    expect(dialog.get_by_role("status")).to_contain_text("1 枚书签")
    stored, = page.request.get(saved.value.url).json()["items"]
    for field in ("url", "revision", "title", "paragraph", "start", "quote", "before", "after"):
        assert stored[field] == hit[field]
    expect(dialog.locator("li p").first).to_have_js_property("textContent", TARGET)
    button(dialog, "关闭").click()

    # A source search can jump to a *shorter* display replacement as well.
    dialog = locations(page)
    search(page, dialog, SOURCE, base, key)
    button(dialog.get_by_role("listitem").first, "从这里阅读").click()
    last_line(page, TRAD)
    expect(mark).to_have_text(SOURCE)
    expect(mark).to_be_in_viewport()
    editor = open_editor(page)
    editor.locator("#novel-alias-list > li").nth(3).locator('[data-action="enabled"]').uncheck()
    close_settings(page)
    dialog = locations(page)
    enabled = [r for r in RULES if r[0] != SOURCE]
    assert search(page, dialog, "岸𠮷测", base, key, rules=enabled)["items"] == []
    button(dialog, "关闭").click()
    editor = open_editor(page)
    editor.locator("#novel-alias-enabled").uncheck()
    close_settings(page)
    dialog = locations(page)
    assert search(page, dialog, "岸𠮷测", base, key, rules=[])["items"] == []
    button(dialog, "本书书签").click()
    expect(dialog.locator("li mark")).to_have_text(SOURCE)
    button(dialog, "从这里阅读").click()
    expect(mark).to_have_text("嵐𠮷")
    expect(mark).to_be_in_viewport()


def test_search_preserves_surrounding_spaces_with_active_aliases(library):
    base, page, key, _ = library
    reader(page, base, key)
    bare = "东岸𠮷测长"
    spaced = "  " + bare + "  "
    rules = [("测绘员", bare), (SOURCE, spaced)]
    add(open_editor(page), rules)
    close_settings(page)
    dialog = locations(page)

    # Without spaces, this substring appears in two different chapters.
    items = search(page, dialog, bare, base, key, rules=rules, han="original")["items"]
    assert [(i["index"], i["paragraph"], i["start"], i["quote"]) for i in items] == [
        (1, 0, FIELD_NOTE.index("测绘员"), "测绘员"), (2, 0, len(PREFIX), SOURCE)]
    expect(dialog.get_by_role("listitem")).to_have_count(2)

    # search() checks the browser's POST body against the literal query.
    hit, = search(page, dialog, spaced, base, key, rules=rules, han="original")["items"]
    assert (hit["index"], hit["paragraph"], hit["start"], hit["quote"]) == (2, 0, len(PREFIX), SOURCE)
    expect(dialog.get_by_role("listitem")).to_have_count(1)
    expect(dialog.locator("li mark")).to_have_text(SOURCE)
    button(dialog, "从这里阅读").click()
    mark = page.locator("#paper mark")
    expect(mark).to_have_js_property("textContent", spaced)
    expect(mark).to_be_in_viewport()
    last_line(page, PREFIX + spaced + SUFFIX)

    dialog = locations(page)
    requests = []
    page.on("request", lambda r: requests.append(r) if urlsplit(r.url).path.endswith("/text-search") else None)
    dialog.get_by_role("searchbox").fill("  \u3000 ")
    button(dialog, "查找").click()
    expect(dialog.get_by_role("status")).to_have_text("请输入要查找的文字")
    expect(dialog.get_by_role("listitem")).to_have_count(0)
    assert not requests
    button(dialog, "关闭").click()

    editor = open_editor(page)
    editor.locator("#novel-alias-enabled").uncheck()
    close_settings(page)
    dialog = locations(page)
    raw, = search(page, dialog, "  " + SOURCE + "  ", base, key, rules=[], han="original")["items"]
    assert (raw["index"], raw["start"], raw["quote"]) == (2, len(PREFIX), SOURCE)


def test_spaced_search_continuation_restarts_after_leading_space_edit(library):
    base, page, _, key = library
    reader(page, base, key)
    spaced, right_only = " 西桩 ", "西桩 "
    rules = [("唐𠮷", spaced), ("苏𠮷工", right_only)]
    add(open_editor(page), rules)
    close_settings(page)
    dialog = locations(page)

    def find(query, **kwargs):
        return search(page, dialog, query, base, key, rules=rules, han="original", **kwargs)

    first = find(spaced)
    assert first["next"]
    tail = find(spaced, cursor=first["next"])
    assert tail["items"] and tail["next"] is None
    stations = [(i, "唐𠮷") for i in range(len(STATIONS))]
    assert [(a["paragraph"], a["quote"]) for a in first["items"] + tail["items"]] == stations
    expect(dialog.get_by_role("listitem")).to_have_count(len(stations))

    # While more hits are available, edit only the leading space, then press
    # Continue. Its POST must start at cursor "" and replace the old result list.
    assert find(spaced)["next"]
    edited = find(right_only, click_more=True)
    assert edited["next"] and edited["items"][0]["paragraph"] == 0
    tail = find(right_only, cursor=edited["next"])
    assert tail["next"] is None
    assert [(a["paragraph"], a["quote"]) for a in edited["items"] + tail["items"]] == [
        *stations, (len(STATIONS), "苏𠮷工")]
    expect(dialog.get_by_role("listitem")).to_have_count(len(stations) + 1)


def test_default_han_search_continues_at_next_original_name(library):
    base, page, _, key = library
    reader(page, base, key)
    rules = [("唐𠮷", "标𠮷标")]
    add(open_editor(page), rules)
    close_settings(page)
    dialog = locations(page)
    first = search(page, dialog, "标", base, key, rules=rules, han="original")
    assert first["items"] and first["next"]
    second = search(page, dialog, "标", base, key, rules=rules, han="original", cursor=first["next"])
    assert second["items"] and second["next"] is None
    # Two displayed matches in the same replacement identify one physical name.
    assert [(a["paragraph"], a["start"], a["quote"]) for a in first["items"] + second["items"]] == [
        (p, line.index("唐𠮷"), "唐𠮷") for p, line in enumerate(STATIONS)]
    expect(dialog.get_by_role("listitem")).to_have_count(len(STATIONS))
    button(dialog.get_by_role("listitem").last, "从这里阅读").click()
    mark = page.locator("#paper mark")
    expect(mark).to_have_text("标𠮷标")
    expect(mark).to_be_in_viewport()
    expect(mark.locator("..")).to_have_text(STATIONS[-1].replace("唐𠮷", "标𠮷标"))


def test_editor_unicode_limits_duplicates_and_capacity(library):
    base, page, key, _ = library
    reader(page, base, key)
    editor = open_editor(page)
    source = editor.locator("#novel-alias-source")
    display = editor.locator("#novel-alias-display")
    save = editor.locator("#novel-alias-save")
    status = editor.locator("#novel-alias-status")
    rows = editor.locator("#novel-alias-list > li")
    cancel = editor.locator("#novel-alias-cancel")
    expect(cancel).to_be_hidden()
    # A legal 80-code-point name occupies 160 UTF-16 code units.
    astral = "𠮷" * 80
    add(editor, [(astral, astral)])
    rows.first.locator('[data-action="edit"]').click()
    expect(source).to_have_value(astral)
    expect(display).to_have_value(astral)
    expect(cancel).to_be_visible()
    cancel.click()
    expect(cancel).to_be_hidden()

    for invalid in ("", "\u3000 ", astral + "𠮷", "甲\t乙", "甲\n乙", "甲\u0085乙", "甲\u2028乙",
                    "甲\u2029乙", 0x00, 0x1F, 0x7F, 0xD800, 0xDFFF):
        for field, label in ((source, "原文名称"), (display, "显示名称")):
            source.fill("东站")
            display.fill("北岸")
            if isinstance(invalid, int):
                # Firefox drops NUL, US and DEL on fill. Lone surrogates also
                # need to bypass string transport. Submit the exact in-page value.
                points = [ord("甲"), invalid, ord("乙")]
                field.evaluate("""(el, points) => {
                    el.value = String.fromCodePoint(...points);
                    el.dispatchEvent(new Event('input', {bubbles: true}));
                }""", points)
            else:
                points = list(map(ord, invalid))
                field.fill(invalid)
            assert field.evaluate("el => Array.from(el.value, c => c.codePointAt(0))") == points
            save.click()
            expect(status).to_contain_text(label)
            expect(rows).to_have_count(1)

    add(editor, [(f"站号{i:02d}", f"点号{i:02d}") for i in range(1, 32)])
    # A disabled rule retains its place in the per-book limit.
    rows.first.locator('[data-action="enabled"]').uncheck()
    source.fill("第33站")
    display.fill("超额")
    save.click()
    expect(status).to_contain_text("32")
    expect(rows).to_have_count(32)

    rows.last.locator('[data-action="remove"]').click()
    expect(rows).to_have_count(31)
    source.fill(astral)
    display.fill("不同的显示名")
    save.click()
    expect(status).to_contain_text("已有")
    expect(rows).to_have_count(31)
    add(editor, [("第33站", "新点")])
