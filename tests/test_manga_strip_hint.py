import json
from io import BytesIO
from urllib.parse import urlencode
from zipfile import ZipFile

import pytest
from PIL import Image

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def strip_reader(isolated_comic_library, reader_browser):
    client, _ = isolated_comic_library
    base, page = reader_browser
    requests, writes = [], []
    def record(request):
        requests.append(request.url)
        if request.url.endswith("/history") and request.method == "POST":
            writes.append(request.post_data_json)
    page.on("request", record)

    def open_book(heights, *, tag="", direction="", mode="paged", original=1, automatic=None, prefetch=0):
        archive = BytesIO()
        with ZipFile(archive, "w") as z:
            for i, h in enumerate(heights, 1):
                png = BytesIO()
                Image.new("RGB", (160, h), (i, 120, 150)).save(png, "PNG")
                z.writestr(f"第一话/{i}.png", png.getvalue())
            z.writestr("ComicInfo.xml", f"<ComicInfo><Tags>{tag}</Tags></ComicInfo>")
        result = client.post("/api/manga/import?filename=layout.cbz", data=archive.getvalue())
        assert result.status_code == 201
        key = result.json["key"]
        prefs = dict(mode=mode, prefetchPages=prefetch)
        if automatic is not None:
            prefs["stripAuto"] = automatic
        page.add_init_script("localStorage.manga_reader_settings ??= " + json.dumps(json.dumps(prefs)))
        if direction:
            book_key = "manga_direction:" + json.dumps(["local_cbz", key], separators=(",", ":"))
            page.add_init_script(f"localStorage.setItem({json.dumps(book_key)}, {json.dumps(direction)})")
        page.goto(base + "/manga_reader?" + urlencode(dict(source="local_cbz", cid=key, ch=0, pg=original)))
        page.wait_for_function("Array.from(document.querySelectorAll('#stage img')).some(img => img.naturalWidth === 160)")
        return page, requests, writes
    return open_book


def test_decoded_body_pages_only_and_in_place_switch(strip_reader):
    page, requests, writes = strip_reader([800] * 7)
    hint = page.get_by_role("button", name="本次连续阅读")
    for index in range(4):
        if index:
            page.locator(".page-view").get_by_role("button", name="下一页").click()
            page.wait_for_function(f"document.querySelector('#manga-page-{index}')?.naturalWidth === 160")
        if index < 3:
            expect(hint).to_have_count(0)
        assert len([url for url in requests if "/img/" in url]) == index + 1
    expect(page.get_by_text("多页正文为长图", exact=False).last).to_be_visible()
    writes.clear()
    hint.click()
    expect(page.locator("#stage")).to_have_class("scroll-stage")
    expect(page.locator("#reader-page-label")).to_have_text("4 / 7 页")
    page.evaluate("saveProgress()")
    page.wait_for_function("!_histUnsynced")
    assert writes and all(w["pos"].endswith(" P4") for w in writes)
    assert len([u for u in requests if "/urls?" in u]) == 1
    page.evaluate("setBright('night')")
    assert page.evaluate("JSON.parse(localStorage.manga_reader_settings).mode") == "paged"
    # Later explicitly choosing the active session layout makes it the default at the live page.
    page.evaluate("seekReaderProgress(5)")
    expect(page.locator("#reader-page-label")).to_have_text("5 / 7 页")
    page.evaluate("setMode('scroll')")
    expect(page.locator("#reader-page-label")).to_have_text("5 / 7 页")
    assert len([u for u in requests if "/urls?" in u]) == 1
    assert page.evaluate("JSON.parse(localStorage.manga_reader_settings).mode") == "scroll"


@pytest.mark.parametrize("tag,direction,offer", [
    ("Long Strip", "", True), ("条漫", "", True), ("條漫", "rtl", False), ("韩国漫画", "", False)])
def test_metadata_and_override_on_resumed_spread(strip_reader, tag, direction, offer):
    page, requests, writes = strip_reader([800, 220, 220, 220, 220, 220], tag=tag,
                                           direction=direction, mode="double", original=4)
    expect(page.locator(".page-view.double img")).to_have_count(2)
    expect(page.locator(".page-view #manga-page-3")).to_be_visible()
    hint = page.get_by_role("button", name="本次连续阅读")
    if offer:
        expect(hint).to_be_visible()
        if tag == "条漫":
            page.get_by_role("button", name="保持翻页").click()
        else:
            hint.click()
            expect(page.locator("#reader-page-label")).to_have_text("4 / 6 页")
            page.evaluate("saveProgress()")
            page.wait_for_function("!_histUnsynced")
    expect(hint).to_have_count(0)
    if tag != "Long Strip":
        expect(page.locator(".page-view.double")).to_be_visible()
    assert writes and all(w["pos"].endswith(" P4") for w in writes)
    assert len([u for u in requests if "/urls?" in u]) == 1

def open_settings(page):
    if page.locator("#settings-panel").is_visible():
        return
    if "hidden" in page.locator("#reader-top").get_attribute("class").split():
        page.mouse.click(page.viewport_size["width"] / 2, page.viewport_size["height"] / 2)
    page.get_by_role("button", name="阅读设置").click()


