"""Real Chrome reads a local chapter and opens the dictionary from its native selection."""

import os
from pathlib import Path

from playwright.sync_api import expect
import pytest
import test_book_transfer
from test_offline_dictionaries import API, parts

dictionary_libraries = test_book_transfer.libraries


@pytest.fixture
def reader(dictionary_libraries, reader_browser):
    client, use = dictionary_libraries
    use("word-reader")
    base, page = reader_browser
    response = client.post(
        "/api/books/import?filename=海岸记录.txt",
        data="第一章 潮间带\nBANK\nPier\n台\n潮汐\nmissingword\nBANK".encode(),
    )
    key = response.json["key"]
    page.goto(base + "/novel_detail?catalog=local&key=" + key)
    page.locator("#read-btn").click()
    expect(page.locator("#paper .body p").first).to_have_text("BANK")
    return client, page


def select_word(page, text, shortcut=False):
    page.bring_to_front()
    page.wait_for_function('document.hasFocus()')
    # Find the actual glyph, not the middle of the full-width paragraph box.
    p = page.locator("#paper .body p").filter(has_text=text).first
    p.scroll_into_view_if_needed()
    page.evaluate('document.fonts.ready')
    xy = p.evaluate("""p => { const r=document.createRange(); r.selectNodeContents(p);
         const b=r.getBoundingClientRect(); return [b.left+b.width/2,b.top+b.height/2]; }""")
    if len(text) == 1:
        # Word segmentation for a lone Han character varies across host OSes.
        # Select that actual glyph with a native drag, without assigning a Range.
        box = p.evaluate("""p => { const r=new Range(); r.selectNodeContents(p);
            const b=r.getBoundingClientRect(); return {left:b.left,right:b.right,y:b.top+b.height/2}; }""")
        page.mouse.move(box['left'] + 1, box['y'])
        page.mouse.down()
        page.mouse.move(box['right'] - 1, box['y'], steps=5)
        page.mouse.up()
    else:
        page.mouse.dblclick(*xy)
    expect(page.locator("#dictionary-selection")).to_be_visible()
    assert page.evaluate("getSelection().toString().trim()") == text
    if shortcut:
        page.keyboard.press("Alt+Shift+d")
    else:
        page.get_by_role("button", name="查词", exact=True).click()
    panel = page.get_by_role("dialog", name="离线查词")
    expect(panel).to_be_visible()
    expect(panel.get_by_label("查询文字")).to_have_value(text)
    return panel


def files_for_browser(raw):
    return [
        dict(name="海岸." + suffix, mimeType="application/octet-stream", buffer=data)
        for suffix, data in raw.items()
    ]


def snap(page, filename):
    if path := os.environ.get("WR_DICT_EVIDENCE"):
        page.screenshot(path=str(Path(path) / filename), animations="disabled")


