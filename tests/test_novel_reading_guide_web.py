"""Measure the real reader against a locally authored technical manual."""
from novel_reader_controls import open_chapter_steps, reveal_reader_tools
import pytest

expect = pytest.importorskip("playwright.sync_api").expect
BOOK = "海图测绘工作手册"
LONG = "复核等深线间距，逐项校准潮位记录与测量基准。" * 180


@pytest.fixture
def manual(reader_browser):
    base, page = reader_browser
    page.set_default_timeout(4500)
    text = "\n".join(["第一章 水准测量", "记录潮位基准与测站坐标。", LONG,
                      *[f"测站 {i} 的水位记录需要复核。" for i in range(25)],
                      "第二章 航图归档", "归档测站原始数据。", "复核测绘日期。"])
    response = page.request.post(base + "/api/books/import", params={"filename": BOOK + ".txt"},
                                 data=text.encode(), headers={"Content-Type": "text/plain"})
    assert response.ok, response.text()
    url = base + "/reader/" + response.json()["key"]
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.goto(url + "?ch=1")
    expect(page).to_have_title("第一章 水准测量 · " + BOOK)
    yield page
    assert not errors


def settings(page):
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置", exact=True).click()


def close_settings(page):
    page.keyboard.press("Escape")
    expect(page.locator("#m-sheet")).to_be_hidden()


def mode(page, value):
    settings(page)
    page.get_by_label("阅读辅助", exact=True).select_option(value)
    close_settings(page)


def paragraph(page, index):
    return page.locator("#paper .body > p").nth(index)


def line_point(p, i):
    return p.evaluate("""(p, i) => {
      const r = new Range(); r.selectNodeContents(p);
      const box = r.getClientRects()[i];
      return {x:box.x + box.width / 2, y:box.y + box.height / 2};
    }""", i)


def on_line(page, p, i):
    point = line_point(p, i)
    band = page.locator("#novel-guide-band")
    expect(band).to_be_visible()
    box = band.bounding_box()
    assert box['y'] < point['y'] < box['y'] + box['height']
    assert box['x'] <= point['x'] < box['x'] + box['width']
    assert box['height'] <= float(p.evaluate("p => parseFloat(getComputedStyle(p).lineHeight)")) + 1
    assert page.evaluate("pt => !!document.elementFromPoint(pt.x,pt.y)?.closest('#paper p')", point)


@pytest.mark.parametrize("width", [1180, 320])
def test_wrapped_lines_selection_keyboard_and_font(manual, width, tmp_path):
    page = manual
    page.set_viewport_size(dict(width=width, height=740))
    nav = page.get_by_role("navigation", name="阅读辅助导航")
    band = page.locator("#novel-guide-band")
    expect(nav).to_be_hidden()
    expect(band).to_be_hidden()
    p = paragraph(page, 1)
    page.evaluate("y => window.scrollBy({top:y, behavior:'instant'})", line_point(p, 42)['y'] - 175)
    mode(page, 'line')
    # Enabling at depth stays inside this paragraph, close to the old reading line.
    assert abs(line_point(p, 42)['y'] - 175) < 75
    expect(p).to_have_attribute("aria-current", "true")
    point = line_point(p, 42)
    page.mouse.click(point['x'], point['y'])
    on_line(page, p, 42)
    nav.get_by_role("button", name="下一行").click()
    on_line(page, p, 43)
    page.keyboard.press("ArrowUp")
    on_line(page, p, 42)

    # Record a character at the middle of the chosen line before rewrapping.
    # A click chooses its first character, so check that character after reflow.
    first = p.evaluate("""p => {
      const r = new Range(); r.selectNodeContents(p);
      const b = r.getClientRects()[42];
      return document.caretRangeFromPoint(b.left + 1, b.top + b.height / 2).startOffset;
    }""")
    settings(page)
    page.get_by_role("button", name="A+").click()
    close_settings(page)
    rect = p.evaluate("""(p, i) => {
      const r = new Range(); r.setStart(p.firstChild,i); r.setEnd(p.firstChild,i+1);
      return r.getBoundingClientRect().toJSON();
    }""", first)
    box = band.bounding_box()
    assert box['y'] <= rect['y'] + rect['height'] / 2 <= box['y'] + box['height']

    page.screenshot(path=tmp_path / f"line-{width}.png")
    # Drag across visible text through the ruler, using native pointer input.
    y = box["y"] + box["height"] / 2
    page.mouse.move(box["x"] + 32, y)
    page.mouse.down()
    page.mouse.move(box["x"] + 120, y, steps=6)
    page.mouse.up()
    assert page.evaluate("getSelection().toString().length") >= 3
    mode(page, 'off')
    expect(nav).to_be_hidden()
    expect(band).to_be_hidden()
    expect(page.locator(".guide-current")).to_have_count(0)


