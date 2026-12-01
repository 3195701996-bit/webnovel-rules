"""Exercise #035 through the local CBZ importer and the real Chrome reader."""
import pytest
import test_manga_reader_hand_layout_web as hand

expect = pytest.importorskip("playwright.sync_api").expect
reader = hand.reader


def turn_settings(page, cdp):
    if not page.locator("#settings-panel").is_visible():
        hand.open_settings(page, cdp)
    panel = page.locator("#turn-settings")
    if panel.get_attribute("open") is None:
        panel.locator("summary").click()
    return panel


def close_settings(page):
    page.keyboard.press("Escape")
    expect(page.locator("#settings-panel")).to_be_hidden()
    page.locator("#stage").evaluate("el => el.focus({preventScroll:true})")


def expect_page(page, number):
    expect(page.locator(f"#manga-page-{number - 1}")).to_be_in_viewport()


def test_tap_bands_swipe_only_reopen_and_reset(reader):
    base, page, cdp = reader
    page.set_viewport_size({"width": 320, "height": 700})
    hand.import_and_read(base, page, "Coast")
    hand.open_settings(page, cdp)
    page.get_by_role("button", name="单页", exact=True).click()
    panel = turn_settings(page, cdp)
    expect(panel.get_by_label("每侧宽度")).to_have_value("33")
    close_settings(page)
    hand.touch(cdp, 218, 350)  # Just inside the default right third.
    expect_page(page, 2)
    hand.touch(cdp, 40, 350)
    expect_page(page, 1)
    panel = turn_settings(page, cdp)
    original = page.locator("#manga-page-0").element_handle()
    panel.get_by_label("每侧宽度").select_option("10")
    panel.get_by_label("左侧动作").select_option("next")
    panel.get_by_label("右侧动作").select_option("off")
    assert original.evaluate("el => el === document.querySelector('#manga-page-0')")
    close_settings(page)
    for x in [33, 300, 318]:
        hand.touch(cdp, x, 350)
        expect_page(page, 1)
    hand.touch(cdp, 25, 350)
    expect_page(page, 2)
    turn_settings(page, cdp)
    page.get_by_role("button", name="仅滑动").click()
    expect(panel.get_by_label("左侧动作")).to_be_disabled()
    close_settings(page)
    for _ in range(5):
        for x in [20, 300]:
            hand.touch(cdp, x, 350)
            expect_page(page, 2)
    cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": 240, "y": 350}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": 80, "y": 352}]})
    cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    expect_page(page, 3)
    page.reload()
    page.wait_for_function("document.querySelector('.page-img')?.naturalWidth > 0")
    top = page.locator("#reader-top")
    hand.touch(cdp, 197, 350)  # Beyond 22% width.
    hand.touch(cdp, 160, 401)  # Beyond 14% height.
    expect(top).to_be_hidden()
    hand.touch(cdp, 194, 397)  # Inside both bounds.
    expect(top).to_be_visible()
    panel = turn_settings(page, cdp)
    expect(page.get_by_role("button", name="仅滑动")).to_have_attribute("aria-pressed", "true")
    expect(panel.get_by_label("左侧动作")).to_have_value("next")
    expect(panel.get_by_label("每侧宽度")).to_have_value("10")
    expect(page.locator(".page-zone")).to_have_count(0)
    panel.get_by_role("button", name="恢复默认热区与快捷键").click()
    expect(panel.get_by_label("每侧宽度")).to_have_value("33")
    expect(panel.get_by_label("右侧动作")).to_have_value("direction")
    expect(page.get_by_role("button", name="点击翻页")).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".page-zone")).to_have_count(2)


