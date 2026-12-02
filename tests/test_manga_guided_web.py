"""Chrome, an imported CBZ, and the production panel endpoint in a temporary library."""
import json
import os
import re
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw

expect = pytest.importorskip("playwright.sync_api").expect
COLORS = ["#c99c5e", "#6d939b", "#749069", "#ad7886"]
RECTS = [(4, 4, 395, 165), (4, 186, 115, 352), (136, 186, 255, 352), (276, 186, 395, 352)]


def sheet(number):
    im = Image.new("RGB", (400, 360), "#fff")
    draw = ImageDraw.Draw(im)
    for i, (x, y, right, bottom) in enumerate(RECTS if number < 3 else [(4, 4, 395, 352)]):
        draw.rectangle((x, y, right, bottom), fill=COLORS[(i + number - 1) % 4], outline="#282628", width=2)
        draw.ellipse((x + 12, y + 9, x + 32, y + 29), fill="#f7dfae")
        draw.polygon([(x + 2, bottom - 5), (x + 40, bottom - 36),
                      (right - 2, bottom - 12), (right - 2, bottom - 2)], fill="#474a50")
        draw.text((x + 4, bottom - 17), f"COAST / {number}.{i + 1}", fill="white")
    out = BytesIO()
    im.resize((1200, 1080)).save(out, "PNG")
    return out.getvalue()


@pytest.fixture
def open_comic(isolated_comic_library, reader_browser):
    client, _ = isolated_comic_library
    base, page = reader_browser
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))

    def open_pages(mode, width, files=None, *, rtl=False):
        images = files or [sheet(i) for i in range(1, 4)]
        archive = BytesIO()
        with ZipFile(archive, "w") as cbz:
            for i, raw in enumerate(images, 1):
                cbz.writestr(f"沿岸/{i:02}.png", raw)
            if rtl:
                cbz.writestr("ComicInfo.xml", "<ComicInfo><Manga>YesAndRightToLeft</Manga></ComicInfo>")
        result = client.post("/api/manga/import?filename=coast.cbz", data=archive.getvalue())
        assert result.status_code == 201
        key = result.json["key"]
        page.set_viewport_size({"width": width, "height": 780})
        if width < 600:
            cdp = page.context.new_cdp_session(page)
            cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
        prefs = json.dumps({"mode": mode, "prefetchPages": 0})
        page.add_init_script("localStorage.manga_reader_settings ??= " + json.dumps(prefs))
        requests = []
        page.on("request", lambda req: requests.append(req))
        url = base + "/manga_reader?" + urlencode({"source": "local_cbz", "cid": key, "ch": 0, "title": "沿岸"})
        page.goto(url)
        page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth > 0 && !loading")
        return page, requests

    yield open_pages
    assert not errors


def controls(page):
    if "hidden" in page.locator("#reader-top").get_attribute("class").split():
        page.mouse.click(page.viewport_size["width"] / 2, page.viewport_size["height"] / 2)


def settings(page):
    controls(page)
    page.get_by_role("button", name="阅读设置").click()


def start(page):
    settings(page)
    page.get_by_role("button", name="逐格导读").click()


def panel(page, number, index, color=None):
    expect(page.locator(".page-ind")).to_have_text(f"原第 {number} 页 · 第 {index} / 4 格")
    image = page.locator(".guided-crop img")
    expect(image).to_have_id(f"manga-page-{number - 1}")
    if color:
        # Sample the composited viewport rather than a second drawing of the source.
        box = page.locator(".guided-crop").bounding_box()
        page.mouse.move(1, 1)
        with Image.open(BytesIO(page.screenshot())) as frame:
            assert frame.getpixel((round(box["x"] + box["width"] / 2),
                                   round(box["y"] + box["height"] / 2)))[:3] == tuple(bytes.fromhex(color[1:]))


def shot(page, name):
    dest = os.environ.get("WR_PANEL_SCREENSHOTS")
    if dest:
        if "hidden" not in page.locator("#reader-bottom").get_attribute("class").split():
            page.wait_for_function("getComputedStyle(document.getElementById('reader-bottom')).opacity === '1'")
        page.screenshot(path=str(Path(dest) / (name + ".png")))


def edge(page, side):
    zone = page.locator(".page-zone." + side)
    box = zone.bounding_box()
    point = {"x": box["width"] / 2, "y": box["height"] * .4}
    if page.viewport_size["width"] < 600:
        cdp = page.context.new_cdp_session(page)
        try:
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [
                {"x": box["x"] + point["x"], "y": box["y"] + point["y"]}]})
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        finally:
            cdp.detach()
    else:
        zone.click(position=point)


