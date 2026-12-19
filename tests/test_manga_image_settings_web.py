"""Compare the composited reader and magnifier with the known RGB values in a local CBZ."""
from io import BytesIO

from PIL import Image
import pytest

from test_manga_reader_magnifier import STATIONS, expect, lens_pixel, point, settings
from test_manga_reader_magnifier import survey_atlas as survey_atlas


def viewport_pixel(page, xy):
    with Image.open(BytesIO(page.screenshot())) as screenshot:
        return screenshot.getpixel(tuple(round(coord) for coord in xy))[:3]


def sample(image, page):
    # naturalWidth can be known while the scroll placeholder still hides the
    # image. Wait for the reader to reveal it and Chrome to decode its pixels.
    expect(image).to_be_visible()
    image.evaluate("img => img.decode()")
    return viewport_pixel(page, point(image.bounding_box(), 360, 450))


def open_image_settings(page):
    settings(page)
    page.get_by_role("button", name="图像显示").click()
    expect(page.get_by_role("slider", name="对比度")).to_be_focused()


def close_settings(page):
    page.get_by_role("button", name="阅读设置", exact=True).click()
    expect(page.locator("#settings-panel")).to_be_hidden()
    page.mouse.move(1, 1)


@pytest.mark.parametrize("mode,width", [("scroll", 390), ("paged", 1180), ("double", 1180)])
def test_image_adjustments_change_only_art_and_survive_reopen(atlas, mode, width):
    page, _ = atlas(mode, width=width)
    image = page.locator("#stage img").first
    original = STATIONS[0]
    assert sample(image, page) == original
    open_image_settings(page)
    contrast = page.get_by_role("slider", name="对比度")
    saturation = page.get_by_role("slider", name="饱和度")
    invert = page.get_by_role("checkbox", name="负片反相")
    # A blank patch of the toolbar must keep its original color.
    chrome_pixel = viewport_pixel(page, (2, 4))
    contrast.press("End")
    expect(contrast).to_have_attribute("aria-valuetext", "200%")
    assert viewport_pixel(page, (2, 4)) == chrome_pixel
    close_settings(page)
    contrasted = tuple(max(0, min(255, round(2 * channel - 127.5))) for channel in original)
    assert sample(image, page) == pytest.approx(contrasted, abs=2)
    open_image_settings(page)
    page.get_by_role("button", name="恢复原图显示").click()
    saturation.press("Home")
    close_settings(page)
    gray = round(sum(value * weight for value, weight in zip(original, (.213, .715, .072))))
    assert sample(image, page) == pytest.approx((gray,) * 3, abs=2)
    open_image_settings(page)
    invert.check()
    page.get_by_role("button", name="返回阅读设置").click()
    page.get_by_role("button", name="局部放大镜").click()
    middle = point(image.bounding_box(), 360, 450)
    page.mouse.move(*middle)
    page.mouse.down()
    try:
        assert lens_pixel(page) == pytest.approx((255 - gray,) * 3, abs=2)
    finally:
        page.mouse.up()
    page.reload()
    assert sample(image, page) == pytest.approx((255 - gray,) * 3, abs=2)
    open_image_settings(page)
    expect(invert).to_be_checked()
    expect(saturation).to_have_value("0")
    page.get_by_role("button", name="恢复原图显示").click()
    expect(contrast).to_have_value("100")
    expect(saturation).to_have_value("100")
    expect(invert).not_to_be_checked()
    close_settings(page)
    assert sample(image, page) == original


def test_image_reset_preserves_brightness_and_small_screen_controls(atlas, tmp_path):
    page, _ = atlas("paged", width=320)
    image = page.locator("#stage img").first
    original = sample(image, page)
    settings(page)
    page.get_by_role("button", name="夜间", exact=True).click()
    page.get_by_role("button", name="图像显示").click()
    panel = page.locator("#settings-panel").bounding_box()
    assert panel["x"] >= 0 and panel["x"] + panel["width"] <= 320.5
    assert panel["y"] + panel["height"] < page.viewport_size["height"] / 2
    expect(page.get_by_role("button", name="夜间", exact=True)).to_be_hidden()
    page.get_by_role("checkbox", name="负片反相").check()
    page.screenshot(path=tmp_path / "display-settings-320.png")
    page.get_by_role("button", name="恢复原图显示").click()
    close_settings(page)
    expect(page.locator("#dim-overlay")).to_have_css("opacity", "0.45")
    assert sample(image, page) == pytest.approx(tuple(.55 * c for c in STATIONS[0]), abs=2)
    settings(page)
    page.get_by_role("button", name="自定义", exact=True).click()
    page.locator("#bright-slider").press("Home")
    close_settings(page)
    expect(page.locator("#dim-overlay")).to_have_css("opacity", "0")
    assert sample(image, page) == original


def test_image_settings_focus_and_single_reset(atlas, tmp_path):
    page, _ = atlas("paged", width=1024)
    open_image_settings(page)
    contrast = page.get_by_role("slider", name="对比度")
    saturation = page.get_by_role("slider", name="饱和度")
    contrast.press("End")
    saturation.press("Home")
    page.get_by_role("button", name="恢复对比度至 100%").click()
    expect(contrast).to_have_value("100")
    expect(saturation).to_have_value("0")
    page.screenshot(path=tmp_path / "reading-in-grayscale.png")
    page.keyboard.press("Escape")
    opener = page.get_by_role("button", name="图像显示")
    expect(opener).to_be_focused()
    expect(contrast).to_be_hidden()
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name="阅读设置", exact=True)).to_be_focused()
    expect(page.locator("#settings-panel")).to_be_hidden()
    open_image_settings(page)
    page.get_by_role("button", name="完成", exact=True).click()
    expect(page.locator("#settings-panel")).to_be_hidden()
    expect(page.get_by_role("button", name="阅读设置", exact=True)).to_be_focused()


