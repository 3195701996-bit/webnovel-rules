"""Item 107: exercise the real Web reader with locally imported, synthetic CBZs."""
from io import BytesIO
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pytest
from test_manga_auto_read import chart
from test_reader_gamepad_web import PAD, hold, press

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def reader(isolated_comic_library, reader_browser):
    base, page = reader_browser
    page.set_viewport_size({"width": 390, "height": 844})
    page.set_default_timeout(5000)
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type in ("warning", "error") else None)
    page.on("request", lambda req: errors.append(req.url) if req.url.startswith(("http:", "https:"))
            and not req.url.startswith(base + "/") else None)
    yield base, page, cdp
    assert not errors


def import_and_read(base, page, name, offset=0):
    archive = BytesIO()
    with ZipFile(archive, "w") as book:
        for i in range(5):
            book.writestr(f"01 Shore/{i}.png", chart(offset + i))
        book.writestr("02 Valley/0.png", chart(offset + 5))
    page.goto(base + "/library?tab=downloaded")
    page.locator("#local-book-file").set_input_files(
        {"name": name + ".cbz", "mimeType": "application/vnd.comicbook+zip", "buffer": archive.getvalue()})
    page.get_by_role("link", name="打开作品", exact=True).click()
    expect(page.locator("#chapters .chap-item")).to_have_count(2)
    page.locator("#chapters .chap-item").first.click()
    page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth === 600")


def touch(cdp, x, y):
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})


def touch_control(cdp, control):
    # Chrome dispatches touch in visible CSS pixels; DOM rectangles use layout coordinates.
    x, y = control.evaluate("""async el => {
      for (let node = el; node; node = node.parentElement) {
        await Promise.all(node.getAnimations().map(animation => animation.finished));
      }
      const r = el.getBoundingClientRect(), v = visualViewport;
      return [r.left + r.width / 2 - v.offsetLeft, r.top + r.height / 2 - v.offsetTop];
    }""")
    touch(cdp, x, y)


def open_settings(page, cdp):
    page.wait_for_function("[...document.querySelectorAll('#stage img')].some(img => img.naturalWidth > 0)")
    if not page.locator("#settings-btn").is_visible():
        size = page.viewport_size
        touch(cdp, size["width"] / 2, size["height"] / 2)
    page.get_by_role("button", name="阅读设置", exact=True).click()
    expect(page.locator("#settings-panel")).to_be_visible()


def assert_reachable(page, hand):
    # Bounds in layout CSS pixels, also valid when pinch zoom pans the visual viewport.
    values = page.evaluate("""() => {
      const v = visualViewport, b = document.getElementById('reader-bottom').getBoundingClientRect();
      const controls = ['.toc-btn','#reader-prev-page','#reader-next-page','#reader-progress','#settings-btn'];
      return {left:b.left-v.offsetLeft, right:v.offsetLeft+v.width-b.right,
        bottom:v.offsetTop+v.height-b.bottom,
        inside:controls.every(sel => {
          const el = document.querySelector(sel), r=el.getBoundingClientRect();
          return document.querySelectorAll(sel).length===1 && el.closest('#reader-bottom') &&
            r.width>=48 && r.height>=48 && r.left>=v.offsetLeft && r.right<=v.offsetLeft+v.width+1 &&
            r.top>=v.offsetTop && r.bottom<=v.offsetTop+v.height+1;
        })};
    }""")
    assert values["inside"], values
    assert 0 <= values[hand] <= 12 and 0 <= values["bottom"] <= 12, values


