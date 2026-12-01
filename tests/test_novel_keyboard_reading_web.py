"""Real keyboard events from a novel detail page, using the local Flask library."""
import os
import re
from pathlib import Path
from urllib.parse import quote

import pytest

from test_book_transfer import libraries as libraries  # noqa: PLC0414 - shared pytest fixture

expect = pytest.importorskip("playwright.sync_api").expect
FIRST = "🧭Pier𠮷e\u0301。"
SECOND = "🌙灯塔亮起。"
LONG = "".join(f"🧭断面{i:04d}。" for i in range(500))


@pytest.fixture
def book(libraries, reader_browser):
    client, use = libraries
    use("keyboard")
    text = f"第一章 港口\n{FIRST}\n{SECOND}\n{LONG}\n第二章 归航\n🪶航线已复核。"
    response = client.post("/api/books/import?filename=键盘读本.txt", data=text.encode())
    assert response.status_code == 201
    key = quote(response.json["key"], safe="")
    base, page = reader_browser
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    yield base, page, key
    assert errors == []


def tab_to(page, selector, backward=False):
    for _ in range(100):
        if page.evaluate("s => document.activeElement?.matches(s)", selector):
            return
        page.keyboard.press("Shift+Tab" if backward else "Tab")
    pytest.fail(f"Tab did not reach {selector}, focus is {page.evaluate('document.activeElement.outerHTML')[:160]}")


def activate(page, selector, backward=False):
    tab_to(page, selector, backward)
    page.keyboard.press("Enter")


def open_reader(book, width):
    base, page, key = book
    page.set_viewport_size({"width":width, "height":740})
    page.goto(f"{base}/novel_detail?key={key}&catalog=local")
    expect(page.locator("#read-btn")).to_be_enabled()
    activate(page, "#read-btn")
    expect(page.locator("#paper h1")).to_contain_text("第一章")
    return page


def settings(page, width):
    if page.locator("body[data-novel-tools-hidden]").count():
        activate(page, "#reveal-reader-tools")
    activate(page, "#m-settings" if width < 769 else "#desktop-settings")


def choose_by_initial(page, selector, initial, value):
    tab_to(page, selector)
    # Chrome's native select supports type-ahead. Send the option's Chinese
    # initial as a trusted keyboard event, including on headless macOS.
    keys = page.context.new_cdp_session(page)
    try:
        keys.send("Input.dispatchKeyEvent", {"type":"keyDown", "key":initial, "text":initial})
        keys.send("Input.dispatchKeyEvent", {"type":"keyUp", "key":initial})
    finally:
        keys.detach()
    expect(page.locator(selector)).to_have_value(value)


def configure(page, width, paged):
    settings(page, width)
    activate(page, "#novel-alias-summary")
    tab_to(page, "#novel-alias-source")
    page.keyboard.type("Pier")
    tab_to(page, "#novel-alias-display")
    page.keyboard.type("North Station")
    activate(page, "#novel-alias-save")
    expect(page.locator("#novel-alias-count")).to_contain_text("1 / 32")
    choose_by_initial(page, "#novel-guide-mode", "段", "paragraph")
    if paged:
        choose_by_initial(page, "#reader-layout", "翻", "paged")
        expect(page.locator("#paper")).to_have_class(re.compile(r'\bpaged\b'))
    page.keyboard.press("Escape")
    expect(page.locator("#m-sheet")).to_have_attribute("aria-hidden","true")


def select_text(page):
    return page.evaluate("getSelection().toString()")


def records(book):
    base, page, key = book
    return page.request.get(f"{base}/api/books/{key}/annotations").json()["items"]