def test_keyboard_conflict_focus_and_rtl_spreads(reader):
    base, page, cdp = reader
    page.set_viewport_size({"width": 1280, "height": 800})
    hand.import_and_read(base, page, "Highlands")
    hand.open_settings(page, cdp)
    page.get_by_role("button", name="双页", exact=True).click()
    page.get_by_role("button", name="右开", exact=True).click()
    panel = turn_settings(page, cdp)
    next_key = panel.get_by_label("下一页", exact=True)
    next_key.select_option("ArrowLeft")
    expect(panel.get_by_role("status")).to_contain_text("已用于「向左翻」")
    expect(next_key).to_have_value("PageDown")
    next_key.select_option("n")
    panel.get_by_label("向左翻", exact=True).select_option("j")
    panel.get_by_label("上一页", exact=True).select_option("")
    panel.get_by_label("下一话", exact=True).select_option("c")
    # A key targeted outside the panel must not leak down to the canvas.
    page.locator("#stage").focus()
    page.keyboard.press("n")
    expect_page(page, 1)
    # The outside edge tap dismisses settings without turning the spread under it.
    page.mouse.click(40, 420)
    expect(page.locator("#settings-panel")).to_be_hidden()
    expect_page(page, 1)
    page.locator("#stage").focus()
    for key in ["Shift+n", "Alt+n", "Control+n", "Meta+n", "ArrowLeft", "PageDown"]:
        page.keyboard.press(key)
        expect_page(page, 1)
    page.keyboard.press("j")  # Physical left in a right-opening book advances one spread.
    expect_page(page, 3)
    expect_page(page, 4)
    page.keyboard.press("ArrowRight")
    expect_page(page, 1)
    page.keyboard.press("n")  # Logical next always advances.
    expect_page(page, 4)
    page.mouse.click(1220, 420)
    expect_page(page, 1)
    page.mouse.click(40, 420)
    expect_page(page, 4)
    page.locator("#stage").focus()
    page.keyboard.press("c")
    expect(page.locator("#reader-chapter-label")).to_have_text("02 Valley")
    page.keyboard.press("Home")
    expect(page.locator("#reader-chapter-label")).to_have_text("01 Shore")
    expect_page(page, 1)
    if not page.locator(".toc-btn").is_visible():
        page.mouse.click(640, 400)
    page.locator(".toc-btn").click()
    page.locator("#toc-search").fill("01")
    page.keyboard.press("n")
    expect(page.locator("#toc-search")).to_have_value("01n")
    page.locator("#toc-list").focus()
    page.keyboard.press("End")
    expect(page.locator("#reader-chapter-label")).to_have_text("01 Shore")
    page.locator("#open-page-marks").click()
    expect(page.locator("#manga-page-marks")).to_be_visible()
    page.keyboard.press("n")
    expect_page(page, 1)
    page.reload()
    page.wait_for_function("document.querySelector('.page-img')?.naturalWidth > 0")
    panel = turn_settings(page, cdp)
    expect(next_key).to_have_value("n")
    expect(panel.get_by_label("上一页", exact=True)).to_have_value("")
    close_settings(page)
    page.keyboard.press("n")
    expect_page(page, 4)
    panel = turn_settings(page, cdp)
    panel.get_by_role("button", name="恢复默认热区与快捷键").click()
    close_settings(page)
    page.keyboard.press("PageUp")
    expect_page(page, 1)
    page.keyboard.press("n")
    expect_page(page, 1)
    page.keyboard.press("ArrowLeft")
    expect_page(page, 4)


def test_legacy_swipe_and_adjusted_bands_in_zoomed_viewport(reader, tmp_path):
    base, page, cdp = reader
    page.add_init_script("""localStorage.manga_reader_settings ??= JSON.stringify({
      mode:'paged', flip:'swipe', bright:'night', toolbarHand:'right'
    })""")
    hand.import_and_read(base, page, "Harbour")
    panel = turn_settings(page, cdp)
    expect(page.get_by_role("button", name="仅滑动")).to_have_attribute("aria-pressed", "true")
    expect(page.locator(".page-zone")).to_have_count(0)
    panel.get_by_role("button", name="恢复默认热区与快捷键").click()
    expect(page.get_by_label("操作栏位置")).to_have_value("right")
    expect(page.get_by_role("button", name="夜间", exact=True)).to_have_class("st-btn active")
    panel.get_by_label("每侧宽度").select_option("20")
    close_settings(page)
    cdp.send("Emulation.setPageScaleFactor", {"pageScaleFactor": 2})
    page.wait_for_function("visualViewport.width === 195")
    for side in ["left", "right"]:
        zone = page.locator(".page-zone." + side)
        expect(zone).to_have_css("width", "39px")
        offset = zone.evaluate("""el => el.getBoundingClientRect().left - visualViewport.offsetLeft""")
        assert offset == pytest.approx(0 if side == "left" else 156, abs=1)
    page.locator("#manga-page-0").scroll_into_view_if_needed()
    box = page.locator(".page-zone.right").bounding_box()
    top = page.evaluate("visualViewport.offsetTop")
    height = page.evaluate("visualViewport.height")
    y = (max(0, box["y"] - top) + min(height, box["y"] + box["height"] - top)) / 2
    hand.touch(cdp, 151, y)
    expect_page(page, 1)
    hand.touch(cdp, 164, y)
    expect_page(page, 2)
    hand.touch(cdp, 97, 155)
    expect_page(page, 2)
    page.screenshot(path=tmp_path / "zoomed-paging.png")
