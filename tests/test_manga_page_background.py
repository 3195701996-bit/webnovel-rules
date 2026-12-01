import io
import json
from urllib.parse import urlsplit

import pytest
from PIL import Image, ImageDraw

expect = pytest.importorskip("playwright.sync_api").expect


def artwork(edge):
    image = Image.new("RGBA", (160, 320), edge)
    ImageDraw.Draw(image).rectangle((16, 20, 144, 300), fill="gold")
    encoded = io.BytesIO()
    image.save(encoded, format="PNG")
    return encoded.getvalue()


@pytest.fixture
def reader(reader_browser):
    base, page = reader_browser
    red = artwork((160, 36, 44))
    green = artwork((24, 128, 96))
    clear = artwork((0, 0, 0, 0))
    images = {"a": ["/art/red", "/art/green"], "b": ["/art/broken", "/art/clear"],
              "c": ["http://cdn.invalid/art/opaque"]}
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def api(route):
        path = urlsplit(route.request.url).path
        if path.endswith("/urls"):
            urls = images[path.split("/")[-2]]
            data = {"images": [{"url": url, "local": url.startswith("/")} for url in urls]}
        elif path.endswith("/history"):
            data = {"ok": True, "history": []}
        elif path.endswith("/proxy"):
            return route.fulfill(content_type="image/png", body=b"invalid")
        else:
            data = {"chapters": [{"id": key, "name": key} for key in images]}
        route.fulfill(json=data)

    def art(route):
        name = urlsplit(route.request.url).path.split("/")[-1]
        route.fulfill(content_type="image/png", body={
            "red": red, "green": green, "clear": clear, "broken": b"invalid", "opaque": green,
        }[name])

    page.route("**/api/manga/**", api)
    page.route("**/art/*", art)

    def open_book(mode, held=None, **extra):
        if held is not None:
            page.route("**/art/green", lambda route: held.append(route))
        settings = {"mode": mode, "bright": "custom", "brightVal": 20, **extra}
        # Seed an older settings record once so reloads exercise actual persistence.
        page.add_init_script("if (!localStorage.manga_reader_settings) localStorage.manga_reader_settings = "
                             + json.dumps(json.dumps(settings)))
        page.goto(base + "/manga_reader?source=jm&cid=fixture&ch=0&title=Fixture", wait_until="domcontentloaded")
        expect(page).to_have_title("Fixture · 漫画阅读")
        page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
        assert page.locator("#dim-overlay").evaluate("e => e.style.opacity") == "0.2"
        return page

    yield open_book
    assert errors == []


def open_settings(page):
    if page.locator("#reader-top").evaluate("el => el.classList.contains('hidden')"):
        viewport = page.viewport_size
        page.mouse.click(viewport["width"] / 2, viewport["height"] / 2)
    page.locator("#settings-btn").click()
    return page.get_by_label("留白背景")


RED = "rgb(160, 36, 44)"
GREEN = "rgb(24, 128, 96)"


