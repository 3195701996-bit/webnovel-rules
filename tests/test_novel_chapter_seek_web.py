"""Chapter scrubbing keeps previews separate from the visible text and saved position."""
import pytest
import test_novel_reader_tools_web as tools
from novel_reader_controls import open_chapter_steps, reveal_reader_tools

novel = tools.novel
expect = pytest.importorskip("playwright.sync_api").expect


def select_mode(page, mode):
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置", exact=True).click()
    page.get_by_label("阅读方式").select_option(mode)
    page.keyboard.press("Escape")
    return page.get_by_role("slider", name="章内进度")


def position(page, mode):
    return page.locator(".reader-flow").evaluate(
        "(el, mode) => mode === 'paged' ? el.scrollLeft : scrollY", mode)


def thumb_track(slider):
    box = slider.bounding_box()
    return box["x"] + 8, box["width"] - 16, box["y"] + box["height"] / 2


@pytest.mark.parametrize("width", [320, 390, 1280])
@pytest.mark.parametrize("mode", ["scroll", "paged"])
def test_preview_release_keyboard_cancel_and_restore(novel, width, mode, tmp_path):
    page = novel(width)
    slider = select_mode(page, mode)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    assert slider.bounding_box()["y"] + slider.bounding_box()["height"] <= 780
    baseline = position(page, mode)
    old = slider.input_value()
    writes = []
    page.on("request", lambda req: writes.append(req.post_data_json)
            if req.url.endswith("/tidal/progress") and req.method == "POST" else None)
    x, w, y = thumb_track(slider)
    page.mouse.move(x + 4, y)
    page.mouse.down()
    page.mouse.move(x + w * .72, y, steps=6)
    tooltip = page.locator("#chapter-seek-place")
    expect(tooltip).to_contain_text("预览 · 第")
    assert slider.input_value() != old
    page.wait_for_timeout(700)
    assert position(page, mode) == baseline
    assert not writes
    page.keyboard.press("Escape")
    page.mouse.up()
    expect(slider).to_have_value(old)
    assert position(page, mode) == baseline and not writes
    page.mouse.move(x + 4, y)
    page.mouse.down()
    page.mouse.move(x + w * .6, y, steps=6)
    expect(tooltip).to_contain_text("预览")
    with page.expect_request(lambda r: r.url.endswith("/tidal/progress") and r.method == "POST"):
        page.mouse.up()
    expect(tooltip).not_to_contain_text("预览")
    assert position(page, mode) > baseline
    assert writes[-1]["idx"] == 1 and 45 < writes[-1]["pct"] < 74
    page.screenshot(path=tmp_path / f"{mode}-{width}.png")
    slider.focus()
    page.keyboard.down("End")
    expect(tooltip).to_contain_text("预览")
    intermediate = position(page, mode)
    page.keyboard.press("Escape")
    page.keyboard.up("End")
    assert position(page, mode) == intermediate
    with page.expect_response(lambda r: r.url.endswith("/tidal/progress") and r.request.method == "POST"):
        slider.press("End")
    expect(slider).to_have_value(slider.get_attribute("max"))
    assert writes[-1]["pct"] == 100
    last = page.locator("#paper .body p").last
    if mode == "scroll":
        bottom = last.bounding_box()["y"] + last.bounding_box()["height"]
        assert bottom <= page.locator("#chapter-dock").bounding_box()["y"] + 1
    else:
        assert last.evaluate("""p => {
          const flow = p.closest('.reader-flow').getBoundingClientRect();
          return [...p.getClientRects()].some(r => r.left < flow.right && r.right > flow.left && r.bottom > 0 && r.top < innerHeight);
        }"""), last.evaluate("""p => [p.closest('.reader-flow').scrollLeft, p.closest('.reader-flow').scrollWidth,
          p.closest('.reader-flow').getBoundingClientRect().toJSON(), [...p.getClientRects()].map(r=>r.toJSON())]""")
    # Re-enter through the edition's normal resume link, which reads the saved progress.
    page.goto(page.url.split("/reader/")[0] + "/reader/tidal?catalog=local")
    expect(page.locator("#paper h1")).to_have_text("上弦")
    reveal_reader_tools(page)
    expect(slider).to_have_value(slider.get_attribute("max"))
    slider.press("Home")
    expect(slider).to_have_value(slider.get_attribute("min"))
    expect(page.get_by_role("button", name="上一屏")).to_be_disabled()


def test_native_touch_cancel_and_chapter_change(novel):
    page = novel(390)
    slider = select_mode(page, "scroll")
    x, w, y = thumb_track(slider)
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    start = position(page, "scroll")
    cdp.send("Input.dispatchTouchEvent", {"type":"touchStart", "touchPoints":[{"x":x+3,"y":y}]})
    cdp.send("Input.dispatchTouchEvent", {"type":"touchMove", "touchPoints":[{"x":x+w*.65,"y":y}]})
    expect(page.locator("#chapter-seek-place")).to_contain_text("预览")
    cdp.send("Input.dispatchTouchEvent", {"type":"touchCancel", "touchPoints":[]})
    expect(page.locator("#chapter-seek-place")).not_to_contain_text("预览")
    assert position(page, "scroll") == start
    slider.focus()
    page.keyboard.down("End")
    open_chapter_steps(page)
    page.locator("#m-next").click()
    expect(page.locator("#paper h1")).to_have_text("下弦")
    page.keyboard.up("End")
    expect(slider).to_have_value("0")
    assert position(page, "scroll") == 0


@pytest.mark.parametrize("mode", ["scroll", "paged"])
def test_screen_steps_stay_in_the_chapter(novel, mode):
    page = novel(320)
    slider = select_mode(page, mode)
    back = page.get_by_role("button", name="上一屏")
    forward = page.get_by_role("button", name="下一屏")
    if mode == "scroll":
        page.mouse.move(160, 350)
        page.mouse.wheel(0, 3)
        expect(slider).to_have_value("0")
        expect(back).to_be_enabled()
    forward.click()
    expect(back).to_be_enabled()
    assert position(page, mode) > 0
    back.click()
    slider.press("End")
    expect(forward).to_be_disabled()
    expect(page.locator("#paper h1")).to_have_text("上弦")
    slider.press("Home")
    expect(back).to_be_disabled()
    expect(forward).to_be_enabled()


def test_held_preview_skips_progress_heartbeat(novel):
    page = novel(390)
    page.clock.install()
    page.reload()
    slider = select_mode(page, "scroll")
    saved = page.evaluate("localStorage.getItem(STORE_KEY)")
    writes = []
    page.on("request", lambda r: writes.append(r.post_data_json)
            if r.url.endswith("/tidal/progress") and r.method == "POST" else None)
    slider.focus()
    page.keyboard.down("End")
    expect(page.locator("#chapter-seek-place")).to_contain_text("预览")
    page.clock.fast_forward(21000)
    expect(page.locator(".novel-reader-header")).to_be_visible()
    assert not writes and page.evaluate("localStorage.getItem(STORE_KEY)") == saved
    page.keyboard.press("Escape")
    page.keyboard.up("End")
    expect(slider).to_have_value("0")