def test_cross_origin_page_combined_settings_match_native_colors(atlas, reader_browser):
    _, page = reader_browser
    remote_url = "http://survey.invalid/calibration.png"
    png = BytesIO()
    Image.new("RGB", (720, 900), (255, 0, 0)).save(png, "PNG")
    def online_page(route):
        manifest = route.fetch().json()
        manifest["images"][0] = {"url": remote_url, "local": False}
        route.fulfill(json=manifest)
    page.route("**/chapter/*/urls?*", online_page)
    page.route(remote_url, lambda r: r.fulfill(content_type="image/png", body=png.getvalue()))
    page, requests = atlas("paged")
    img = page.locator(".page-img")
    assert sample(img, page) == (255, 0, 0)
    open_image_settings(page)
    contrast = page.get_by_role("slider", name="对比度")
    saturation = page.get_by_role("slider", name="饱和度")
    contrast.press("End")
    saturation.press("Home")
    page.get_by_role("button", name="返回阅读设置").click()
    page.get_by_role("button", name="局部放大镜").click()
    middle = point(img.bounding_box(), 360, 450)
    # Native applies both controls before clipping the output channels. Red has
    # luminance 54; doubling its contrast around middle gray gives black.
    assert sample(img, page) == (0, 0, 0)
    page.mouse.move(*middle)
    page.mouse.down()
    try:
        assert lens_pixel(page) == (0, 0, 0)
    finally:
        page.mouse.up()
    open_image_settings(page)
    contrast.press("Home")
    saturation.press("End")
    close_settings(page)
    # Under 50% contrast and 200% saturation the source's R component exceeds
    # 255 before final clipping. The other two components both end up near 37.
    assert sample(img, page) == pytest.approx((255, 37, 37), abs=2)
    open_image_settings(page)
    page.get_by_role("button", name="恢复原图显示").click()
    page.get_by_label("黑白页着色").select_option("cyanotype")
    close_settings(page)
    # The source red has luminance 0.2126, so it lies between the first two ink stops.
    ink = tuple(a + .2126 * 4 * (b - a) for a, b in zip((8, 23, 47), (22, 57, 98)))
    assert sample(img, page) == pytest.approx(ink, abs=2)
    page.mouse.move(*middle)
    page.mouse.down()
    try:
        assert lens_pixel(page) == pytest.approx(ink, abs=2)
    finally:
        page.mouse.up()
    assert requests.count(remote_url) == 1


def test_ink_palette_colors_gray_levels_per_book_without_altering_the_original(isolated_comic_library, reader_browser):
    from urllib.parse import urlencode
    from zipfile import ZipFile

    client, _ = isolated_comic_library
    base, page = reader_browser
    page.set_viewport_size({"width": 1000, "height": 820})
    gray = [0, 64, 128, 192, 255]
    sheet = Image.new("L", (720, 900))
    for i, level in enumerate(gray):
        sheet.paste(level, (144 * i, 0, 144 * (i + 1), 900))
    png = BytesIO()
    sheet.save(png, "PNG")

    def make_book(title):
        archive = BytesIO()
        with ZipFile(archive, "w") as book:
            book.writestr("第1话/01.png", png.getvalue())
            book.writestr("ComicInfo.xml", f"<ComicInfo><Title>{title}</Title></ComicInfo>")
        response = client.post("/api/manga/import?filename=tones.cbz", data=archive.getvalue())
        assert response.status_code == 201
        return response.json["key"], archive.getvalue()

    first, original_archive = make_book("晨雾")
    second, _ = make_book("山径")

    def open_at(key, private=False):
        query = {"source": "local_cbz", "cid": key, "ch": 0, "pg": 1}
        if private:
            query["private"] = 1
        page.goto(base + "/manga_reader?" + urlencode(query))
        image = page.locator("#stage img").first
        image.evaluate("img => img.decode()")
        return image

    def patches(image):
        box = image.bounding_box()
        with Image.open(BytesIO(page.screenshot())) as painted:
            return [painted.getpixel(tuple(round(v) for v in point(box, i * 144 + 72, 450)))[:3]
                    for i in range(5)]

    def choose(palette):
        open_image_settings(page)
        page.get_by_label("黑白页着色").select_option(palette)
        page.get_by_role("button", name="完成", exact=True).click()
        page.mouse.move(1, 1)

    image = open_at(first)
    neutral = [(v, v, v) for v in gray]
    assert patches(image) == neutral
    choose("cyanotype")
    blue = [(8, 23, 47), (22, 57, 98), (51, 123, 159), (141, 188, 202), (246, 241, 223)]
    for actual, expected in zip(patches(image), blue):
        assert actual == pytest.approx(expected, abs=2)
    assert patches(open_at(second)) == neutral
    assert patches(open_at(first, private=True)) == neutral
    choose("jade")
    assert patches(page.locator("#stage img").first)[0] == pytest.approx((16, 37, 44), abs=2)
    image = open_at(first)
    assert patches(image)[0] == pytest.approx(blue[0], abs=2)
    choose("amber")
    assert patches(image)[0] == pytest.approx((33, 21, 38), abs=2)
    choose("")
    assert patches(image) == neutral
    assert client.get(f"/api/manga/local_cbz/{first}/original").data == original_archive