def test_select_move_use_reopen_and_reset(reader, tmp_path):
    base, page, cdp = reader
    import_and_read(base, page, "Shore")
    open_settings(page, cdp)
    hand = page.get_by_label("操作栏位置")
    expect(hand).to_have_value("system")
    expect(page.locator("#reader-top .toc-btn")).to_have_count(1)
    expect(page.get_by_label("操作栏间距")).to_be_hidden()
    # Verify identity across the move, including both live original progress labels.
    page.evaluate("""window.originalControls = [...document.querySelectorAll(
      '.toc-btn,#settings-panel,#settings-btn,#reader-prev-page,#reader-next-page,#reader-progress,#reader-page-label,#reader-chapter-label')]""")
    page.get_by_role("button", name="单页", exact=True).click()
    hand.select_option("left")
    expect(hand).to_have_value("left")
    expect(page.locator("#settings-panel")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#settings-btn")).to_be_focused()
    assert_reachable(page, "left")
    page.screenshot(path=tmp_path / "left-toolbar.png")
    page.locator("#reader-next-page").click()
    expect(page.locator("#reader-page-label")).to_contain_text("2 / 5")
    page.locator("#reader-prev-page").click()
    expect(page.locator("#reader-page-label")).to_contain_text("1 / 5")
    slider = page.get_by_role("slider", name="阅读进度")
    slider.focus()
    slider.press("End")
    expect(page.locator("#reader-page-label")).to_contain_text("5 / 5")
    expect(page.locator("#manga-page-4")).to_be_in_viewport()
    page.locator(".toc-btn").click()
    expect(page.locator("#toc-list")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.locator(".toc-btn")).to_be_focused()
    open_settings(page, cdp)
    hand.select_option("right")
    wide = page.locator("#reader-bottom").bounding_box()["width"]
    page.get_by_label("操作栏间距").select_option("compact")
    assert page.locator("#reader-bottom").bounding_box()["width"] < wide
    page.locator("#settings-btn").click()
    assert_reachable(page, "right")
    assert page.evaluate("originalControls.every(el => el.isConnected)")
    page.get_by_role("link", name="返回上一页", exact=True).focus()
    page.keyboard.press("Enter")
    page.locator("#chapters .chap-item").last.click()
    open_settings(page, cdp)
    expect(hand).to_have_value("right")
    expect(page.get_by_label("操作栏间距")).to_have_value("compact")
    # Another imported book inherits the same browser-wide preference.
    import_and_read(base, page, "Valley", offset=8)
    open_settings(page, cdp)
    expect(hand).to_have_value("right")
    page.set_viewport_size({"width": 1000, "height": 680})
    expect(page.locator("#reader-top > #reader-zoom")).to_have_count(1)
    hand.select_option("system")
    expect(page.locator("#reader-top .settings-wrap #settings-panel")).to_be_visible()
    expect(page.locator("#reader-top .toc-btn")).to_have_count(1)
    expect(page.locator("#reader-bottom > button")).to_have_count(2)
    expect(page.locator("#reader-top > #reader-download")).to_have_count(1)
    page.reload()
    open_settings(page, cdp)
    expect(hand).to_have_value("system")
    expect(page.get_by_role("button", name="单页", exact=True)).to_have_class("st-btn active")


def test_pinch_zoom_move_and_close(reader, tmp_path):
    base, page, cdp = reader
    import_and_read(base, page, "Zoom")
    open_settings(page, cdp)
    page.get_by_role("button", name="单页", exact=True).click()
    hand = page.get_by_label("操作栏位置")
    hand.select_option("right")
    page.locator("#settings-btn").click()
    cdp.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 2})
    page.wait_for_function("visualViewport.scale === 2 && visualViewport.width === 195")
    page.wait_for_function("document.getElementById('reader-bottom').offsetWidth < 195")
    assert_reachable(page, "right")
    touch_control(cdp, page.locator("#reader-next-page"))
    expect(page.locator("#reader-page-label")).to_contain_text("2 / 5")
    touch_control(cdp, page.locator("#reader-prev-page"))
    expect(page.locator("#reader-page-label")).to_contain_text("1 / 5")
    # Touch the native slider at its midpoint. The rendered page and its real image change.
    touch_control(cdp, page.locator("#reader-progress"))
    expect(page.locator("#reader-page-label")).to_contain_text("3 / 5")
    expect(page.locator("#manga-page-2")).to_be_in_viewport()
    assert_reachable(page, "right")
    assert page.locator("#settings-btn").evaluate("""el => {
      const r = el.getBoundingClientRect(), v = visualViewport;
      return r.left + r.width / 2 > v.offsetLeft + v.width / 2;
    }""")
    page.screenshot(path=tmp_path / "right-toolbar-200.png")
    touch_control(cdp, page.locator("#settings-btn"))
    hand.select_option("left")
    page.get_by_label("操作栏间距").select_option("compact")
    assert page.locator("#settings-panel").evaluate("el => el.scrollWidth <= el.clientWidth + 1")
    page.keyboard.press("Escape")
    expect(page.locator("#settings-panel")).to_be_hidden()
    assert_reachable(page, "left")
    # At pinch zoom these are coordinates within the 195 x 422 visible viewport.
    touch(cdp, 97, 211)
    expect(page.locator("#reader-bottom")).to_be_hidden()
    touch(cdp, 97, 155)
    expect(page.locator("#reader-bottom")).to_be_hidden()
    touch(cdp, 97, 211)
    expect(page.locator("#reader-bottom")).to_be_visible()
    expect(page.locator("#reader-page-label")).to_contain_text("3 / 5")
    touch_control(cdp, page.locator(".toc-btn"))
    expect(page.locator("#toc-panel")).to_be_in_viewport()
    panel = page.locator("#toc-panel")
    assert panel.evaluate("el => el.offsetWidth <= visualViewport.width")
    touch_control(cdp, page.locator("#toc-list .toc-item").last)
    expect(page.locator("#reader-chapter-label")).to_have_text("02 Valley")
    expect(page.locator("#toc-panel")).to_be_hidden()