def test_import_offline_unseen_terms_and_delete(reader):
    client, page = reader
    page.set_viewport_size({"width": 360, "height": 780})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    panel = select_word(page, "BANK")
    expect(panel.locator("[data-manage]")).to_have_attribute("open", "")
    expect(panel.locator("[data-results] li")).to_have_count(0)
    upload = panel.get_by_label("StarDict 词典文件")
    upload.set_input_files(files_for_browser(parts(compressed=True)))
    panel.get_by_role("button", name="导入词典").press("Enter")
    expect(panel.locator("[data-manage-status]")).to_contain_text("本机副本已保存")
    expect(panel.locator("[data-results] li p")).to_have_text(["河岸", "银行"])
    assert [r["name"] for r in client.get(API).json["dictionaries"]] == ["航海词典"]
    snap(page, "multi-sense.png")
    panel.get_by_role("button", name="关闭").click()
    expect(panel).not_to_be_visible()
    page.wait_for_function("getSelection().toString().trim() === 'BANK'", timeout=3000)
    # New document, same profile. The unqueried terms can only come from the persisted full copy.
    page.reload()
    expect(page.locator("#paper .body p").first).to_have_text("BANK")
    page.context.set_offline(True)
    try:
        assert not page.evaluate("""async () => { try { await fetch('/api/offline-dictionaries',{cache:'no-store'});
            return true; } catch { return false; } }""")
        panel = select_word(page, "台", shortcut=True)
        expect(panel.locator("[data-status]")).to_contain_text("离线副本")
        expect(panel.locator("[data-results] li p")).to_have_text("高而平的建筑")
        expect(panel.locator("[data-results] strong")).to_have_text("臺 · 航海词典")
        snap(page, "offline-alias-360.png")
        panel.get_by_role("button", name="关闭").click()
        panel = select_word(page, "Pier")
        expect(panel.locator("[data-results] li p")).to_have_text("码头")
        panel.get_by_role("button", name="关闭").click()
        panel = select_word(page, "missingword")
        expect(panel.locator("[data-status]")).to_have_text("此浏览器离线副本 · 未找到“missingword”")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.context.set_offline(False)
    manage = panel.locator("[data-manage]")
    if manage.get_attribute("open") is None:
        panel.get_by_text("管理离线词典", exact=True).click()
    panel.get_by_role("button", name="刷新词典列表").click()
    page.once("dialog", lambda d: d.accept())
    panel.get_by_role("button", name="删除词典").click()
    expect(panel.locator("[data-manage-status]")).to_contain_text("词典已删除")
    assert client.get(API).json["dictionaries"] == []
    page.context.set_offline(True)
    try:
        panel.get_by_label("查询文字").fill("Pier")
        panel.get_by_role("button", name="查释义").click()
        expect(panel.locator("[data-status]")).to_contain_text("没有可用的词典副本")
    finally:
        page.context.set_offline(False)
    assert not errors


def test_invalid_retry_and_dictionary_text_in_real_dom(reader):
    _, page = reader
    page.set_viewport_size({"width": 1180, "height": 780})
    panel = select_word(page, "BANK")
    restore = panel.get_by_label("StarDict 词典文件")
    raw = parts(
        [
            ("Bank", "<p>码头 &amp; 河岸</p><script>window.dictionaryMarker=1</script>"),
            ("Bank", "<b>堤岸</b><img src='https://dictionary.invalid/image'>"),
        ],
        [],
    )

    def send(data):
        restore.set_input_files(files_for_browser(data))
        panel.get_by_role("button", name="导入词典").press("Enter")

    send(dict(raw, idx=raw["idx"][:-2]))
    expect(panel.locator("[data-manage-status]")).to_contain_text("索引")
    expect(panel.locator("[data-installed] li")).to_have_count(0)
    requests = []
    page.on("request", lambda r: requests.append(r.url))
    send(raw)
    expect(panel.locator("[data-results] li p")).to_have_text(["码头 & 河岸", "堤岸"])
    assert panel.locator("[data-results] :is(img,script,iframe,a)").count() == 0
    assert page.evaluate("window.dictionaryMarker === undefined")
    assert not any("dictionary.invalid" in url for url in requests)
    panel.get_by_text("管理离线词典", exact=True).click()
    snap(page, "lookup-wide.png")
    page.keyboard.press("Escape")
    expect(panel).not_to_be_visible()
    expect(page.locator("#paper .body p").first).to_have_text("BANK")


