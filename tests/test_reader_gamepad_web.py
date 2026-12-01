"""Exercise controller samples through the real browser polling loop and local readers."""
from novel_reader_controls import reveal_reader_tools
import re
from io import BytesIO
from urllib.parse import parse_qs, urlencode, urlsplit
from zipfile import ZipFile

import pytest
from test_manga_auto_read import chart
from test_novel_jump_history_web import A, B
from test_novel_jump_history_web import (
    survey as survey,  # noqa: PLC0414 -- expose the isolated EPUB fixture
)

expect = pytest.importorskip("playwright.sync_api").expect

# Sparse slots and fresh objects on every read, as returned by the browser.
PAD = """
window.device = {connected:true, buttons:[], axes:[0,0], polls:0};
Object.defineProperty(navigator, 'getGamepads', {value:() => {
  const d = device;
  ++d.polls;
  const buttons = Array.from({length:17}, (_, i) => ({
    pressed:d.buttons.includes(i), value:Number(d.buttons.includes(i))
  }));
  return [null, null, d.connected ? {
    id:'Survey controller', mapping:'standard', index:2, connected:true, buttons, axes:[...d.axes]
  } : null];
}});
"""


def hold(page, buttons=(), axes=(0, 0)):
    count = page.evaluate("""([buttons, axes]) => {
      Object.assign(device, {buttons, axes});
      return device.polls;
    }""", [buttons, axes])
    page.wait_for_function("start => device.polls >= start + 3", arg=count)


def press(page, button):
    hold(page, [button])
    hold(page)


def exit_reader(page, button, target):
    page.evaluate("i => { device.buttons = [i]; }", button)
    expect(page).to_have_url(target)


@pytest.fixture(autouse=True)
def browser_errors(reader_browser):
    _, page = reader_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type in ("warning", "error") else None)
    yield
    assert not errors


def test_novel_scroll_focus_gestures_reconnect_and_return(survey, tmp_path):
    page, shelf = survey
    page.add_init_script(PAD)
    # The extra query verifies B actually traverses browser history.
    origin = shelf.base + "/novel_detail?key=" + shelf.key + "&from=survey"
    page.goto(origin)
    page.locator("#read-btn").click()
    expect(page).to_have_title(A + " · 河岸测绘手记")
    hold(page)
    paper = page.locator("#paper")
    top = page.evaluate("scrollY")
    hold(page, axes=(0.45, 0.1))
    assert page.evaluate("scrollY") == top
    hold(page, axes=(0.8, 0.3))
    first = page.evaluate("scrollY")
    assert first > top + 400
    # Diagonal wobble around the trigger and overlapping D-pad input are one gesture.
    hold(page, [13], axes=(0.50, 0.54))
    hold(page, axes=(0.1, 0.81))
    assert page.evaluate("scrollY") == first
    hold(page)
    press(page, 12)
    assert abs(page.evaluate("scrollY") - top) <= 1

    search = page.locator("#toc-search")
    search.fill("测")
    press(page, 5)
    expect(search).to_be_focused()
    expect(search).to_have_value("测")
    expect(paper.locator("h1")).to_have_text(A)
    press(page, 1)
    expect(paper).to_be_focused()

    # A silent disconnect and a reconnect in the same slot with RB held.
    page.evaluate("device.connected = false")
    page.wait_for_function("start => device.polls >= start + 2", arg=page.evaluate("device.polls"))
    page.evaluate("Object.assign(device, {connected:true, buttons:[5]})")
    hold(page, [5])
    expect(paper.locator("h1")).to_have_text(A)
    hold(page)
    press(page, 5)
    expect(paper.locator("h1")).to_have_text(B)
    page.screenshot(path=tmp_path / "novel-gamepad.png")
    exit_reader(page, 8, origin)
    expect(page.locator("#title")).to_have_text("河岸测绘手记")


