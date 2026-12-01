"""Real Chrome, generated contour sheets, and an isolated local CBZ library."""
import json
import math
import re
import time
from io import BytesIO
from urllib.parse import urlencode
from zipfile import ZipFile

from PIL import Image, ImageDraw, ImageFont
import pytest

expect = pytest.importorskip("playwright.sync_api").expect
CORNERS = [(38, 100, 108), (192, 104, 59), (92, 115, 68), (105, 83, 124)]
STATIONS = [(158, 64, 40), (42, 86, 120), (83, 107, 60), (129, 82, 106)]
PAPER = (244, 240, 220)


def survey_sheet(number):
    image = Image.new("RGB", (720, 900), PAPER)
    draw = ImageDraw.Draw(image)
    ink = "#253f40"

    def label(x, y, text, size, color=ink):
        draw.text((x, y), text, font=ImageFont.load_default(size=size), fill=color)

    label(48, 28, "FIELD NOTES    /    TOPOGRAPHY", 16)
    label(46, 54, "North ridge survey", 48)
    label(520, 76, f"SHEET   {number:02} / 04", 18)
    draw.rectangle((32, 128, 687, 780), fill="#e1e4cc", outline=ink, width=2)
    for x in range(52, 680, 40):
        draw.line((x, 130, x, 778), fill="#c7cebb")
    for y in range(150, 776, 40):
        draw.line((34, y, 685, y), fill="#c7cebb")
    for cx, cy, radius in [(229, 363, 167), (493, 593, 160), (523, 264, 94)]:
        for ring in range(14, radius, 9):
            curve = []
            for angle in range(361):
                a = math.radians(angle)
                r = ring * (1 + .11 * math.sin(3 * a) + .09 * math.cos(5 * a))
                curve.append((cx + r * math.cos(a), cy + r * math.sin(a) * .94))
            draw.line(curve, fill="#8b9269", width=2 if ring % 27 == 14 else 1)
    draw.line([(65, 774), (134, 705), (153, 626), (230, 569), (297, 538), (341, 462),
               (403, 413), (417, 357), (449, 328), (468, 225), (508, 131)],
              fill="#518a99", width=5)
    draw.line((648, 206, 648, 166), fill=ink, width=2)
    draw.polygon([(648, 158), (642, 177), (654, 177)], fill=ink)
    label(641, 134, "N", 16)
    draw.rectangle((338, 438, 382, 462), fill=PAPER)
    draw.rectangle((351, 445, 369, 455), fill=STATIONS[number - 1])
    draw.rectangle((377, 422, 497, 470), fill=PAPER)
    label(383, 424, f"BM {number + 6:02}", 19)
    label(383, 447, "183.42 m", 14)
    label(44, 801, "CONTOUR INTERVAL    5 m", 17)
    label(44, 838, "Local survey grid   /   synthetic field sheet", 16)
    draw.rectangle((498, 828, 653, 835), outline=ink, width=1)
    draw.rectangle((498, 828, 576, 835), fill=ink)
    label(496, 840, "0", 14)
    label(618, 840, "100 m", 14)
    for i, (x, y) in enumerate([(0, 0), (698, 0), (0, 878), (698, 878)]):
        draw.rectangle((x, y, x + 21, y + 21), fill=CORNERS[(i + number - 1) % 4])
    data = BytesIO()
    image.save(data, "PNG")
    return data.getvalue()


