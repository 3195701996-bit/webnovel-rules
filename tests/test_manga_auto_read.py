"""Exercise hands-free reading on an isolated, locally generated hydrographic atlas."""
from io import BytesIO
from urllib.parse import urlencode
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw

expect = pytest.importorskip("playwright.sync_api").expect


def chart(number):
    image = Image.new("RGB", (600, 480), "#e7eeea")
    draw = ImageDraw.Draw(image)
    for x in range(0, 600, 50):
        draw.line((x, 0, x, 480), fill="#b2c3c7")
    for y in range(0, 480, 50):
        draw.line((0, y, 600, y), fill="#b2c3c7")
    draw.line([(0, 280), (200, 190 + 8 * number), (360, 270), (599, 220)], fill="#386672", width=4)
    draw.text((20, 20), f"Hydrographic survey / sounding profile {number}", fill="#183440")
    encoded = BytesIO()
    image.save(encoded, format="PNG")
    return encoded.getvalue()


@pytest.fixture
def atlas(isolated_comic_library, reader_browser):
    client, _ = isolated_comic_library
    base, page = reader_browser
    archive = BytesIO()
    with ZipFile(archive, "w") as book:
        for i in range(1, 7):
            book.writestr(f"01 Survey/{i}.png", chart(i))
        book.writestr("02 Appendix/1.png", chart(7))
        book.writestr("ComicInfo.xml", '<ComicInfo><Manga>YesAndRightToLeft</Manga><Pages>'
                      '<Page Image="2" DoublePage="true"/></Pages></ComicInfo>')
    upload = client.post("/api/manga/import?filename=survey-atlas.cbz", data=archive.getvalue())
    assert upload.status_code == 201, upload.data
    key = upload.json["key"]
    endpoint = "/api/manga/local_cbz/" + key
    chapter = client.get(endpoint).json["chapters"][0]["id"]
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.clock.install()

    def open_atlas(pg=1, width=1180, partial=False, expected_count=6):
        if partial:
            # A sparse download exposes only original P1, P4, P5. Keep real PNGs and history.
            path = endpoint + "/chapter/" + chapter + "/urls"
            payload = client.get(path + "?catalog=local").json
            payload.update(images=[payload["images"][i] for i in (0, 3, 4)], count=3,
                           page_numbers=[1, 4, 5], double_pages=[], expected_count=expected_count, partial_local=True)
            page.route("**" + path + "?*", lambda route: route.fulfill(json=payload))
        page.set_viewport_size(dict(width=width, height=770))
        url = base + "/manga_reader?" + urlencode(dict(source="local_cbz", cid=key, ch=0,
                                                       pg=pg, catalog="local", title="水深测量航图"))
        page.goto(url)
        expect(page).to_have_title("水深测量航图 · 漫画阅读")
        page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")

    def history():
        return client.get("/api/manga/history", query_string=dict(source="local_cbz", comic_id=key)).json["history"][0]

    yield page, open_atlas, history
    assert not errors


def reveal(page):
    if "hidden" in page.locator("#reader-top").get_attribute("class").split():
        size = page.viewport_size
        page.mouse.click(size["width"] / 2, size["height"] / 2)
    expect(page.locator("#reader-top")).not_to_have_class("reader-top hidden")


def configure(page, mode, speed="240", interval="2"):
    reveal(page)
    page.locator("#settings-btn").click()
    page.get_by_label("自动滚动速度").select_option(speed)
    page.get_by_label("自动翻页间隔").select_option(interval)
    page.locator(f'[data-mode="{mode}"]').click()
    page.locator("#settings-btn").click()
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")


def toggle(page):
    return page.get_by_role("button", name="自动阅读", exact=True)


def start(page):
    reveal(page)
    toggle(page).click()
    expect(toggle(page)).to_have_attribute("aria-pressed", "true")


def stopped(page):
    expect(page.locator("#auto-read-toggle")).to_have_attribute("aria-pressed", "false")


def test_scroll_rate_resume_anchor_keyboard_and_wheel(atlas, tmp_path):
    page, open_atlas, history = atlas
    open_atlas(pg=2, width=390)
    configure(page, "scroll")
    label = page.locator("#reader-page-label")
    expect(label).to_contain_text("2 / 6")
    stopped(page)
    y = page.evaluate("scrollY")
    page.clock.fast_forward(6000)
    assert page.evaluate("scrollY") == y

    # The idle timer may have hidden the bars. Focus the visible last control before tabbing.
    reveal(page)
    page.locator("#reader-next-page").focus()
    expect(page.locator("#reader-next-page")).to_be_focused()
    page.keyboard.press("Tab")
    expect(toggle(page)).to_be_focused()
    page.keyboard.press("Enter")
    expect(toggle(page)).to_have_attribute("aria-pressed", "true")
    page.clock.run_for(1000)
    advanced = page.evaluate("scrollY") - y
    assert 210 <= advanced <= 275, advanced
    page.clock.run_for(750)
    expect(label).to_contain_text("3 / 6")
    page.keyboard.press("Space")
    stopped(page)
    y = page.evaluate("scrollY")
    page.clock.fast_forward(5000)
    assert page.evaluate("scrollY") == y
    assert history()["pos"].endswith(" P3")

    start(page)
    page.mouse.wheel(0, 45)
    stopped(page)
    page.reload()
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    stopped(page)
    reveal(page)
    page.locator("#settings-btn").click()
    expect(page.get_by_label("自动滚动速度")).to_have_value("240")
    expect(page.get_by_label("自动翻页间隔")).to_have_value("2")
    expect(page.get_by_label("自动滚动速度")).to_be_in_viewport(ratio=1)
    expect(page.get_by_label("自动翻页间隔")).to_be_in_viewport(ratio=1)
    page.screenshot(path=tmp_path / "mobile-auto-read-settings.png")