def test_novel_paged_nested_back_jump_origin_and_direct_entry(survey):
    page, shelf = survey
    page.set_viewport_size({"width": 390, "height": 780})
    page.add_init_script(PAD)
    page.goto(shelf.reader + "?ch=1")
    expect(page.locator("#paper h1")).to_have_text(A)
    reveal_reader_tools(page)
    page.locator("#m-settings").click()
    page.locator("#reader-layout").select_option("paged")
    page.locator("#pace-open").click()
    counter = page.locator("#reader-pages output")
    first = counter.inner_text()
    hold(page)
    press(page, 0)
    expect(page.locator("#pace-dialog")).to_be_visible()
    expect(page.locator("#chapter-list [data-gamepad-selected]")).to_have_count(0)
    press(page, 15)
    assert counter.inner_text() == first
    press(page, 1)
    expect(page.locator("#pace-dialog")).not_to_be_visible()
    expect(page.locator("#m-sheet")).to_have_attribute("aria-hidden", "false")
    press(page, 15)
    assert counter.inner_text() == first
    press(page, 1)
    expect(page.locator("#m-sheet")).to_have_attribute("aria-hidden", "true")
    press(page, 15)
    expect(counter).to_have_text(re.compile(r"^2 /"))
    assert page.locator(".reader-flow").evaluate("flow => flow.scrollLeft") > 0
    hold(page, axes=(-0.9, 0))
    expect(counter).to_have_text(first)
    hold(page)

    reveal_reader_tools(page)
    page.locator("#toc-toggle").click()
    press(page, 5)
    expect(page.locator("#paper h1")).to_have_text(A)
    page.locator('[data-ch-idx="2"]').click()
    expect(page.locator("#paper h1")).to_have_text(B)
    expect(page.locator("#publication-back")).to_be_visible()
    expect(page.locator("#paper")).to_be_focused()
    press(page, 1)
    expect(page.locator("#paper h1")).to_have_text(A)
    expect(page.locator("#publication-back")).to_be_hidden()
    exit_reader(page, 1, shelf.base + "/novel_detail?key=" + shelf.key)
    expect(page.locator("#title")).to_have_text("河岸测绘手记")


def test_novel_reading_guide_keys_after_controller_back(survey):
    page, shelf = survey
    page.add_init_script(PAD)
    page.goto(shelf.reader + "?ch=1")
    expect(page.locator("#paper h1")).to_have_text(A)
    reveal_reader_tools(page)
    page.locator("#desktop-settings").click()
    page.locator("#novel-guide-mode").select_option("paragraph")
    hold(page)
    press(page, 1)
    expect(page.locator("#paper")).to_be_focused()
    picker = page.get_by_label("选择段落")
    before = int(picker.input_value())
    page.keyboard.press("ArrowDown")
    expect(picker).to_have_value(str(before + 1))


@pytest.fixture
def profiles(reader_browser, isolated_comic_library):
    base, page = reader_browser
    client, _ = isolated_comic_library
    archive = BytesIO()
    with ZipFile(archive, "w") as book:
        for n in range(6):
            book.writestr(f"01 Survey/{n}.png", chart(n))
        book.writestr("02 Appendix/0.png", chart(7))
        book.writestr("ComicInfo.xml", "<ComicInfo><Manga>YesAndRightToLeft</Manga></ComicInfo>")
    imported = client.post("/api/manga/import?filename=Profiles.cbz", data=archive.getvalue())
    assert imported.status_code == 201
    key = imported.json["key"]
    detail = base + "/manga_detail?" + urlencode({"source": "local_cbz", "id": key, "catalog": "local"})
    reader = base + "/manga_reader?" + urlencode({"source": "local_cbz", "cid": key, "title": "Profiles", "ch": 0})
    return page, detail, reader