def test_interrupted_browser_copy_is_private_until_complete_and_retryable(reader):
    _, page = reader
    panel = select_word(page, "BANK")
    # The first batch is durable, but can't be used on its own.
    raw = parts([("Bank", f"释义 {i}") for i in range(270)], [], sequence="m")
    pattern = "**/entries?offset=256"
    page.route(pattern, lambda r: r.abort())
    panel.get_by_label("StarDict 词典文件").set_input_files(files_for_browser(raw))
    panel.get_by_role("button", name="导入词典").click()
    expect(panel.locator("[data-manage-status]")).to_contain_text("本机副本未保存")
    page.context.set_offline(True)
    try:
        panel.get_by_role("button", name="查释义").click()
        expect(panel.locator("[data-status]")).to_contain_text("没有可用的词典副本")
    finally:
        page.context.set_offline(False)
    page.unroute(pattern)
    panel.get_by_role("button", name="保存到此浏览器", exact=True).click()
    expect(panel.locator("[data-manage-status]")).to_have_text("本机副本已保存")
    page.context.set_offline(True)
    try:
        panel.get_by_role("button", name="查释义").click()
        expect(panel.locator("[data-status]")).to_have_text("此浏览器离线副本 · 已显示 20 条释义")
        panel.get_by_role("button", name="更多释义").click()
        expect(panel.locator("[data-results] li")).to_have_count(40)
        expect(panel.locator("[data-results] li").last).to_contain_text("释义 39")
    finally:
        page.context.set_offline(False)


def test_native_long_press_at_320_and_choose_dictionary(reader):
    from urllib.parse import urlsplit
    from test_offline_dictionaries import upload

    c, desktop = reader
    first = upload(c, parts()).json["dictionary"]
    second = upload(c, parts([("Bank", "第二册的释义")], [], title="航海词典")).json["dictionary"]
    origin = urlsplit(desktop.url)
    base = origin.scheme + "://" + origin.netloc
    with desktop.context.browser.new_context(
        viewport={"width": 320, "height": 700}, is_mobile=True, has_touch=True
    ) as ctx:
        ctx.route(
            "**/*",
            lambda route: (
                route.continue_() if route.request.url.startswith(base + "/") else route.abort()
            ),
        )
        page = ctx.new_page()
        page.goto(desktop.url)
        paragraph = page.locator("#paper .body p").first
        expect(paragraph).to_have_text("BANK")
        paragraph.scroll_into_view_if_needed()
        point = paragraph.evaluate("""p=>{const r=document.createRange();r.selectNodeContents(p);
            const b=r.getBoundingClientRect();return {x:b.x+b.width/2,y:b.y+b.height/2};}""")
        page.bring_to_front()
        page.wait_for_function("document.hasFocus()")
        ctx.new_cdp_session(page).send(
            "Input.synthesizeTapGesture", {**point, "gestureSourceType": "touch", "duration": 1000}
        )
        chip = page.get_by_role("button", name="查词", exact=True)
        expect(chip).to_be_in_viewport()
        snap(page, "long-press-320.png")
        chip.tap()
        panel = page.get_by_role("dialog", name="离线查词")
        expect(panel.get_by_label("查询文字")).to_have_value("BANK")
        expect(panel.locator("[data-results] li")).to_have_count(3)
        choices = panel.get_by_role("combobox")
        choices.select_option(second["id"])
        expect(panel.locator("[data-results] li p")).to_have_text("第二册的释义")
        choices.select_option(first["id"])
        expect(panel.locator("[data-results] li p")).to_have_text(["河岸", "银行"])
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        panel.get_by_role("button", name="关闭").tap()
        page.wait_for_function("getSelection().toString().trim() === 'BANK'")


def test_dictionary_shortcut_returns_to_keyboard_paragraph(reader):
    from test_offline_dictionaries import upload

    c, page = reader
    upload(c, parts())
    page.locator("#keyboard-reading-entry").press("Enter")
    page.keyboard.press("Home")
    page.keyboard.press("Shift+End")
    selected = page.evaluate("getSelection().toString()")
    assert selected == "BANK"
    page.keyboard.press("Alt+Shift+d")
    panel = page.get_by_role("dialog", name="离线查词")
    expect(panel.locator("[data-results] li")).to_have_count(2)
    page.keyboard.press("Escape")
    expect(page.locator("#paper .body p").first).to_be_focused()
    expect(page.locator("#keyboard-reading-help")).to_be_visible()
    assert page.evaluate("getSelection().toString()") == selected
    page.keyboard.press("ArrowDown")
    expect(page.locator("#paper .body p").nth(1)).to_be_focused()