@pytest.mark.parametrize("width,paged", [(1180, False), (320, True)])
def test_forward_reverse_notes_tags_and_chapters_only_by_keyboard(book, width, paged):
    page = open_reader(book, width)
    configure(page, width, paged)
    tab_to(page, "#keyboard-reading-entry", backward=True)
    page.keyboard.press("Control+Home")
    page.keyboard.press("Enter")
    paras = page.locator("#paper .body > p")
    expect(paras.nth(0)).to_be_focused()
    expect(paras.nth(0)).to_have_text(FIRST.replace("Pier", "North Station"))
    expect(page.locator("#keyboard-reading-help")).to_be_visible()
    expect(page.locator("#keyboard-reading-caret")).to_be_visible()
    page.keyboard.press("ArrowDown")
    expect(paras.nth(1)).to_be_focused()
    expect(paras.nth(1)).to_have_class(re.compile("guide-current"))
    page.keyboard.press("Shift+ArrowUp")
    assert select_text(page).startswith("🧭North Station")
    expect(paras.nth(0)).to_be_focused()
    page.keyboard.press("Home")
    page.keyboard.press("ArrowRight")  # 🧭 is one source character
    page.keyboard.press("Shift+ArrowRight")
    assert select_text(page) == "North Station"
    page.keyboard.press("Shift+End")
    page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Shift+ArrowRight")
    expect(paras.nth(1)).to_be_focused()
    if directory := os.environ.get("WR_KEYBOARD_SCREENSHOTS"):
        page.screenshot(path=str(Path(directory) / f"selection-{width}.png"), animations="disabled")
    panel = page.locator("#novel-annotations")
    page.keyboard.press("Alt+Shift+n")
    expected = FIRST[1:] + "\n🌙"
    expect(panel.locator("blockquote")).to_have_text(expected)
    tab_to(page, '#novel-annotations [name=note]')
    page.keyboard.type("Survey note")
    page.keyboard.press("Shift+Tab")
    expect(panel.locator("[name=color]")).to_be_focused()
    choose_by_initial(page, "#novel-annotations [name=color]", "绿", "green")
    activate(page, '#novel-annotations button[type=submit]')
    expect(panel.locator('[role=status]').last).to_have_text("划线笔记已保存。")
    expect(panel.locator("li")).to_be_focused()
    page.keyboard.press("Tab")
    expect(panel.locator(".excerpt-tags summary")).to_be_focused()
    page.keyboard.press("Enter")
    tab_to(page, ".excerpt-tags input")
    page.keyboard.type("coastlog")
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    page.keyboard.press("ArrowLeft")
    page.keyboard.type("-")
    expect(panel.locator(".excerpt-tags input")).to_have_value("coast-log")
    page.keyboard.press("Enter")
    expect(panel.locator(".topic-chip")).to_have_text("coast-log")
    expect(panel.locator(".excerpt-tags input")).to_be_focused()
    if directory:
        page.screenshot(path=str(Path(directory) / f"tag-{width}.png"), animations="disabled")
    item, = records(book)
    assert (item["start"], item["end"], item["quote"], item["color"], item["note"], item["tags"]) == (
        {"paragraph":0, "offset":1}, {"paragraph":1, "offset":1}, expected, "green", "Survey note", ["coast-log"])
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    expect(paras.nth(1)).to_be_focused()

    # Reverse across the newline. Stop exactly between e and its combining accent.
    page.keyboard.press("ArrowRight")
    for _ in range(4):
        page.keyboard.press("Shift+ArrowLeft")
    expect(paras.nth(0)).to_be_focused()
    page.keyboard.press("Alt+Shift+n")
    expect(panel.locator("form blockquote")).to_have_text("\u0301。\n🌙")
    activate(page, '#novel-annotations button[type=submit]')
    expect(panel.locator("li")).to_have_count(2)
    expect(panel.locator("li:focus blockquote")).to_have_text("\u0301。\n🌙")
    activate(page, '#novel-annotations [data-close]')
    expect(paras.nth(0)).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator("#keyboard-reading-help")).to_be_hidden()
    expect(paras.nth(0)).to_be_focused()
    assert select_text(page) == ""
    assert any(i["start"] == {"paragraph":0,"offset":FIRST.index("\u0301")} for i in records(book))

    # Normal chapter controls and the ordinary notebook still work after exit.
    if width < 769:
        if page.locator("body[data-novel-tools-hidden]").count():
            activate(page, "#reveal-reader-tools")
        activate(page, "#toc-toggle")
    activate(page, '#chapter-list [data-ch-idx="2"]')
    expect(page.locator("#paper h1")).to_contain_text("第二章")
    activate(page, "#keyboard-reading-entry", backward=True)
    expect(paras.first).to_be_focused()
    page.keyboard.press("Home")
    page.keyboard.press("Shift+ArrowRight")
    page.keyboard.press("Alt+Shift+n")
    expect(panel.locator("form blockquote")).to_have_text("🪶")
    page.keyboard.press("Escape")
    expect(paras.first).to_be_focused()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("mode", ["scroll", "paged"])