@pytest.mark.parametrize("width", [1180, 320])
def test_paragraph_picker_chapters_and_layout(manual, width, tmp_path):
    page = manual
    page.set_viewport_size(dict(width=width, height=710))
    mode(page, "paragraph")
    nav = page.get_by_role("navigation", name="阅读辅助导航")
    picker = nav.get_by_role("combobox", name="选择段落")
    prev = nav.get_by_role("button", name="上一段")
    nxt = nav.get_by_role("button", name="下一段")
    expect(prev).to_be_disabled()
    picker.select_option("14")
    p = paragraph(page, 14)
    expect(p).to_have_attribute("aria-current", "true")
    box = p.bounding_box()
    assert box['y'] >= nav.bounding_box()['y'] + nav.bounding_box()['height'] - 1
    assert box['y'] + box['height'] < 710
    assert p.evaluate("p => getComputedStyle(p).backgroundColor !== 'rgba(0, 0, 0, 0)'")
    paragraph(page, 16).click()
    expect(picker).to_have_value("16")
    prev.click()
    expect(picker).to_have_value("15")
    page.keyboard.press("ArrowDown")
    expect(picker).to_have_value("16")
    expect(page.locator('#novel-guide-status')).to_contain_text('第 17 段')
    settings(page)
    page.get_by_label("阅读方式").select_option("paged")
    close_settings(page)
    picker.select_option("26")
    expect(nxt).to_be_disabled()
    p = paragraph(page, 26)
    assert p.evaluate("""p => {
      const r = p.getClientRects()[0], f = p.closest('.reader-flow').getBoundingClientRect();
      return r.left >= f.left-1 && r.right <= f.right+1 && r.top >= f.top-1 && r.bottom <= f.bottom+1;
    }""")
    turns = page.get_by_role("navigation", name="屏幕翻页")
    for element in [turns, nav]:
        b = element.bounding_box()
        assert b['x'] >= 0 and b['x'] + b['width'] <= width + 1
        if width == 320:
            dock = page.locator("#chapter-dock").bounding_box()
            if element is nav:
                assert b['y'] + b['height'] <= dock['y']
            else:
                assert dock['y'] <= b['y'] and b['y'] + b['height'] <= dock['y'] + dock['height'] + 1
    picker.select_option("20")
    page.screenshot(path=tmp_path / f"paragraph-{width}.png")
    open_chapter_steps(page)
    page.locator("#m-next" if width == 320 else "#btn-next").click()
    expect(page.locator("#paper h1")).to_have_text("第二章 航图归档")
    expect(picker.locator("option")).to_have_count(2)
    expect(picker).to_have_value("0")
    expect(prev).to_be_disabled()
    nxt.click()
    expect(nxt).to_be_disabled()
    expect(page.locator("#paper h1")).to_have_text("第二章 航图归档")
    page.reload()
    expect(nav).to_be_visible()
    settings(page)
    expect(page.get_by_label("阅读辅助", exact=True)).to_have_value("paragraph")


def test_line_crosses_page_boundary_in_both_directions(manual):
    page = manual
    page.set_viewport_size(dict(width=360, height=640))
    settings(page)
    page.get_by_label("阅读方式").select_option("paged")
    page.get_by_label("阅读辅助", exact=True).select_option("line")
    close_settings(page)
    page.get_by_label("选择段落").select_option("1")
    p = paragraph(page, 1)
    # Count actual visible lines in column zero, then start at the last one.
    last = p.evaluate("""p => {
      const r = new Range(); r.selectNodeContents(p);
      const flow = p.closest('.reader-flow').getBoundingClientRect();
      return Array.from(r.getClientRects()).filter(b => b.left >= flow.left-1 && b.left < flow.right).length - 1;
    }""")
    point = line_point(p, last)
    page.mouse.click(point['x'], point['y'])
    on_line(page, p, last)
    screen = page.locator("#reader-pages output").inner_text()
    page.get_by_role("button", name="下一行").click()
    expect(page.locator("#reader-pages output")).not_to_have_text(screen)
    on_line(page, p, last + 1)
    page.get_by_role("button", name="上一行").click()
    expect(page.locator("#reader-pages output")).to_have_text(screen)
    on_line(page, p, last)


