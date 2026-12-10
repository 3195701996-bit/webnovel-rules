"""Drive the shelf, the reader and the downloaded edition with an existing multi-chapter CBZ."""
from hashlib import sha256
from pathlib import Path
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image
import pytest

expect = pytest.importorskip("playwright.sync_api").expect
import test_cbz_spreads_web as atlas
from test_cbz_spreads_web import download_cbz, settings_choice, turn
from test_manga_guided_web import settings


imported_atlas = atlas.imported_atlas


def test_read_scan_halves_and_download(imported_atlas, monkeypatch):
    fixture = Path(__file__).resolve().parents[1] / 'android/app/src/androidTest/assets/scan162/bifolium.png'
    usual = atlas.chart
    monkeypatch.setattr(atlas, 'chart', lambda n: fixture.read_bytes() if n == 3 else usual(n))
    page, raw, originals = imported_atlas(explicit_false=True, appendix=True)
    detail = page.url
    digest = sha256(raw).hexdigest()
    assert digest in detail
    page.get_by_role("dialog").get_by_role("button", name="关闭", exact=True).click()
    page.locator("#chapters").get_by_role("button", name="Tide survey").click()
    page.locator("#stage .img-wrap img").first.wait_for()
    settings_choice(page, "单页")
    turn(page)
    turn(page)
    dialog = page.locator("#scan-halves")
    original = Image.open(BytesIO(originals[2])).convert("RGB")
    seam = 246
    crops = {"left": original.crop((0, 0, seam, original.height)),
             "right": original.crop((seam, 0, original.width, original.height))}

    def editor():
        settings(page)
        page.get_by_role("button", name="扫描跨页分半", exact=True).click()
        expect(dialog.get_by_role("link", name="另存分半版 CBZ")).to_be_visible()

    def action(name):
        dialog.get_by_role("button", name=name, exact=True).click()

    def frame(side):
        # Saving a new order can land on the same physical half. Its previous
        # label and pixels are still visible underneath the pending editor.
        expect(dialog).to_be_hidden()
        label = "左半" if side == "left" else "右半"
        expect(page.locator("#reader-page-label")).to_contain_text(label)
        image = page.locator(".page-view img")
        image.evaluate("im => im.decode()")
        actual = Image.open(BytesIO(page.request.get(image.evaluate("im => im.currentSrc")).body())).convert("RGB")
        assert actual.size == crops[side].size
        assert actual.tobytes() == crops[side].tobytes()
        # Sample the browser's composited artwork independently of the HTTP image response.
        frame = Image.open(BytesIO(image.screenshot())).convert("RGB")
        expected = crops[side].resize(frame.size, Image.Resampling.BILINEAR)
        samples = [(x, y) for x in range(frame.width // 4, frame.width * 3 // 4, 7)
                   for y in range(frame.height // 4, frame.height * 3 // 4, 9)]
        error = sum(abs(a - b) for xy in samples for a, b in zip(frame.getpixel(xy), expected.getpixel(xy)))
        assert error / (3 * len(samples)) < 16

    editor()
    dialog.get_by_role("spinbutton").fill(str(seam))
    dialog.get_by_label("阅读顺序").select_option("left")
    action("保存分半")
    frame("left")
    turn(page)
    frame("right")
    editor()
    preview = dialog.get_by_alt_text("原页整图预览")
    preview.evaluate("im => im.decode()")
    assert page.request.get(preview.evaluate("im => im.currentSrc")).body() == originals[2]
    action("添加右半书签")
    expect(dialog.get_by_role("button", name="到原第 3 页右半书签")).to_be_visible()
    action("返回当前阅读位置")
    frame("right")
    generation = page.evaluate("_curGen")
    page.set_viewport_size({"width": 480, "height": 850})
    page.wait_for_function("gen => _curGen > gen && document.querySelector('.page-view img')?.naturalWidth", arg=generation)
    frame("right")
    page.reload()
    frame("right")
    page.goto(detail)
    page.locator("#continue-btn").click()
    frame("right")
    turn(page, "上一页")
    frame("left")
    editor()
    action("到原第 3 页右半书签")
    frame("right")

    for order in ("left", "right"):
        editor()
        if order == "right":
            dialog.get_by_label("阅读顺序").select_option(order)
            action("保存分半")
            frame("right")
            turn(page)
            frame("left")
            editor()
            action("到原第 3 页右半书签")
            frame("right")
            editor()
        with page.expect_download() as download:
            dialog.get_by_role("link", name="另存分半版 CBZ").click()
        with ZipFile(download.value.path()) as archive:
            names = sorted(n for n in archive.namelist() if n.endswith(".png"))
            assert len(names) == 11
            for i, side in enumerate((order, "right" if order == "left" else "left"), 2):
                half = Image.open(BytesIO(archive.read(names[i]))).convert("RGB")
                assert half.size == crops[side].size and half.tobytes() == crops[side].tobytes()
            ordinary = [archive.read(n) for n in names[:2] + names[4:]]
            assert ordinary == originals[:2] + originals[3:]
            meta = ElementTree.fromstring(archive.read("ComicInfo.xml"))
            assert meta.find("Pages/Page[@Bookmark='Datum']").get("Image") == "6"
        if order == "left":
            action("返回当前阅读位置")
    action("取消分半")
    expect(page.locator("#reader-page-label")).not_to_contain_text("半")
    assert page.request.get(page.locator(".page-view img").evaluate("im => im.currentSrc")).body() == originals[2]
    page.goto(detail)
    page.get_by_role("button", name="更多操作").click()
    assert sha256(download_cbz(page, "保存原 CBZ")).hexdigest() == digest