@pytest.fixture(name="atlas")
def survey_atlas(isolated_comic_library, reader_browser):
    client, _ = isolated_comic_library
    base, page = reader_browser
    archive = BytesIO()
    with ZipFile(archive, "w") as book:
        for n in range(1, 5):
            book.writestr(f"北岭测线/{n}.png", survey_sheet(n))
        book.writestr("ComicInfo.xml", "<ComicInfo><Manga>YesAndRightToLeft</Manga></ComicInfo>")
    imported = client.post("/api/manga/import?filename=survey.cbz", data=archive.getvalue())
    assert imported.status_code == 201
    errors, images = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type in ("error", "warning") else None)
    def record_image(request):
        if request.resource_type == "image" or "/img/" in request.url or "/proxy?" in request.url or request.url in images:
            images.append(request.url)

    page.on("request", record_image)

    def open_book(mode, width=1180, pg=1, mobile=False):
        page.set_viewport_size({"width": width, "height": 820})
        if mobile:
            # Expose Chrome's touch event handlers before the paged view mounts.
            cdp = page.context.new_cdp_session(page)
            cdp.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=820, deviceScaleFactor=1, mobile=True))
            cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
        prefs = json.dumps({"mode": mode, "prefetchPages": 0})
        page.add_init_script("localStorage.manga_reader_settings ??= " + json.dumps(prefs))
        query = urlencode(dict(source="local_cbz", cid=imported.json["key"], ch=0, pg=pg, title="北岭测绘手记"))
        page.goto(base + "/manga_reader?" + query)
        expect(page).to_have_title("北岭测绘手记 · 漫画阅读")
        page.wait_for_function("document.querySelector('#stage img')?.naturalWidth === 720")
        expect(page.locator("#magnifier-toggle")).to_have_attribute("aria-pressed", "false")
        return page, images

    yield open_book
    assert errors == []


def settings(page):
    if "hidden" in page.locator("#reader-top").get_attribute("class").split():
        page.mouse.click(page.viewport_size["width"] / 2, page.viewport_size["height"] / 2)
    page.get_by_role("button", name="阅读设置").click()


def toggle_lens(page):
    settings(page)
    page.get_by_role("button", name="局部放大镜").click()


def point(box, x, y):
    return (box["x"] + box["width"] * x / 720, box["y"] + box["height"] * y / 900)


def lens_pixel(page, dx=0, dy=0):
    # Sample the composited viewport (works even if the source canvas is tainted).
    lens = page.locator("#reader-lens canvas")
    expect(lens).to_be_visible()
    box = lens.bounding_box()
    with Image.open(BytesIO(page.screenshot())) as shot:
        return shot.getpixel((round(box["x"] + box["width"] / 2 + dx),
                              round(box["y"] + box["height"] / 2 + dy)))[:3]


def test_magnification_center_corners_release_and_requests(atlas, tmp_path):
    page, requests = atlas("paged", width=940)
    img = page.locator(".page-img")
    initial_box = img.bounding_box()
    initial_requests = requests.copy()
    assert img.evaluate("img => img.currentSrc") in initial_requests
    toggle_lens(page)
    # Hide the controls by a normal short click at the center.
    page.mouse.click(470, 410)
    top = page.locator("#reader-top")
    expect(top).to_have_class("reader-top hidden")
    middle = point(initial_box, 360, 450)
    page.mouse.move(*middle)
    page.mouse.down()
    assert lens_pixel(page) == STATIONS[0]
    # The station is 19 source pixels wide. At this offset a 1x crop would
    # already show paper, but the 2.5x crop still shows the station.
    ratio = initial_box["width"] / 720
    assert lens_pixel(page, 16 * ratio) == STATIONS[0]
    assert lens_pixel(page, -30 * ratio) == PAPER
    matte = page.locator("#reader-lens canvas").evaluate("c => getComputedStyle(c).backgroundColor")
    background = tuple(map(int, re.findall(r"\d+", matte)))
    for xy, color in zip([(3, 3), (716, 3), (3, 896), (716, 896)], CORNERS):
        page.mouse.move(*point(initial_box, *xy))
        assert lens_pixel(page) == color
        # Three source pixels inside the edge: a sample twenty output pixels
        # farther outward must be clipped, not filled by shifting the crop.
        assert lens_pixel(page, -20 if xy[0] < 360 else 20) == background
    # The public showcase contains only generated artwork and the reader UI.
    page.mouse.move(*point(initial_box, 406, 446))
    page.screenshot(path=tmp_path / "survey-magnifier.png")
    page.mouse.move(*middle)
    page.mouse.up()
    expect(page.locator("#reader-lens")).to_be_hidden()
    expect(top).to_have_class("reader-top hidden")
    expect(page.locator("#reader-page-label")).to_contain_text("1 / 4")
    assert img.bounding_box() == initial_box
    assert requests == initial_requests
    page.mouse.click(470, 410)
    expect(top).not_to_have_class("reader-top hidden")


