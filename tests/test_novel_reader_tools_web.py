"""Real Chrome with an isolated downloaded novel, entered from its work catalog."""
import pytest
from test_short_chapters_web import write_book

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def novel(reader_browser, tmp_path, monkeypatch):
    from server import novel_api, state
    base, page = reader_browser
    books = tmp_path / "books"
    for module in [state, novel_api]:
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    body = "\n".join(f"第{i}段记录。" + "灯塔以北的潮水逐渐退去。" * 8 for i in range(1, 64))
    write_book(books, "tidal", "潮汐观测", [("上弦", body), ("下弦", body), ("附记", "潮平。")])
    page.set_default_timeout(5500)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def open_reader(width):
        page.set_viewport_size({"width": width, "height": 780})
        page.goto(base + "/novel_detail?key=tidal&catalog=local")
        page.locator("#chap-list a.chap-item").first.click()
        expect(page.locator("#paper h1")).to_have_text("上弦")
        expect(page.locator(".novel-reader-header")).to_be_hidden()
        return page
    yield open_reader
    assert not errors


@pytest.mark.parametrize("width", [320, 390, 1280])
def test_reading_canvas_boundaries_keyboard_and_idle(novel, width):
    page = novel(width)
    header = page.locator(".novel-reader-header")
    reveal = page.get_by_role("button", name="显示阅读工具")
    page.keyboard.press("Tab")
    expect(reveal).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#work-parent")).to_be_focused()
    x, y = width / 2, 390
    page.mouse.click(x, y)
    expect(header).to_be_hidden()
    page.mouse.click(x + min(width * .11, 48) + 2, y)
    page.mouse.click(x, y + min(780 * .07, 48) + 2)
    page.wait_for_timeout(300)
    expect(header).to_be_hidden()
    page.mouse.click(x, y)
    expect(header).to_be_visible()
    expect(header).to_be_hidden(timeout=5200)
    # After pointer reading the same named control can be focused by assistive technology.
    reveal.focus()
    expect(reveal).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator("#work-parent")).to_be_focused()
    page.wait_for_timeout(4200)
    expect(header).to_be_visible()
    page.get_by_role("button", name="阅读设置", exact=True).click()
    expect(page.locator("#m-sheet")).to_be_visible()
    page.wait_for_timeout(4100)
    expect(header).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#m-sheet")).to_be_hidden()


def test_touch_hold_selection_and_pan(novel):
    page = novel(390)
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    def touch(kind, *points):
        cdp.send("Input.dispatchTouchEvent", {"type": "touch" + kind, "touchPoints": [
            {"id": i, "x": x, "y": y} for i, (x, y) in enumerate(points, 1)]})
    touch("Start", (195, 390))
    page.wait_for_timeout(640)
    touch("End")
    page.wait_for_timeout(300)
    expect(page.locator(".novel-reader-header")).to_be_hidden()
    touch("Start", (195, 390))
    touch("Move", (195, 260))
    touch("End")
    page.wait_for_timeout(350)
    expect(page.locator(".novel-reader-header")).to_be_hidden()
    # A mouse drag creates a real DOM selection.
    page.mouse.move(160, 390)
    page.mouse.down()
    page.mouse.move(230, 410, steps=8)
    page.mouse.up()
    page.wait_for_timeout(300)
    expect(page.locator(".novel-reader-header")).to_be_hidden()
    touch("Start", (170, 375), (220, 405))
    touch("End")
    expect(page.locator(".novel-reader-header")).to_be_hidden()