@pytest.mark.parametrize("mode,width,rtl", [("scroll", 390, False), ("double", 1280, True)])
def test_panel_turns_original_pixels_progress_and_return(open_comic, mode, width, rtl):
    page, requests = open_comic(mode, width, rtl=rtl)
    src = page.locator("#manga-page-0").evaluate("img => img.currentSrc")
    page.locator("#manga-page-0").evaluate("img => window.enteredWith = img")
    orig_requests = sum(r.url == src for r in requests)
    start(page)
    panel(page, 1, 1, COLORS[0])
    assert page.locator("#manga-page-0").evaluate("img => img === window.enteredWith")
    advance, back = ("left", "right") if rtl else ("right", "left")
    edge(page, advance)
    panel(page, 1, 2, COLORS[3 if rtl else 1])
    shot(page, f"逐格-{width}")
    # The catalog owns its arrow keys; closing it returns to the same crop.
    controls(page)
    page.locator(".toc-btn").click()
    page.keyboard.press("ArrowDown")
    panel(page, 1, 2)
    page.keyboard.press("Escape")
    expect(page.locator("#toc-panel")).not_to_have_class(re.compile(r"\bshow\b"))
    controls(page)
    dock = page.locator("#reader-bottom")
    dock.get_by_role("button", name="上一格", exact=True).click()
    panel(page, 1, 1, COLORS[0])
    expect(dock.get_by_role("button", name="上一格", exact=True)).to_be_disabled()
    dock.get_by_role("button", name="下一格", exact=True).click()
    panel(page, 1, 2)
    dock.get_by_role("button", name="下一格", exact=True).click()
    panel(page, 1, 3, COLORS[2])
    edge(page, advance)
    panel(page, 1, 4, COLORS[1 if rtl else 3])
    scans = [r for r in requests if "/api/manga/panels?" in r.url]
    assert len(scans) == 1 and scans[0].url.endswith("direction=" + ("rtl" if rtl else "ltr"))
    assert scans[0].headers["content-type"] == "image/jpeg"
    data = scans[0].post_data_buffer
    with Image.open(BytesIO(data)) as jpeg:
        assert jpeg.format == "JPEG" and jpeg.size == (960, 864)
    assert 0 < len(data) <= 2 * 1024 * 1024
    assert sum(r.url == src for r in requests) == orig_requests
    with page.expect_response(lambda r: r.url.endswith("/api/manga/history") and
                              r.request.method == "POST" and r.request.post_data_json["pos"].endswith(" P2")) as saved:
        edge(page, advance)
        panel(page, 2, 1, COLORS[1])
    assert saved.value.ok
    cid = parse_qs(urlsplit(page.url).query)["cid"][0]
    history_url = page.url.split("/manga_reader")[0] + "/api/manga/history"
    history = page.request.get(history_url, params={"source": "local_cbz", "comic_id": cid}).json()["history"]
    assert len(history) == 1 and history[0]["comic_id"] == cid and history[0]["pos"].endswith(" P2")
    edge(page, back)
    panel(page, 1, 4)
    edge(page, advance)
    panel(page, 2, 1)
    controls(page)
    page.locator("#guided-exit").click()
    expect(page.locator(".guided-crop")).to_have_count(0)
    assert page.evaluate("settings.mode") == mode
    assert page.evaluate("settings.mode === 'scroll' ? currentPage() : _pageIdx + 1") == 2
    expect(page.locator("#manga-page-1")).to_be_in_viewport()
    assert page.evaluate("JSON.parse(localStorage.manga_reader_settings).mode") == mode