def test_drag_between_rtl_leaves_and_disable(atlas):
    page, requests = atlas("double")
    leaves = page.locator(".page-view.double img")
    expect(leaves).to_have_count(2)
    boxes = [leaf.bounding_box() for leaf in leaves.all()]
    assert boxes[0]["x"] > boxes[1]["x"]
    initial_requests = requests.copy()
    toggle_lens(page)
    x, y = point(boxes[0], 360, 450)
    page.mouse.move(x - 16, y)
    page.mouse.down()
    page.mouse.move(x, y)
    assert lens_pixel(page) == STATIONS[0]
    page.mouse.move(*point(boxes[1], 360, 450))
    assert lens_pixel(page) == STATIONS[1]
    page.mouse.up()
    expect(page.locator("#reader-lens")).to_be_hidden()
    expect(page.locator("#reader-page-label")).to_have_text("1 / 2 屏 · 原第 1 页")
    assert [leaf.bounding_box() for leaf in leaves.all()] == boxes
    assert requests == initial_requests
    toggle_lens(page)
    page.locator(".page-zone.left").click()
    expect(page.locator("#reader-page-label")).to_have_text("2 / 2 屏 · 原第 3 页")


def test_cross_origin_sheet_and_page_replacement(atlas, reader_browser):
    _, page = reader_browser
    origin = "http://survey.invalid/chart.png"
    # Simulate an ordinary CDN <img> without CORS. Both routes finish locally.
    def remote_sheet(route):
        payload = route.fetch().json()
        payload["images"][0] = {"url": origin, "local": False}
        route.fulfill(json=payload)

    page.route("**/chapter/*/urls?*", remote_sheet)
    page.route(origin, lambda r: r.fulfill(content_type="image/png", body=survey_sheet(1)))
    page, requests = atlas("paged")
    assert requests.count(origin) == 1
    initial_requests = requests.copy()
    toggle_lens(page)
    page.mouse.move(*point(page.locator(".page-img").bounding_box(), 360, 450))
    page.mouse.down()
    assert lens_pixel(page) == STATIONS[0]
    assert requests == initial_requests
    page.keyboard.press("PageDown")
    expect(page.locator("#reader-lens")).to_be_hidden()
    page.mouse.up()
    expect(page.locator("#reader-page-label")).to_have_text("2 / 4 页")


def touch_input(page):
    cdp = page.context.new_cdp_session(page)

    def touch(kind, *points, timestamp=None):
        event = {"type": "touch" + kind, "touchPoints": [
            {"id": i, "x": x, "y": y} for i, (x, y) in enumerate(points, 1)]}
        if timestamp is not None:
            event["timestamp"] = timestamp
        cdp.send("Input.dispatchTouchEvent", event)
    return touch


def test_touch_hold_swipe_cancel_and_small_toolbar_hotspot(atlas):
    page, requests = atlas("paged", width=390, pg=2, mobile=True)
    toggle_lens(page)
    page.mouse.click(195, 410)
    touch = touch_input(page)
    top = page.locator("#reader-top")
    label = page.locator("#reader-page-label")
    initial_requests = requests.copy()
    touch("Start", (300, 410))
    expect(page.locator("#reader-lens")).to_be_visible()
    touch("Move", point(page.locator(".page-img").bounding_box(), 360, 450))
    assert lens_pixel(page) == STATIONS[1]
    touch("End")
    expect(page.locator("#reader-lens")).to_be_hidden()
    expect(label).to_have_text("2 / 4 页")
    expect(top).to_have_class("reader-top hidden")
    touch("Start", (195, 410))
    expect(page.locator("#reader-lens")).to_be_visible()
    touch("Cancel")
    expect(page.locator("#reader-lens")).to_be_hidden()
    assert requests == initial_requests
    for x, show in [(245, False), (195, True)]:
        touch("Start", (x, 410))
        touch("End")
        assert ("hidden" not in top.get_attribute("class").split()) == show
    toggle_lens(page)
    touch("Start", (300, 410))
    touch("Move", (130, 418))
    touch("End")
    expect(label).to_have_text("1 / 4 页")  # Right-opening atlas.
    touch("Start", (42, 410))
    touch("End")
    expect(label).to_have_text("2 / 4 页")