@pytest.mark.parametrize("mode,width,first,second", [
    ("paged", 390, "2 / 6", "3 / 6"),
    ("double", 1180, "2 / 4", "3 / 4"),
    ("double", 390, "2 / 6", "3 / 6"),
])
def test_interval_moves_one_actual_screen(atlas, mode, width, first, second):
    page, open_atlas, _ = atlas
    open_atlas(width=width)
    configure(page, mode)
    start(page)
    indicator = page.locator(".page-ind")
    page.clock.fast_forward(1200)
    expect(indicator).to_contain_text("1 /")
    page.clock.fast_forward(850)
    expect(indicator).to_have_text(first)
    expected_index = 2 if width == 1180 else 1
    expect(page.locator(f"#manga-page-{expected_index}")).to_be_in_viewport()
    page.clock.fast_forward(2000)
    expect(indicator).to_have_text(second)
    if width == 1180:
        expect(page.locator(".page-view.double .page-img")).to_have_count(2)
        expect(page.locator(".page-view")).to_have_css("flex-direction", "row-reverse")
    page.keyboard.press("Escape")
    stopped(page)
    page.clock.fast_forward(6000)
    expect(indicator).to_have_text(second)


@pytest.mark.parametrize("expected_count", [6, None])
def test_partial_download_end_writes_original_position_and_reopens(atlas, expected_count):
    page, open_atlas, history = atlas
    open_atlas(pg=4, partial=True, expected_count=expected_count)
    configure(page, "paged")
    expect(page.locator("#reader-page-label")).to_contain_text("2 / 3 页 · 原第 4 页")
    start(page)
    page.clock.fast_forward(2100)
    stopped(page)
    expect(page.locator("#reader-page-label")).to_contain_text("3 / 3 页 · 原第 5 页")
    expect(page.locator("#auto-read-status")).to_have_text("已到本地可读末页")
    page.clock.fast_forward(10000)
    assert history()["pos"].endswith(" P5")
    assert history()["idx"] == 0
    page.goto(page.url.replace("&pg=4", ""))  # use the server's last position
    expect(page.locator("#reader-page-label")).to_contain_text("原第 5 页")
    stopped(page)


def test_toolbar_dialog_and_lifecycle_require_explicit_restart(atlas):
    page, open_atlas, _ = atlas
    open_atlas()
    configure(page, "paged")
    start(page)
    reveal(page)
    stopped(page)
    page.locator(".toc-btn").click()
    page.locator("#open-page-marks").click()
    expect(page.get_by_role("dialog")).to_be_visible()
    page.clock.fast_forward(7000)
    expect(page.locator(".page-ind")).to_have_text("1 / 6")
    page.keyboard.press("Escape")
    page.get_by_label("关闭目录").click()
    page.clock.fast_forward(7000)
    stopped(page)

    start(page)
    # Headless Chrome keeps its tab visible. Exercise both visibility transitions
    # while allowing timers to run, then perform a real navigation and return.
    page.evaluate("""Object.defineProperty(document, 'hidden', {configurable:true, value:true});
                     document.dispatchEvent(new Event('visibilitychange'))""")
    stopped(page)
    page.clock.fast_forward(10000)
    page.evaluate("""delete document.hidden;
                     document.dispatchEvent(new Event('visibilitychange'))""")
    page.clock.fast_forward(10000)
    stopped(page)
    expect(page.locator(".page-ind")).to_have_text("1 / 6")
    start(page)
    page.goto("about:blank")
    page.go_back()
    stopped(page)
    page.clock.fast_forward(8000)
    expect(page.locator(".page-ind")).to_have_text("1 / 6")


def test_scroll_end_with_next_chapter_available(atlas):
    page, open_atlas, history = atlas
    open_atlas()
    configure(page, "scroll")
    page.locator(".img-wrap").last.scroll_into_view_if_needed()
    page.wait_for_function("document.querySelector('.img-wrap:last-of-type img')?.naturalWidth > 0")
    page.evaluate("scrollTo({top:document.documentElement.scrollHeight-innerHeight-75,behavior:'instant'})")
    start(page)
    page.clock.run_for(700)
    stopped(page)
    expect(page.locator("#auto-read-status")).to_have_text("已到章末")
    expect(page.locator("#reader-page-label")).to_contain_text("6 / 6")
    expect(page.locator("#btm-next")).to_be_enabled()
    page.clock.fast_forward(6000)
    assert history()["pos"].endswith(" P6")


def test_manual_page_zone_and_slider_own_the_new_position(atlas):
    page, open_atlas, history = atlas
    open_atlas()
    configure(page, "paged")
    start(page)
    page.locator(".page-view").get_by_role("button", name="下一页").click()
    stopped(page)
    expect(page.locator(".page-ind")).to_have_text("2 / 6")
    page.clock.fast_forward(6000)
    expect(page.locator(".page-ind")).to_have_text("2 / 6")
    reveal(page)
    slider = page.get_by_role("slider", name="阅读进度")
    slider.press("ArrowRight")
    expect(page.locator(".page-ind")).to_have_text("3 / 6")
    start(page)
    page.clock.fast_forward(2100)
    expect(page.locator(".page-ind")).to_have_text("4 / 6")
    toggle(page).click()
    stopped(page)
    page.clock.fast_forward(6000)
    assert history()["pos"].endswith(" P4")
    start(page)
    page.keyboard.press("PageDown")
    stopped(page)
    page.clock.fast_forward(6000)
    expect(page.locator(".page-ind")).to_have_text("5 / 6")