def test_hidden_hot_zone_idle_keyboard_and_controller(reader):
    base, page, cdp = reader
    page.add_init_script(PAD)
    import_and_read(base, page, "Controls")
    open_settings(page, cdp)
    page.get_by_label("操作栏位置").select_option("left")
    page.get_by_role("button", name="单页", exact=True).click()
    page.locator("#settings-btn").click()
    touch(cdp, 195, 422)
    top = page.locator("#reader-top")
    expect(top).to_be_hidden()
    touch(cdp, 195, 335)
    expect(top).to_be_hidden()
    for selector in ("#settings-btn", "#reader-progress", "#toc-search"):
        page.locator(selector).focus()
        expect(page.locator(selector)).not_to_be_focused()
    touch(cdp, 195, 422)
    expect(top).to_be_visible()
    page.wait_for_timeout(3100)
    expect(top).to_be_visible()
    expect(top).to_be_hidden(timeout=2000)
    page.keyboard.press("Tab")
    expect(top).to_be_visible()
    page.locator("#stage").focus()
    hold(page)
    press(page, 15)
    expect(page.locator("#reader-page-label")).to_contain_text("2 / 5")
    press(page, 0)
    expect(page.locator("#toc-list")).to_be_focused()
    press(page, 13)
    expect(page.locator("[data-gamepad-selected]")).to_have_text("02 Valley ↓")
    press(page, 1)
    expect(page.locator("#toc-panel")).to_be_hidden()
    expect(page.locator("#stage")).to_be_focused()
    page.evaluate("device.buttons = [1]")
    expect(page.locator("#chapters .chap-item")).to_have_count(2)


def test_bookmarked_reader_returns_to_local_catalog_then_shelf(reader):
    base, page, _ = reader
    import_and_read(base, page, "返航图册")
    reader_url = page.url
    work_id = parse_qs(urlsplit(reader_url).query)["cid"]

    # A bookmark starts a new tab without an opener, referrer or previous entry.
    tab = page.context.browser.new_page(viewport={"width": 390, "height": 844})
    try:
        tab.goto(reader_url)
        tab.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth === 600")
        tab.mouse.click(195, 422)
        tab.get_by_role("link", name="返回作品目录").click()
        expect(tab.locator("#chapters .chap-item")).to_have_count(2)
        query = parse_qs(urlsplit(tab.url).query)
        assert query == {"source": ["local_cbz"], "id": work_id, "catalog": ["local"], "title": ["返航图册"]}
        tab.get_by_role("link", name="返回书架").click()
        expect(tab).to_have_url(base + "/library?tab=downloaded")

        tab.goto(base + "/manga_reader")
        tab.locator("#stage").get_by_role("link", name="返回漫画浏览").click()
        expect(tab).to_have_url(base + "/manga")
    finally:
        tab.close()