def test_zero_custom_dimming_survives_reload_and_night_mode(reader):
    page = reader("paged")
    open_settings(page).select_option("adaptive")
    expect(page.locator("body")).to_have_css("background-color", RED)
    slider = page.locator("#bright-slider")
    overlay = page.locator("#dim-overlay")

    def gutter_rgb():
        point = {"x": 80, "y": page.viewport_size["height"] // 2, "width": 1, "height": 1}
        with Image.open(io.BytesIO(page.screenshot(clip=point))) as sample:
            return sample.getpixel((0, 0))[:3]

    slider.press("Home")
    expect(slider).to_have_value("0")
    expect(page.locator("#bright-val")).to_have_text("0%")
    expect(overlay).to_have_css("opacity", "0")

    page.reload()
    open_settings(page)
    expect(slider).to_be_visible()
    expect(slider).to_have_value("0")
    expect(overlay).to_have_css("opacity", "0")
    expect(page.locator("body")).to_have_css("background-color", RED)
    assert gutter_rgb() == (160, 36, 44)
    page.get_by_role("button", name="夜间", exact=True).click()
    expect(overlay).to_have_css("opacity", "0.45")
    assert all(abs(actual - expected) <= 1 for actual, expected in zip(gutter_rgb(), (88, 20, 24)))
    page.get_by_role("button", name="自定义", exact=True).click()
    expect(overlay).to_have_css("opacity", "0")
    expect(slider).to_have_value("0")
    assert gutter_rgb() == (160, 36, 44)


def test_settings_reuse_decoded_page_and_restore_manual_choice(reader, tmp_path):
    page = reader("paged")
    body = page.locator("body")
    default = body.evaluate("e => getComputedStyle(e).backgroundColor")
    expect(body).not_to_have_attribute("data-manga-matte", "")
    control = open_settings(page)
    expect(control).to_have_value("default")
    page.wait_for_function("performance.getEntriesByType('resource').some(r => r.name.endsWith('/art/green'))")
    requests = []
    page.on("request", lambda r: requests.append(r.url) if r.resource_type == "image" else None)
    control.select_option("adaptive")
    expect(body).to_have_css("background-color", RED)
    expect(page.locator(".chap-banner")).to_have_css("background-color", default)
    shot = page.screenshot(path=tmp_path / "adaptive-reader.png")
    # A point in the actual gutter includes the pre-existing 20% brightness overlay.
    with Image.open(io.BytesIO(shot)) as rendered:
        gutter = rendered.getpixel((80, rendered.height // 2))[:3]
    assert all(abs(a - b) <= 1 for a, b in zip(gutter, (128, 29, 35)))
    control.select_option("black")
    expect(body).to_have_css("background-color", "rgb(0, 0, 0)")
    control.select_option("adaptive")
    control.select_option("gray")
    expect(body).to_have_css("background-color", "rgb(85, 85, 85)")
    assert requests == []
    page.reload()
    expect(body).to_have_css("background-color", "rgb(85, 85, 85)")
    expect(open_settings(page)).to_have_value("gray")


@pytest.mark.parametrize("mode,width", [("paged", 390), ("scroll", 390), ("double", 1180)])
def test_anchor_and_unreadable_edges(reader, mode, width):
    page = reader(mode, background="adaptive")
    page.set_viewport_size({"width": width, "height": 770})
    body = page.locator("body")
    expect(body).to_have_css("background-color", RED)
    if mode == "scroll":
        page.locator('.img-wrap[data-idx="1"]').scroll_into_view_if_needed()
    elif mode == "paged":
        page.locator(".page-view").get_by_role("button", name="下一页", exact=True).click()
    else:
        # Enter directly on the second physical page of the same spread.
        page.goto(page.url + "&pg=2")
        expect(page.locator(".page-view.double img")).to_have_count(2)
    expect(body).to_have_css("background-color", GREEN)
    # A chapter banner may be replaced while the paged view settles. Sample the
    # theme fallback itself in one browser task, independent of that transient node.
    fallback = page.evaluate("""() => {
        const probe = document.createElement("span");
        probe.style.backgroundColor = "var(--bg)";
        document.body.append(probe);
        const color = getComputedStyle(probe).backgroundColor;
        probe.remove();
        return color;
    }""")
    page.evaluate("jumpChapter(1)")
    page.wait_for_function("document.querySelector('#stage img')?.src.includes('/art/broken')")
    expect(body).to_have_css("background-color", fallback)
    page.wait_for_function("document.querySelector('#stage img')?.complete")
    page.evaluate("jumpChapter(2)")
    page.wait_for_function("document.querySelector('#stage img')?.src.includes('/art/opaque') && "
                           "document.querySelector('#stage img').naturalWidth > 0")
    expect(body).to_have_css("background-color", fallback)
    assert page.evaluate("document.querySelector('#stage img').currentSrc.startsWith('http://cdn.invalid/')")


def test_delayed_page_cannot_recolor_new_chapter_or_manual_background(reader):
    held = []
    page = reader("paged", held=held, background="adaptive")
    body = page.locator("body")
    expect(body).to_have_css("background-color", RED)
    page.evaluate("flipPage(1)")
    page.wait_for_function("document.querySelector('.page-img').src.endsWith('/art/green')")
    expect(body).not_to_have_attribute("data-manga-matte", "")
    page.evaluate("jumpChapter(1)")
    page.wait_for_function("document.querySelector('#stage img')?.src.endsWith('/art/broken')")
    select = open_settings(page)
    select.select_option("black")
    assert held
    for route in held:
        route.fulfill(content_type="image/png", body=artwork((24, 128, 96)))
    expect(body).to_have_css("background-color", "rgb(0, 0, 0)")
    page.evaluate("flipPage(1)")
    page.wait_for_function("document.querySelector('.page-img')?.naturalWidth > 0")
    select.select_option("adaptive")
    expect(body).not_to_have_attribute("data-manga-matte", "")