@pytest.mark.parametrize("mode,forward,slot", [("scroll", 15, 1), ("paged", 14, 1), ("double", 14, 2)])
def test_manga_turn_actual_image_and_return(profiles, mode, forward, slot, tmp_path):
    page, detail, _ = profiles
    if mode == "paged":
        page.set_viewport_size({"width": 390, "height": 780})
    page.add_init_script(PAD)
    page.goto(detail)
    page.evaluate("mode => localStorage.setItem('manga_reader_settings', JSON.stringify({mode}))", mode)
    page.locator("#chapters .chap-item").first.click()
    expect(page).to_have_title("Profiles · 漫画阅读")
    page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth > 0")
    label = page.locator("#reader-page-label")
    hold(page)
    hold(page, [forward])
    expect(label).to_contain_text("2 /")
    image = page.locator(f"#manga-page-{slot}")
    expect(image).to_be_in_viewport()
    assert image.evaluate("img => img.decode().then(() => img.naturalWidth)") > 0
    if mode == "double":
        page.screenshot(path=tmp_path / "manga-gamepad.png")
    hold(page)
    hold(page, axes=(0.1, -0.9))
    expect(label).to_contain_text("1 /")
    hold(page)
    press(page, 5)
    expect(page.locator("#reader-chapter-label")).to_have_text("02 Appendix")
    press(page, 4)
    expect(page.locator("#reader-chapter-label")).to_have_text("01 Survey")
    exit_reader(page, 1, detail)
    expect(page.locator("#chapters .chap-item")).to_have_count(2)


def test_manga_panels_toggle_and_direct_entry(profiles):
    page, detail, reader = profiles
    page.add_init_script(PAD)
    page.goto(reader)
    page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth > 0")
    page.mouse.click(590, 385)
    page.locator(".toc-btn").click()
    page.locator("#open-page-marks").click()
    hold(page)
    press(page, 0)
    expect(page.locator("#manga-page-marks")).to_be_visible()
    expect(page.locator("#toc-list [data-gamepad-selected]")).to_have_count(0)
    press(page, 13)
    press(page, 5)
    press(page, 8)
    expect(page.locator("#manga-page-marks")).not_to_be_visible()
    expect(page.locator("#toc-panel")).to_have_class(re.compile("show"))
    press(page, 8)
    expect(page.locator("#stage")).to_be_focused()
    expect(page.locator("#reader-chapter-label")).to_have_text("01 Survey")
    expect(page.locator("#reader-page-label")).to_contain_text("1 /")

    page.locator("#settings-btn").focus()
    page.locator("#settings-btn").click()
    toggle = page.get_by_role("checkbox", name="手柄导航")
    toggle.uncheck()
    page.reload()
    page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth > 0")
    page.mouse.click(590, 385)
    page.locator("#settings-btn").click()
    expect(toggle).not_to_be_checked()
    assert page.evaluate("device.polls") == 0
    page.evaluate("device.buttons = [1]")
    toggle.check()
    hold(page, [1])
    expect(page.locator("#settings-panel")).to_be_visible()
    hold(page)
    press(page, 1)
    expect(page.locator("#settings-panel")).not_to_be_visible()
    exit_reader(page, 8, re.compile(r"/manga_detail\?"))
    target = parse_qs(urlsplit(page.url).query)
    assert target == {**parse_qs(urlsplit(detail).query), "title": ["Profiles"]}
    expect(page.locator("#chapters .chap-item")).to_have_count(2)


def test_controller_reactivation_and_manual_ltr_turn(profiles):
    page, _, reader = profiles
    page.add_init_script(PAD)
    page.goto(reader)
    page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth > 0")
    page.mouse.click(590, 385)
    page.locator("#settings-btn").click()
    page.locator('[data-mode="paged"]').click()
    page.locator('[data-direction="ltr"]').click()
    press(page, 1)
    page.locator("#auto-read-toggle").click()
    expect(page.locator("#auto-read-toggle")).to_have_attribute("aria-pressed", "true")
    label = page.locator("#reader-page-label")
    hold(page, axes=(0.8, 0.1))
    expect(label).to_contain_text("2 /")
    expect(page.locator("#auto-read-toggle")).to_have_attribute("aria-pressed", "false")
    # Repeated connection notifications must not fork the polling loop or replay a held stick.
    page.evaluate("""() => {
      for (let i = 0; i < 4; i++) window.dispatchEvent(new Event('gamepadconnected'));
    }""")
    assert page.evaluate("""async () => {
      const before = device.polls;
      for (let i = 0; i < 3; i++) await new Promise(requestAnimationFrame);
      return device.polls - before;
    }""") == 3
    expect(label).to_contain_text("2 /")
    hold(page)
    page.evaluate("""() => {
      window.dispatchEvent(new Event('blur'));
      device.buttons = [8];
      window.dispatchEvent(new Event('focus'));
    }""")
    hold(page, [8])
    expect(page).to_have_url(reader)
    hold(page)
    press(page, 14)
    expect(label).to_contain_text("1 /")


