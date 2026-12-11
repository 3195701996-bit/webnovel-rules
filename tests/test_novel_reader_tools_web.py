"""Real Chrome with an isolated downloaded novel, entered from its work catalog."""
import pytest
from novel_reader_controls import reveal_reader_tools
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


@pytest.mark.parametrize("width", [390, 1280])
def test_settings_focus_scroll_does_not_replace_reading_position(novel, width, tmp_path):
    page = novel(width)
    paragraph = page.locator("#paper .body > p").nth(25)
    with page.expect_response(lambda r: r.url.endswith('/progress') and r.request.method == 'POST'
                              and r.request.post_data_json.get('pct', 0) > 0):
        paragraph.evaluate("p => p.scrollIntoView({block:'center',behavior:'instant'})")
    before = paragraph.bounding_box()['y']
    progress = page.request.get(page.url.split('?')[0].replace('/reader/', '/api/books/') + '/progress').json()
    reveal_reader_tools(page)
    page.get_by_role('button', name='阅读设置', exact=True).click()
    expect(page.locator('#m-sheet')).to_be_visible()
    writes = []
    page.on('request', lambda r: writes.append(r.post_data_json)
            if r.url.endswith('/progress') and r.request.method == 'POST' else None)
    # Some native focus/scroll combinations move the background document while
    # this fixed panel is open. Reproduce that movement independently of fonts.
    page.evaluate('window.scrollBy({top:innerHeight,behavior:"instant"})')
    page.wait_for_timeout(750)
    assert not writes
    page.get_by_role('button', name='A+').click()
    page.keyboard.press('Escape')
    expect(page.locator('#m-sheet')).to_be_hidden()
    # The same source passage returns after the font changes; percentages and
    # absolute paragraph y positions can change when earlier text rewraps.
    box = paragraph.bounding_box()
    assert box['y'] < 780 and box['y'] + box['height'] > 0
    assert abs(box['y'] - before) < box['height']
    current = page.request.get(page.url.split('?')[0].replace('/reader/', '/api/books/') + '/progress').json()
    assert current['chapter_url'] == progress['chapter_url']
    page.screenshot(path=tmp_path / f'settings-return-{width}.png')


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
    touch("Start", (170, 375), (220, 405))
    touch("End")
    expect(page.locator(".novel-reader-header")).to_be_hidden()
    # The preceding fling has variable travel. Drag across actual glyphs instead of
    # assuming that two screen coordinates still contain a line of text.
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": False})
    paragraph = page.locator("#paper .body > p").nth(5)
    paragraph.evaluate("p => p.scrollIntoView({block:'center',behavior:'instant'})")
    start, end, expected = paragraph.evaluate("""p => {
      const node = document.createTreeWalker(p, NodeFilter.SHOW_TEXT).nextNode();
      const range = document.createRange();
      range.setStart(node, 0); range.setEnd(node, 4);
      const r = range.getClientRects()[0];
      return [[r.left + 1, r.top + r.height/2], [r.right - 1, r.top + r.height/2], range.toString()];
    }""")
    page.mouse.move(*start)
    page.mouse.down()
    page.mouse.move(*end, steps=8)
    page.mouse.up()
    assert page.evaluate("getSelection().toString()") == expected
    page.wait_for_timeout(300)
    expect(page.locator(".novel-reader-header")).to_be_hidden()


def test_reading_error_keeps_navigation_available(novel):
    page = novel(320)
    page.route("**/api/books/tidal/chapter/1*", lambda route: route.fulfill(
        status=503, json={"error":"测试章节暂时无法读取"}))
    page.reload()
    expect(page.locator("#paper .loading")).to_contain_text("加载失败")
    page.wait_for_timeout(4100)
    expect(page.get_by_role("link", name="返回作品目录")).to_be_visible()
    expect(page.locator("#chapter-dock")).to_be_hidden()
    expect(page.locator("#reveal-reader-tools")).to_be_hidden()


def test_narrow_header_keyboard_download_and_return(novel):
    page = novel(320)
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(page.locator("#reader-book-name")).to_have_text("潮汐观测")
    expect(page.locator("#toolbar-chapter")).to_have_text("上弦")
    link = page.get_by_role("link", name="下载全文")
    with page.expect_download() as result:
        link.press("Enter")
    assert "灯塔以北" in result.value.path().read_text(encoding="utf-8-sig")
    page.get_by_role("link", name="返回作品目录").press("Enter")
    expect(page.locator("#chap-list a.chap-item").first).to_be_focused()