def test_pending_page_conflict_empty_and_direction_change(open_comic):
    page, _ = open_comic("paged", 940)
    pending = []

    def hold_first(route):
        if not pending:
            # Actually analyze the thumbnail, then hold its response across a page turn.
            pending.append((route, route.fetch()))
        else:
            route.continue_()

    page.route("**/api/manga/panels?*", hold_first)
    start(page)
    expect(page.locator(".page-ind")).to_contain_text("正在识别")
    edge(page, "right")
    panel(page, 2, 1, COLORS[1])
    route, response = pending[0]
    assert response.ok and len(response.json()["panels"]) == 4
    route.fulfill(response=response)
    panel(page, 2, 1, COLORS[1])
    settings(page)
    page.get_by_role("button", name="右开", exact=True).click()
    page.keyboard.press("Escape")
    edge(page, "left")
    panel(page, 2, 2, COLORS[0])
    # A native range change seeks a physical page, regardless of the current panel.
    controls(page)
    page.locator("#reader-progress").focus()
    page.keyboard.press("End")
    expect(page.locator(".page-ind")).to_have_text("原第 3 页 · 未识别到分镜，显示整页")
    expect(page.locator(".guided-crop")).to_have_count(0)
    expect(page.locator("#reader-next-page")).to_be_disabled()
    edge(page, "right")
    panel(page, 2, 4, COLORS[2])
    page.route("**/api/manga/panels?*", lambda r: r.fulfill(status=503, body="unavailable"))
    controls(page)
    page.locator("#reader-progress").focus()
    page.keyboard.press("End")
    expect(page.locator(".page-ind")).to_have_text("原第 3 页 · 分镜暂不可用，显示整页")
    expect(page.locator("#manga-page-2")).to_be_in_viewport()
    controls(page)
    page.locator("#guided-exit").click()
    expect(page.locator("#reader-next-page")).to_have_text("下一页")


def test_cross_origin_display_stays_readable_without_refetch(open_comic):
    page, requests = open_comic("paged", 390)
    base = page.url.split("/manga_reader")[0]
    foreign = base.replace("127.0.0.1", "localhost") + "/external-page.png"
    page.route(foreign, lambda r: r.fulfill(body=sheet(1), content_type="image/png"))

    def different_origin(route):
        original = route.fetch().json()
        original["images"][0] = {"url": foreign, "local": False}
        route.fulfill(json=original)

    page.route("**/chapter/*/urls?*", different_origin)
    page.reload()
    page.wait_for_function("src => document.querySelector('#manga-page-0')?.currentSrc === src && "
                           "document.querySelector('#manga-page-0').naturalWidth === 1200", arg=foreign)
    start(page)
    expect(page.locator(".page-ind")).to_have_text("原第 1 页 · 此图不允许读取像素，显示整页")
    expect(page.locator(".guided-crop")).to_have_count(0)
    expect(page.locator("#manga-page-0")).to_be_in_viewport()
    controls(page)
    page.locator("#guided-exit").click()
    assert sum(r.url == foreign for r in requests) == 1
    assert not any("/api/manga/panels?" in r.url or "/proxy?" in r.url for r in requests)


def test_sparse_page_numbers_resize_and_exit_during_recognition(open_comic):
    page, requests = open_comic("paged", 940)

    def sparse_manifest(route):
        manifest = route.fetch().json()
        manifest.update(page_numbers=[1, 6, 10], expected_count=12, partial_local=True)
        route.fulfill(json=manifest)

    page.route("**/chapter/*/urls?*", sparse_manifest)
    page.reload()
    page.wait_for_function("!loading && document.querySelector('#manga-page-0')?.naturalWidth > 0")
    start(page)
    panel(page, 1, 1)
    edge(page, "right")
    page.set_viewport_size({"width": 375, "height": 710})
    panel(page, 1, 2, COLORS[1])
    assert sum("/api/manga/panels?" in r.url for r in requests) == 1
    pending = []

    def delay(route):
        pending.append((route, route.fetch()))

    page.route("**/api/manga/panels?*", delay)
    controls(page)
    saved_url = page.url.split("/manga_reader")[0] + "/api/manga/history"
    with page.expect_response(lambda r: r.url == saved_url and r.request.method == "POST" and
                              r.request.post_data_json["pos"].endswith(" P6")) as saved:
        with page.expect_request("**/api/manga/panels?*"):
            page.locator("#reader-progress").focus()
            page.keyboard.press("ArrowRight")
        expect(page.locator(".page-ind")).to_have_text("原第 6 页 · 正在识别画格")
        controls(page)
        page.locator("#guided-exit").click()
        route, response = pending[0]
        route.fulfill(response=response)
        expect(page.locator("#guided-tools")).to_be_hidden()
        expect(page.locator(".guided-crop")).to_have_count(0)
        expect(page.locator("#manga-page-1")).to_be_in_viewport()
        expect(page.locator("#reader-page-label")).to_contain_text("原第 6 页")
        page.wait_for_function("document.querySelector('#reader-progress').value === '2'")
    assert saved.value.ok
    cid = parse_qs(urlsplit(page.url).query)["cid"][0]
    history = page.request.get(saved_url, params={"source": "local_cbz", "comic_id": cid}).json()["history"]
    assert history[0]["pos"].endswith(" P6")