@pytest.mark.parametrize("api", ["undefined", "() => { throw new DOMException('Denied', 'SecurityError'); }"])
def test_unavailable_api_preserves_novel_keyboard(survey, api):
    page, shelf = survey
    page.add_init_script("Object.defineProperty(navigator, 'getGamepads', {value:" + api + "})")
    page.goto(shelf.reader + "?ch=1")
    expect(page.locator("#paper h1")).to_have_text(A)
    expect(page.locator("#reader-gamepad")).to_be_disabled()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#paper h1")).to_have_text(B)


def catalog_row(page, list_id, index):
    listing = page.locator("#" + list_id)
    row = listing.locator("[data-gamepad-selected]")
    expected = f"toc-chapter-{index}"
    expect(listing).to_be_focused()
    expect(listing).to_have_attribute("aria-activedescendant", expected)
    expect(row).to_have_id(expected)
    expect(row).to_be_in_viewport(ratio=0.9)
    assert row.evaluate("""el => {
      const box = el.getBoundingClientRect(), list = el.parentElement.getBoundingClientRect();
      const css = getComputedStyle(el);
      return box.top >= list.top - 1 && box.bottom <= list.bottom + 1 &&
          css.outlineStyle === 'solid' && parseFloat(css.outlineWidth) >= 2;
    }""")
    return row


@pytest.fixture
def station_log(reader_browser):
    base, page = reader_browser
    # Repeated headings make the rendered observation and chapter URL the proof of identity.
    content = "".join(f"第一章 {'潮位' if i % 2 else '校准'}\n测站记录 {i:04d}。\n" for i in range(1, 606))
    saved = page.request.post(base + "/api/books/import", params={"filename": "测站日志.txt"},
                              data=content.encode(), headers={"Content-Type": "text/plain"})
    assert saved.ok
    key = saved.json()["key"]
    book = page.request.get(f"{base}/api/books/{key}").json()
    assert len(book["chapters"]) == 605
    page.add_init_script(PAD)
    return page, f"{base}/reader/{key}", book["chapters"]


@pytest.mark.parametrize("width", [390, 1180])
def test_gamepad_novel_catalog_segment_cancel_and_confirm(station_log, width, tmp_path):
    page, reader, _ = station_log
    page.set_viewport_size({"width": width, "height": 780})
    url = reader + "?ch=200"
    page.goto(url)
    paper = page.locator("#paper")
    expect(paper).to_contain_text("测站记录 0200")
    hold(page)
    hold(page, [0])
    catalog_row(page, "chapter-list", 200)
    hold(page, [0])  # Opening press held across frames must not also activate the row.
    catalog_row(page, "chapter-list", 200)
    hold(page)
    press(page, 13)
    catalog_row(page, "chapter-list", 201)
    expect(page.locator("#chapter-list .ch")).to_have_count(200)
    hold(page, axes=(0.15, -0.9))
    catalog_row(page, "chapter-list", 200)
    hold(page)
    press(page, 12)
    catalog_row(page, "chapter-list", 199)
    page.screenshot(path=tmp_path / f"novel-catalog-{width}.png")
    press(page, 1)
    expect(paper).to_be_focused()
    expect(paper).to_contain_text("测站记录 0200")
    expect(page).to_have_url(url)
    expect(page.locator("#chapter-list")).not_to_have_attribute("aria-activedescendant", re.compile(".+"))
    if width == 390:
        expect(page.locator("#toc-toggle")).to_have_attribute("aria-expanded", "false")
    else:
        expect(page.locator("#chapter-list")).to_be_visible()

    press(page, 0)
    catalog_row(page, "chapter-list", 200)
    hold(page, axes=(0.2, 0.85))
    catalog_row(page, "chapter-list", 201)
    hold(page)
    press(page, 0)
    expect(paper).to_contain_text("测站记录 0201")
    expect(page.locator("#chapter-list .current")).to_have_attribute("data-ch-idx", "201")
    expect(paper).to_be_focused()