def test_auto_opt_in_p4_persistence_and_manual_book_scope(strip_reader):
    page, requests, writes = strip_reader([800] * 8, tag="Long Strip", mode="double", original=4)
    expect(page.get_by_role("button", name="本次连续阅读")).to_be_visible()
    open_settings(page)
    option = page.get_by_label("识别条漫后自动连续阅读")
    expect(option).not_to_be_checked()
    image_requests = lambda: [url for url in requests if "/img/" in url]
    before = image_requests()
    option.check()
    expect(page.locator("#reader-page-label")).to_have_text("4 / 8 页")
    # P3 and P4 were the only visible leaves; the scroll view reuses the decoded images.
    assert len(before) == 2 and image_requests() == before
    page.reload()
    expect(page.locator("#reader-page-label")).to_have_text("4 / 8 页")
    assert len([u for u in requests if "/urls?" in u]) == 2
    open_settings(page)
    expect(option).to_be_checked()
    page.get_by_role("button", name="单页", exact=True).click()
    expect(page.locator("#stage")).to_have_class("paged-stage")
    expect(page.locator("#strip-book-mode")).to_have_text("已固定单页 · 恢复跟随")
    page.reload()
    expect(page.locator("#reader-page-label")).to_have_text("4 / 8 页")
    expect(page.locator(".page-view:not(.double)")).to_be_visible()
    expect(page.get_by_role("button", name="本次连续阅读")).to_have_count(0)
    first_book = page.url
    strip_reader([850] * 8, tag="条漫", original=4)
    expect(page.locator("#stage")).to_have_class("scroll-stage")
    page.goto(first_book)
    expect(page.locator(".page-view:not(.double)")).to_be_visible()
    open_settings(page)
    page.locator("#strip-book-mode").click()
    expect(page.locator("#stage")).to_have_class("scroll-stage")
    expect(page.locator("#reader-page-label")).to_have_text("4 / 8 页")
    option.uncheck()
    page.reload()
    expect(page.locator(".page-view.double")).to_be_visible()
    expect(page.get_by_role("button", name="本次连续阅读")).to_be_visible()
    assert writes and all(w["pos"].endswith(" P4") for w in writes)


@pytest.mark.parametrize("direction", ["", "rtl"])
def test_auto_uses_only_displayed_body_pages(strip_reader, direction):
    page, requests, writes = strip_reader([800] * 7, automatic=True, direction=direction)
    for index in range(1, 4):
        expect(page.locator(".page-view")).to_be_visible()
        page.locator(".page-view").get_by_role("button", name="下一页").click()
        page.wait_for_function(f"document.querySelector('#manga-page-{index}')?.naturalWidth === 160")
        if index < 3:
            expect(page.locator(".page-view")).to_be_visible()
            assert len([u for u in requests if "/img/" in u]) == index + 1
    if direction:
        expect(page.locator(".page-view")).to_be_visible()
    else:
        expect(page.locator("#stage")).to_have_class("scroll-stage")
        expect(page.locator("#reader-page-label")).to_have_text("4 / 7 页")
    assert len([u for u in requests if "/urls?" in u]) == 1
    assert not any("/img/4?" in u or "/proxy?" in u for u in requests)
    if not direction:
        requests.clear()
        page.goto(page.url.rsplit("&pg=", 1)[0] + "&pg=4")
        page.wait_for_function("document.querySelector('.img-wrap #manga-page-3')?.naturalWidth === 160")
        expect(page.locator("#reader-page-label")).to_have_text("4 / 7 页")
        assert len([u for u in requests if "/urls?" in u]) == 1
        assert not any("/img/0?" in u or "/img/1?" in u for u in requests)

def test_auto_waits_for_both_leaves(strip_reader, reader_browser):
    _, browser = reader_browser
    held = []
    browser.route("**/img/3?*", lambda route: held.append(route))
    page, requests, writes = strip_reader([800] * 8, tag="Webtoon", mode="double", original=4, automatic=True)
    expect(page.locator("#manga-page-2")).to_be_visible()
    assert held
    expect(page.locator(".page-view.double .page-ph")).to_have_count(1)
    assert len([u for u in requests if "/img/" in u]) == 2
    held[0].continue_()
    expect(page.locator("#stage")).to_have_class("scroll-stage")
    expect(page.locator("#reader-page-label")).to_have_text("4 / 8 页")
    assert writes and all(w["pos"].endswith(" P4") for w in writes)


def test_switch_reuses_the_existing_prefetch_window(strip_reader, reader_browser):
    _, browser = reader_browser
    held = []
    browser.route("**/img/4?*", lambda route: held.append(route))
    page, requests, _ = strip_reader([800] * 8, tag="Long Strip", mode="double", original=4, prefetch=2)
    page.wait_for_function("performance.getEntriesByType('resource').some(r => r.name.includes('/img/5?'))")
    assert len(held) == 1
    before = [url for url in requests if "/img/" in url]
    open_settings(page)
    page.get_by_label("识别条漫后自动连续阅读").check()
    expect(page.locator("#reader-page-label")).to_have_text("4 / 8 页")
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    held[0].continue_()
    page.wait_for_function("performance.getEntriesByType('resource').some(r => r.name.includes('/img/4?'))")
    assert [u for u in requests if "/img/" in u] == before
