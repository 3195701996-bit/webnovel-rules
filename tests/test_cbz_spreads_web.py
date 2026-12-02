"""Browser regressions for inferred spreads in locally imported survey atlases."""
from io import BytesIO
from threading import Event
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image, ImageDraw
import pytest

expect = pytest.importorskip("playwright.sync_api").expect


def chart(number):
    width = 240 if number in (3, 6, 9) else 120
    image = Image.new("RGB", (width, 180), "#eef3ed")
    draw = ImageDraw.Draw(image)
    for x in range(20, width, 20):
        draw.line((x, 0, x, 179), fill="#c2d2d3")
    for y in range(20, 180, 20):
        draw.line((0, y, width, y), fill="#c2d2d3")
    draw.line([(8, 110), (width // 2, 40 + number * 8), (width - 9, 96)], fill="#215461", width=3)
    draw.rectangle((width // 2 - 16, 72, width // 2 + 16, 108), fill=(20 * number, 130, 72))
    draw.text((12, 12), f"Tide survey {number}", fill="#183440")
    draw.rectangle((0, 0, 7, 179), fill="red")
    draw.rectangle((width - 8, 0, width - 1, 179), fill="blue")
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def settings_choice(page, button_name):
    top = page.locator("#reader-top")
    if "hidden" in top.get_attribute("class").split():
        size = page.viewport_size
        page.mouse.click(size["width"] / 2, size["height"] / 2)
    top.locator("#settings-btn").click()
    page.locator("#settings-panel").get_by_role("button", name=button_name, exact=True).click()
    top.locator("#settings-btn").click()


@pytest.fixture
def imported_atlas(isolated_comic_library, reader_browser, monkeypatch):
    base, page = reader_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def import_book(explicit_false=False, appendix=False, hold_detail=False):
        originals = [chart(n) for n in range(1, 11 if appendix else 8)]
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            for number, png in enumerate(originals, 1):
                folder = "Tide survey" if number <= 7 else "Water levels"
                archive.writestr(f"{folder}/{number:02}.png", png)
            if explicit_false:
                archive.writestr("ComicInfo.xml", '<ComicInfo><Pages><Page Image="5" DoublePage="false" Bookmark="Datum"/>'
                                 '</Pages></ComicInfo>')
        raw = output.getvalue()
        page.goto(base + "/library")
        page.get_by_label("导入 TXT、EPUB 或 CBZ").set_input_files({
            "name": "潮位测量图册.cbz", "mimeType": "application/vnd.comicbook+zip", "buffer": raw,
        })
        more = page.get_by_role("button", name="更多操作")
        if hold_detail:
            from app import app
            entered, release = Event(), Event()
            detail = app.view_functions["manga.api_manga_detail"]
            def delayed_detail(**args):
                entered.set()
                assert release.wait(15)
                return detail(**args)
            monkeypatch.setitem(app.view_functions, "manga.api_manga_detail", delayed_detail)
            page.expose_function("surveyDetailRequested", entered.is_set)
            try:
                page.get_by_role("link", name="打开作品").click()
                page.wait_for_function("() => window.surveyDetailRequested()")
                expect(more).to_be_disabled()
            finally:
                release.set()
        else:
            page.get_by_role("link", name="打开作品").click()
        more.click()
        return page, raw, originals

    yield import_book
    assert errors == []


def download_cbz(page, label):
    link = page.get_by_role("dialog", name="更多操作").get_by_role("link", name=label, exact=True)
    with page.expect_download() as saved:
        link.click()
    assert saved.value.failure() is None
    assert saved.value.suggested_filename.lower().endswith(".cbz")
    return saved.value.path().read_bytes()


@pytest.fixture
def atlas(imported_atlas):
    def open_atlas(explicit_false=False):
        page, raw, originals = imported_atlas(explicit_false)
        assert download_cbz(page, "保存原 CBZ") == raw
        page.get_by_role("dialog", name="更多操作").get_by_role("button", name="关闭", exact=True).click()
        page.locator("#chapters").get_by_role("button", name="Tide survey", exact=False).click()
        expect(page).to_have_title("潮位测量图册 · 漫画阅读")
        page.locator("#stage .img-wrap img").first.wait_for()
        settings_choice(page, "双页")
        return page, originals

    return open_atlas


@pytest.mark.parametrize("explicit_false", [False, True], ids=["new-comicinfo", "existing-comicinfo"])
def test_download_portable_spread_marks_and_untouched_original(imported_atlas, explicit_false):
    page, raw, originals = imported_atlas(explicit_false, appendix=True)
    marked = download_cbz(page, "导出跨页标记版 CBZ")
    assert download_cbz(page, "保存原 CBZ") == raw

    # Read the downloaded archive as a third-party consumer, without the library DB.
    with ZipFile(BytesIO(marked)) as archive:
        assert archive.testzip() is None
        assert archive.namelist().count("ComicInfo.xml") == 1
        names = sorted(name for name in archive.namelist() if name.lower().endswith(".png"))
        assert [archive.read(name) for name in names] == originals
        root = ElementTree.fromstring(archive.read("ComicInfo.xml"))
    assert root.tag == "ComicInfo"
    pages = root.findall("./Pages/Page")
    by_index = {int(entry.attrib["Image"]): entry for entry in pages}
    assert len(by_index) == len(pages)
    assert all(0 <= index < len(originals) for index in by_index)
    spreads = {index for index, entry in by_index.items()
               if entry.get("DoublePage", "").lower() in ("true", "1")}
    # P9 is the second leaf of a separate chapter but Image is archive-global.
    assert spreads == ({2, 8} if explicit_false else {2, 5, 8})
    if explicit_false:
        assert by_index[5].attrib["DoublePage"].lower() in ("false", "0")
        assert by_index[5].attrib["Bookmark"] == "Datum"


def assert_screen(page, originals, numbers, label):
    """Check the original PNGs in physical left-to-right order on this screen."""
    expect(page.locator("#reader-page-label")).to_have_text(label)
    images = page.locator(".page-view img")
    expect(images).to_have_count(len(numbers))
    positions = []
    for img in images.all():
        img.evaluate("img => img.decode()")
        expect(img).to_be_in_viewport(ratio=0.99)
        bounds = img.bounding_box()
        positions.append((bounds["x"], bounds["width"], img))
    positions.sort(key=lambda item: item[0])
    for i, (left, width, img) in enumerate(positions):
        number = numbers[i]
        response = page.request.get(img.evaluate("img => img.currentSrc"))
        assert response.ok
        assert response.body() == originals[number - 1], f"expected source PNG for page {number}"
        if i + 1 < len(positions):
            assert left + width <= positions[i + 1][0] + 0.5, "paired pages overlap"


def turn(page, name="下一页"):
    page.locator(".page-view").get_by_role("button", name=name, exact=True).click()


def assert_full_chart(image):
    # Both colored survey margins must survive composition, including on mobile.
    with Image.open(BytesIO(image.screenshot())) as rendered:
        assert rendered.width * 180 == pytest.approx(rendered.height * 240, rel=0.01)
        assert rendered.getpixel((3, rendered.height // 2))[:3] == (255, 0, 0)
        assert rendered.getpixel((rendered.width - 4, rendered.height // 2))[:3] == (0, 0, 255)


@pytest.mark.parametrize("explicit_false", [False, True], ids=["unmarked", "explicit-false"])
def test_desktop_pairs_and_originals(atlas, explicit_false):
    page, originals = atlas(explicit_false)
    total = 4 if explicit_false else 5
    assert_screen(page, originals, [1, 2], f"1 / {total} 屏 · 原第 1 页")
    turn(page)
    assert_screen(page, originals, [3], f"2 / {total} 屏 · 原第 3 页")
    assert_full_chart(page.locator(".page-view img"))
    turn(page)
    assert_screen(page, originals, [4, 5], f"3 / {total} 屏 · 原第 4 页")
    turn(page, "上一页")
    assert_screen(page, originals, [3], f"2 / {total} 屏 · 原第 3 页")
    turn(page)
    turn(page)
    if explicit_false:
        assert_screen(page, originals, [6, 7], "4 / 4 屏 · 原第 6 页")
    else:
        assert_screen(page, originals, [6], "4 / 5 屏 · 原第 6 页")
        turn(page)
        assert_screen(page, originals, [7], "5 / 5 屏 · 原第 7 页")
    expect(page.locator(".page-view").get_by_role("button", name="下一页")).to_be_disabled()


def test_direction_and_resize_keep_original_leaf_anchor(atlas):
    page, originals = atlas()
    turn(page)
    assert_screen(page, originals, [3], "2 / 5 屏 · 原第 3 页")
    page.set_viewport_size({"width": 390, "height": 770})
    assert_screen(page, originals, [3], "3 / 7 页")
    page.mouse.move(1, 1)
    assert_full_chart(page.locator(".page-view img"))
    turn(page)
    assert_screen(page, originals, [4], "4 / 7 页")
    with page.expect_response(lambda r: urlsplit(r.url).path == "/api/manga/history"
                              and r.request.method == "POST" and r.request.post_data_json["pos"].endswith(" P5")) as write:
        turn(page)
    assert write.value.ok
    assert_screen(page, originals, [5], "5 / 7 页")

    # P5 is the second original in desktop screen 3. Switching direction moves
    # the physical pages left/right without choosing P4 as the new reading anchor.
    page.set_viewport_size({"width": 1180, "height": 770})
    assert_screen(page, originals, [4, 5], "3 / 5 屏 · 原第 5 页")
    for choice, order in [("左开", [4, 5]), ("右开", [5, 4]), ("按原书", [4, 5])]:
        settings_choice(page, choice)
        assert_screen(page, originals, order, "3 / 5 屏 · 原第 5 页")

    # Reenter through the normal reader URL without a page override; the
    # isolated Flask history must restore the leaf, even across another reflow.
    parts = urlsplit(page.url)
    query = [(key, value) for key, value in parse_qsl(parts.query) if key != "pg"]
    page.goto(urlunsplit(parts._replace(query=urlencode(query))))
    assert_screen(page, originals, [4, 5], "3 / 5 屏 · 原第 5 页")
    page.set_viewport_size({"width": 390, "height": 770})
    assert_screen(page, originals, [5], "5 / 7 页")


@pytest.mark.parametrize("width", [1280, 390])
def test_more_actions_becomes_available_with_delayed_book_details(imported_atlas, reader_browser, tmp_path, width):
    _, browser_page = reader_browser
    browser_page.set_viewport_size({"width": width, "height": 790})
    console_errors = []
    browser_page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    page, raw, _ = imported_atlas(explicit_false=True, hold_detail=True)
    assert "/manga_detail" in page.url
    assert "漫画详情" in page.title()
    dialog = page.get_by_role("dialog", name="更多操作")
    expect(dialog).to_be_visible()
    original = dialog.get_by_role("link", name="保存原 CBZ")
    marked = dialog.get_by_role("link", name="导出跨页标记版 CBZ")
    expect(marked).to_be_in_viewport()
    first, second = original.bounding_box(), marked.bounding_box()
    assert first["height"] >= 44 and first["y"] + first["height"] <= second["y"]
    page.screenshot(path=tmp_path / "cbz-export-actions.png")
    assert download_cbz(page, "保存原 CBZ") == raw
    assert console_errors == []


def edit_pair(page, first, action, side=None):
    top = page.locator("#reader-top")
    if "hidden" in top.get_attribute("class").split():
        size = page.viewport_size
        page.mouse.click(size["width"] / 2, size["height"] / 2)
    top.locator("#settings-btn").click()
    page.get_by_role("button", name="拼接相邻半页").click()
    dialog = page.get_by_role("dialog", name="拼接相邻半页")
    dialog.get_by_label("起始原页").fill(str(first))
    if side:
        dialog.get_by_label("原页排列").select_option(side)
    dialog.get_by_role("button", name=action).click()
    expect(dialog).not_to_be_visible()


def verify_seam(img, order):
    img.evaluate("el => el.decode()")
    with Image.open(BytesIO(img.screenshot())) as frame:
        w, h = frame.size
        for fraction, n in zip((.25, .75), order):
            rgb = frame.getpixel((round(w * fraction), h // 2))
            assert rgb[:3] == (20 * n, 130, 72)
        assert frame.getpixel((w // 2 - 3, h // 2))[:3] == (0, 0, 255)
        assert frame.getpixel((w // 2 + 3, h // 2))[:3] == (255, 0, 0)


def test_explicit_halves_remain_one_screen_in_both_orders_and_export(atlas, tmp_path):
    page, originals = atlas()
    page.set_viewport_size({"width": 390, "height": 770})
    assert_screen(page, originals, [1], "1 / 7 页")
    for n in range(2, 6):
        turn(page)
        assert_screen(page, originals, [n], f"{n} / 7 页")
    assert_screen(page, originals, [5], "5 / 7 页")
    edit_pair(page, 4, "保存拼接", "left")
    img = page.locator(".page-view img")
    expect(page.locator("#reader-page-label")).to_have_text("4 / 6 页 · 原第 5 页")
    verify_seam(img, [4, 5])
    page.screenshot(path=tmp_path / "phone-p4-p5.png")
    parts = urlsplit(page.url)
    query = dict(parse_qsl(parts.query), pg="5")
    page.goto(urlunsplit(parts._replace(query=urlencode(query))))
    expect(page.locator("#reader-page-label")).to_have_text("4 / 6 页 · 原第 5 页")
    verify_seam(img, [4, 5])
    base = img.evaluate("el => el.currentSrc").split("/chapter/")[0]
    original = page.request.get(base + "/original").body()
    page.set_viewport_size({"width": 1180, "height": 770})
    expect(page.locator("#reader-page-label")).to_have_text("3 / 5 屏 · 原第 5 页")
    settings_choice(page, "右开")
    verify_seam(img, [4, 5])
    edit_pair(page, 4, "保存拼接", "right")
    verify_seam(img, [5, 4])
    page.screenshot(path=tmp_path / "desktop-p5-p4.png")
    turn(page)
    assert_screen(page, originals, [6], "4 / 5 屏 · 原第 6 页")
    turn(page, "上一页")
    verify_seam(img, [5, 4])
    output = page.request.get(base + "/spread-cbz")
    assert output.ok
    (tmp_path / "survey-joined.cbz").write_bytes(output.body())
    (tmp_path / "survey-original.cbz").write_bytes(original)
    with ZipFile(BytesIO(output.body())) as book:
        pages = sorted(n for n in book.namelist() if n.endswith(".png"))
        assert len(pages) == 6
        with Image.open(book.open(pages[3])) as joined:
            assert joined.size == (240, 180)
            assert [joined.getpixel((x, 90))[:3] for x in (60, 180)] == [(100, 130, 72), (80, 130, 72)]
        assert [book.read(pages[i]) for i in (0, 1, 2, 4, 5)] == [originals[i] for i in (0, 1, 2, 5, 6)]
        xml = ElementTree.fromstring(book.read("ComicInfo.xml"))
        assert [int(n.get("Image")) for n in xml.findall("Pages/Page") if n.get("DoublePage") == "true"] == [2, 3, 4]
    page.set_viewport_size({"width": 390, "height": 770})
    expect(page.locator("#reader-page-label")).to_contain_text("/ 6 页")
    settings_choice(page, "滚动")
    scroll_image = page.locator('#stage img[src*="/half-spread/"]')
    scroll_image.evaluate("el => el.scrollIntoView({block: 'center', behavior: 'instant'})")
    verify_seam(scroll_image, [5, 4])
    edit_pair(page, 4, "拆开两页")
    settings_choice(page, "单页")
    assert page.request.get(base + "/original").body() == original
    expect(page.locator("#reader-page-label")).to_contain_text("/ 7 页")