@pytest.mark.parametrize("width", [390, 1180])
def test_gamepad_novel_filtered_catalog_exact_match_and_editor(station_log, width):
    page, reader, chapters = station_log
    page.set_viewport_size({"width": width, "height": 780})
    page.goto(reader + "?ch=401")
    expect(page.locator("#paper")).to_contain_text("测站记录 0401")
    hold(page)
    press(page, 0)
    search = page.locator("#toc-search")
    search.fill("潮位")
    press(page, 0)
    press(page, 13)
    expect(search).to_be_focused()
    expect(search).to_have_value("潮位")
    expect(page.locator("#toc-chapter-401")).to_have_count(0)
    press(page, 1)
    press(page, 0)
    # The 201st match starts outside the filtered list's initially mounted segment.
    catalog_row(page, "chapter-list", 401)
    assert page.locator("#chapter-list .ch").count() <= 200
    press(page, 12)
    catalog_row(page, "chapter-list", 399)
    press(page, 13)
    catalog_row(page, "chapter-list", 401)
    press(page, 13)
    catalog_row(page, "chapter-list", 403)
    press(page, 0)
    expect(page.locator("#paper")).to_contain_text("测站记录 0403")
    expect(page.locator("#paper")).to_be_focused()
    assert parse_qs(urlsplit(page.locator("#chapter-list .current").get_attribute("href")).query)[
        "chapter_url"] == [chapters[402]["url"]]

    press(page, 0)
    search.fill("无此测站")
    press(page, 1)
    press(page, 0)
    expect(page.locator("#chapter-list")).to_be_focused()
    press(page, 13)
    press(page, 0)
    expect(page.locator("#chapter-list")).to_contain_text("无匹配章节")
    expect(page.locator("#chapter-list [data-gamepad-selected]")).to_have_count(0)
    press(page, 1)
    expect(page.locator("#paper")).to_be_focused()
    expect(page.locator("#paper")).to_contain_text("测站记录 0403")