def test_entry_uses_visible_character_inside_long_paragraph(book, mode):
    width = 360
    page = open_reader(book, width)
    settings(page, width)
    if mode == "paged":
        choose_by_initial(page, "#reader-layout", "翻", "paged")
    page.keyboard.press("Escape")
    tab_to(page, "#chapter-seek")
    page.keyboard.press("End")
    expect(page.locator("#reader-pages output")).to_contain_text("屏" if mode == "paged" else "100%")
    # Reverse tabbing through the header can scroll a normal document. PageDown
    # at the fixed jump link sets an actual visible reading place before entry.
    tab_to(page, "#keyboard-reading-entry", backward=True)
    if mode == "scroll":
        for _ in range(3):
            page.keyboard.press("PageDown")
        page.wait_for_function("scrollY > innerHeight")
        page.wait_for_timeout(250)
    page.keyboard.press("Enter")
    p = page.locator("#paper .body p").last
    expect(p).to_be_focused()
    offset = page.evaluate("getSelection().focusOffset")
    assert offset > 128
    expect(page.locator("#keyboard-reading-caret")).to_be_visible()
    page.keyboard.press("Shift+ArrowRight")
    excerpt = select_text(page)
    assert len(excerpt) == 1 and excerpt in LONG
    page.keyboard.press("Alt+Shift+n")
    expect(page.locator("#novel-annotations form blockquote")).to_have_text(excerpt)
    page.keyboard.press("Escape")
    page.keyboard.press("Home")
    if mode == "paged":
        initial = page.locator(".reader-flow").evaluate("f => f.scrollLeft")
        for i in range(260):
            page.keyboard.press("ArrowRight")
            if i % 8 == 0:
                caret = page.locator("#keyboard-reading-caret")
                assert caret.is_visible(), i
                assert caret.evaluate("""c => {
                  const r=c.getBoundingClientRect(), hint=document.querySelector('#keyboard-reading-help').getBoundingClientRect();
                  return (r.bottom <= hint.top || r.top >= hint.bottom || r.right <= hint.left || r.left >= hint.right) &&
                    !!document.elementFromPoint(r.x+1,r.y+r.height/2)?.closest('#paper .body > p');
                }"""), i
        assert page.locator(".reader-flow").evaluate("f => f.scrollLeft") > initial
    page.keyboard.press("End")
    expect(page.locator("#keyboard-reading-caret")).to_be_visible()
    page.keyboard.press("Shift+ArrowLeft")
    assert select_text(page) == LONG[-1]


def test_visible_guide_position_and_return_to_a_note_in_another_chapter(book):
    page = open_reader(book, 1180)
    settings(page, 1180)
    choose_by_initial(page, "#novel-guide-mode", "段", "paragraph")
    page.keyboard.press("Escape")
    activate(page, "#novel-guide button:last-of-type")
    p = page.locator("#paper .body p")
    expect(p.nth(1)).to_have_class(re.compile("guide-current"))
    tab_to(page, '.reader-side [data-keyboard-read]', backward=True)
    expect(p.nth(0)).to_be_in_viewport()
    expect(p.nth(1)).to_be_in_viewport()
    page.keyboard.press("Enter")
    expect(p.nth(1)).to_be_focused()
    page.keyboard.press("Shift+End")
    page.keyboard.press("Alt+Shift+n")
    panel = page.locator("#novel-annotations")
    expect(panel.locator("form blockquote")).to_have_text(SECOND)
    activate(page, '#novel-annotations button[type=submit]')
    expect(panel.locator("li")).to_be_focused()
    page.keyboard.press("Escape")
    expect(p.nth(1)).to_be_focused()
    page.keyboard.press("Escape")
    activate(page, '#chapter-list [data-ch-idx="2"]')
    expect(page.locator("#paper h1")).to_contain_text("第二章")
    activate(page, '.reader-side [data-keyboard-read]', backward=True)
    expect(p.first).to_be_focused()
    page.keyboard.press("Alt+Shift+n")
    choose_by_initial(page, "#novel-annotations [data-scope]", "全", "book")
    expect(panel.locator("li")).to_contain_text(SECOND)
    activate(page, "#novel-annotations .annotation-actions button:first-child")
    expect(page.locator("#paper h1")).to_contain_text("第一章")
    expect(p.nth(1)).to_be_focused()
    expect(panel).to_be_hidden()
    expect(page.locator("#keyboard-reading-help")).to_be_hidden()
    assert select_text(page) == ""