def test_resume_inside_wrapped_text_and_keyboard_scope(manual):
    page = manual
    mode(page, "line")
    url = page.url.split("?")[0]
    progress = url.replace("/reader/", "/api/books/") + "/progress"
    # Establish the position in the reader so every exit beacon saves the same
    # 40% that the reopened guide should restore, even if it arrives late.
    slider = page.get_by_role("slider", name="章内进度")
    slider.press("Home")
    with page.expect_response(lambda r: r.url == progress and r.request.method == "POST"
                              and r.request.post_data_json["pct"] == 40) as saved:
        for _ in range(4):
            slider.press("PageUp")
    assert saved.value.ok
    assert page.request.get(progress).json()["pct"] == 40
    page.goto(url)
    p = paragraph(page, 1)
    expect(p).to_have_attribute("aria-current", "true")
    band = page.locator("#novel-guide-band")
    expect(band).to_be_visible()
    assert page.evaluate("scrollY") > 1000

    # Scrolling independently past the current line reacquires a visible one.
    page.mouse.move(840, 370)
    before = page.evaluate("scrollY")
    page.mouse.wheel(0, 810)
    page.wait_for_function("y => scrollY >= y + 800", arg=before)
    page.wait_for_function("""() => {
      const band = document.querySelector('#novel-guide-band');
      const p = document.querySelector('#paper .guide-current');
      const r = new Range(); r.selectNodeContents(p);
      const b = band.getBoundingClientRect();
      return !band.hidden && Array.from(r.getClientRects()).slice(20).some(line =>
        line.top < b.bottom && line.bottom > b.top);
    }""")
    picker = page.get_by_label("选择段落")
    picker.select_option("4")
    prev = page.get_by_role("button", name="上一行")
    prev.focus()
    prev.press("ArrowRight")
    expect(page.locator("#paper h1")).to_have_text("第一章 水准测量")
    expect(picker).to_have_value("4")
    page.locator("#toc-search").press("ArrowDown")
    expect(picker).to_have_value("4")
    settings(page)
    page.locator("#m-fs-inc").press("ArrowDown")
    expect(picker).to_have_value("4")
    close_settings(page)
    picker.select_option("0")
    expect(prev).to_be_disabled()
    page.get_by_role("button", name="下一行").click()
    expect(picker).to_have_value("1")
    prev.click()
    expect(prev).to_be_disabled()
    expect(page.get_by_role("button", name="下一行")).to_be_focused()
    # The spoken status is available while the decorative band is excluded.
    expect(page.locator("#novel-guide-status")).to_have_text("第 1 段，记录潮位基准与测站坐标。")
    assert band.get_attribute("aria-hidden") == "true"


def test_paragraph_focus_keeps_passage_after_manual_page_turns(manual):
    page = manual
    page.set_viewport_size(dict(width=390, height=720))
    settings(page)
    page.get_by_label("阅读方式").select_option("paged")
    page.get_by_label("阅读辅助", exact=True).select_option("paragraph")
    close_settings(page)
    page.get_by_label("选择段落").select_option("1")
    turns = page.get_by_role("navigation", name="屏幕翻页")
    for _ in range(4):
        turns.get_by_role("button", name="下一屏").click()
    p = paragraph(page, 1)
    offset = p.evaluate("""p => {
      const flow = p.closest('.reader-flow').getBoundingClientRect();
      const caret = document.caretRangeFromPoint(flow.left+4,flow.top+14);
      return caret.startContainer === p.firstChild ? caret.startOffset : -1;
    }""")
    assert offset > 200
    settings(page)
    page.get_by_role("button", name="A+").click()
    close_settings(page)
    page.set_viewport_size(dict(width=420, height=710))
    expect(p).to_have_attribute("aria-current", "true")
    page.wait_for_function("""i => {
      const p = document.querySelector('#paper p.guide-current'), r = new Range();
      r.setStart(p.firstChild,i); r.setEnd(p.firstChild,i+1);
      const box = r.getBoundingClientRect(), flow = p.closest('.reader-flow').getBoundingClientRect();
      return box.left >= flow.left-1 && box.right <= flow.right+1 &&
        box.top >= flow.top-1 && box.bottom <= flow.bottom+1;
    }""", arg=offset)


def test_ruler_follows_real_search_mark(manual):
    page = manual
    mode(page, "line")
    page.get_by_role("button", name="书签与正文查找").click()
    dialog = page.get_by_role("dialog", name="书签与正文查找")
    query = dialog.get_by_role("searchbox")
    query.fill("测站 14")
    query.press("Enter")
    dialog.get_by_role("button", name="从这里阅读").click()
    mark = page.locator("#paper .guide-current mark")
    expect(mark).to_have_text("测站 14")
    band = page.locator("#novel-guide-band").bounding_box()
    r = mark.bounding_box()
    assert band['y'] <= r['y'] + r['height'] / 2 <= band['y'] + band['height']
    page.get_by_role("button", name="下一行").click()
    expect(page.locator("#paper .guide-current")).to_contain_text("测站 15")