@pytest.mark.parametrize("width", [390, 1180])
def test_gamepad_manga_catalog_filter_cancel_and_confirm(reader_browser, isolated_comic_library, width, tmp_path):
    base, page = reader_browser
    client, _ = isolated_comic_library
    archive = BytesIO()
    sheet = chart(1)
    with ZipFile(archive, "w") as book:
        for idx in range(35):
            prefix = "Profile" if idx % 3 == 0 else "Gauge"
            book.writestr(f"{idx:02d} {prefix}/1.png", sheet)
            book.writestr(f"{idx:02d} {prefix}/2.png", sheet)
    saved = client.post("/api/manga/import?filename=Stations.cbz", data=archive.getvalue())
    assert saved.status_code == 201
    key = saved.json["key"]
    chapters = client.get("/api/manga/local_cbz/" + key).json["chapters"]
    page.set_viewport_size({"width": width, "height": 780})
    page.add_init_script(PAD)
    url = base + "/manga_reader?" + urlencode({"source": "local_cbz", "cid": key, "ch": 24, "pg": 2})
    page.goto(url)
    expect(page.locator("#reader-chapter-label")).to_have_text("24 Profile")
    page.wait_for_function("document.querySelector('#manga-page-1')?.naturalWidth > 0")
    expect(page.locator("#reader-page-label")).to_contain_text("2 / 2")
    hold(page)
    reading_y = page.evaluate("scrollY")
    hold(page, [0])
    catalog_row(page, "toc-list", 24)
    hold(page)
    hold(page, axes=(0, -0.9))
    catalog_row(page, "toc-list", 23)
    hold(page)
    press(page, 1)
    expect(page.locator("#stage")).to_be_focused()
    expect(page.locator("#toc-panel")).not_to_have_class(re.compile(r"\bshow\b"))
    expect(page).to_have_url(url)
    assert abs(page.evaluate("scrollY") - reading_y) <= 1
    expect(page.locator("#reader-top")).to_have_class(re.compile(r"\bhidden\b"))

    press(page, 0)
    search = page.locator("#toc-search")
    search.fill("Profile")
    press(page, 0)
    press(page, 13)
    expect(search).to_be_focused()
    expect(page.locator("#reader-chapter-label")).to_have_text("24 Profile")
    press(page, 1)
    press(page, 0)
    catalog_row(page, "toc-list", 24)
    expect(page.locator("#toc-list .toc-item")).to_have_count(12)
    press(page, 13)
    row = catalog_row(page, "toc-list", 27)
    expect(row).to_contain_text("27 Profile")
    page.screenshot(path=tmp_path / f"manga-catalog-{width}.png")
    hold(page, axes=(0, 0.85))
    catalog_row(page, "toc-list", 30)
    # A controller rediscovered with A held cannot confirm the row until released.
    page.evaluate("device.connected = false")
    page.wait_for_function("start => device.polls >= start + 2", arg=page.evaluate("device.polls"))
    page.evaluate("Object.assign(device, {connected:true, buttons:[0]})")
    hold(page, [0])
    catalog_row(page, "toc-list", 30)
    expect(page.locator("#reader-chapter-label")).to_have_text("24 Profile")
    hold(page)
    press(page, 0)
    expect(page.locator("#reader-chapter-label")).to_have_text("30 Profile")
    expect(page.locator("#reader-page-label")).to_contain_text("1 / 2")
    assert parse_qs(urlsplit(page.url).query)["chapter_id"] == [chapters[30]["id"]]
    expect(page.locator("#stage")).to_be_focused()

    touch = page.context.new_cdp_session(page)
    touch.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    toolbar = page.locator("#reader-top")
    for hidden in (False, True):
        touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": width / 2, "y": 390}]})
        touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        if hidden:
            expect(toolbar).to_have_class(re.compile(r"\bhidden\b"))
        else:
            expect(toolbar).not_to_have_class(re.compile(r"\bhidden\b"))
        expect(page.locator("#toc-panel")).not_to_have_class(re.compile(r"\bshow\b"))


def test_gamepad_manga_catalog_during_initial_load(profiles):
    page, _, reader = profiles
    url = urlsplit(reader)
    key = parse_qs(url.query)["cid"][0]
    api = f"{url.scheme}://{url.netloc}/api/manga/local_cbz/{key}?catalog=local"
    details, images = [], []
    page.route(api, lambda route: details.append(route), times=1)
    page.route("**/chapter/*/urls?*", lambda route: images.append(route), times=1)
    page.add_init_script(PAD)
    page.goto(reader.replace("ch=0", "ch=1"))
    hold(page)
    hold(page, [0])
    expect(page.locator("#toc-list")).to_be_focused()
    expect(page.locator("#toc-list .toc-item")).to_have_count(0)
    assert len(details) == 1
    details[0].continue_()
    catalog_row(page, "toc-list", 1)
    hold(page, [0])
    catalog_row(page, "toc-list", 1)
    hold(page)
    press(page, 12)
    catalog_row(page, "toc-list", 0)
    press(page, 0)
    catalog_row(page, "toc-list", 0)
    assert len(images) == 1
    images[0].continue_()
    expect(page.locator("#reader-chapter-label")).to_have_text("02 Appendix")
    press(page, 0)
    expect(page.locator("#reader-chapter-label")).to_have_text("01 Survey")
    expect(page.locator("#stage")).to_be_focused()