@pytest.mark.parametrize("queued_move", [False, True], ids=["immediate", "queued"])
def test_scroll_zoom_and_quick_pan(atlas, queued_move):
    page, _ = atlas("scroll", width=390, mobile=True)
    settings(page)
    page.get_by_role("button", name="放大", exact=True).click()
    page.get_by_role("button", name="局部放大镜").click()
    touch = touch_input(page)
    page.evaluate("document.addEventListener('scrollend', () => window.panEnded = true, {once:true})")
    # A 110 ms swipe can reach the renderer after its long-press timer. Keep
    # the sampled input times independent of scheduling between CDP calls.
    start = time.time() - 0.110
    touch("Start", (180, 618), timestamp=start)
    if queued_move:
        expect(page.locator("#reader-lens")).to_be_visible()
    touch("Move", (180, 470), timestamp=start + 0.045)
    touch("Move", (180, 315), timestamp=start + 0.085)
    touch("End", timestamp=start + 0.110)
    page.wait_for_function("window.panEnded && scrollY > 100")
    img = page.locator("#manga-page-1")
    img.scroll_into_view_if_needed()
    img.evaluate("img => img.decode()")
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    box = img.bounding_box()
    assert box["width"] == pytest.approx(390 * 1.15, abs=1)
    touch("Start", point(box, 360, 450))
    assert lens_pixel(page) == STATIONS[1]
    y = page.evaluate("scrollY")
    touch("Move", point(box, 390, 480))
    touch("End")
    assert page.evaluate("scrollY") == y
    expect(page.locator("#reader-lens")).to_be_hidden()
    expect(page.locator("#zoom-val")).to_have_text("115%")
    toggle_lens(page)
    y = page.evaluate("scrollY")
    touch("Start", (180, 600))
    touch("Move", (180, 430))
    touch("End")
    page.wait_for_function("before => scrollY > before + 20", arg=y)


@pytest.mark.parametrize("lens", ["off", "enabled", "holding"])
def test_pinch_zoom_preserves_page(atlas, lens):
    page, _ = atlas("paged", width=390, pg=2, mobile=True)
    if lens != "off":
        toggle_lens(page)
    touch = touch_input(page)
    if lens == "holding":
        touch("Start", (160, 410))
        expect(page.locator("#reader-lens")).to_be_visible()
    touch("Start", (160, 410), (230, 410))
    for distance in [50, 70, 95, 125]:
        touch("Move", (195 - distance, 410), (195 + distance, 410))
    touch("End")
    page.wait_for_function("visualViewport.scale > 1.25")
    expect(page.locator("#reader-lens")).to_be_hidden()
    expect(page.locator("#reader-page-label")).to_have_text("2 / 4 页")


def test_wide_hotspot_and_cancelled_seek_preserve_the_visible_page(atlas):
    page, _ = atlas("paged", width=1180)
    top = page.locator("#reader-top")
    page.mouse.click(590 + 52, 410)
    expect(top).to_have_class("reader-top hidden")
    page.mouse.click(590, 410)
    expect(top).to_have_class("reader-top")
    slider = page.get_by_role("slider", name="阅读进度")
    # A layout refresh while dragging must preserve the preview. Cancelling restores the
    # actual page and discards a trailing change event from the cancelled interaction.
    slider.evaluate("""el => {
        el.value = '3';
        el.dispatchEvent(new Event('input', {bubbles:true}));
        syncReaderProgress();
    }""")
    expect(slider).to_have_value("3")
    expect(slider).to_have_attribute("aria-valuetext", "3 / 4 页")
    slider.dispatch_event("pointercancel")
    slider.dispatch_event("change")
    expect(slider).to_have_value("1")
    expect(slider).to_have_attribute("aria-valuetext", "1 / 4 页")
    slider.focus()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#reader-page-label")).to_have_text("2 / 4 页")


def test_double_page_resume_labels_the_exact_leaf(atlas):
    page, _ = atlas("double", width=1180, pg=4)
    page.mouse.click(590, 410)
    label = page.locator("#reader-page-label")
    expect(label).to_have_text("2 / 2 屏 · 原第 4 页")
    slider = page.get_by_role("slider", name="阅读进度")
    expect(slider).to_have_attribute("aria-valuetext", "2 / 2 屏 · 原第 4 页")
    slider.evaluate("""el => {
        el.value = '1';
        el.dispatchEvent(new Event('input', {bubbles:true}));
    }""")
    expect(label).to_have_text("1 / 2 屏 · 原第 1 页")
    slider.dispatch_event("pointercancel")
    expect(label).to_have_text("2 / 2 屏 · 原第 4 页")
