"""One integrated build: real file import, close Chrome, reopen the same disk profile."""
import io
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from test_book_transfer import libraries as libraries
from test_pdf_columns import show_tools

expect = pytest.importorskip("playwright.sync_api").expect
ASSETS = Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets"
SOUTH = "南岸测站记录：校核完成，读至这里。"


def test_unsupported_ebook_format_has_no_partial_import(libraries):
    client, use = libraries
    root = use("unsupported-format")
    response = client.post("/api/books/import?filename=field-notes.mobi", data=b"unsupported ebook container")
    assert response.status_code == 400
    assert "TXT" in response.json["error"] and "EPUB" in response.json["error"] and "PDF" in response.json["error"]
    assert not list((root / "books").glob("*"))


@pytest.mark.parametrize("width", [360, 1180])
@pytest.mark.parametrize("asset,format", [
    ("local_formats/测站手记.txt", "txt"),
    ("local_formats/沿岸观测图记.epub", "epub"),
    ("pdf151/two-columns.pdf", "pdf"),
])
def test_actual_import_and_cold_profile_resume(libraries, reader_browser, tmp_path, asset, format, width):
    client, use = libraries
    root = use("local-formats")
    base, initial = reader_browser
    browser_type = initial.context.browser.browser_type
    initial.context.browser.close()
    profile = tmp_path / "chrome-profile"
    errors, outside = [], []

    def open_page(context):
        page = context.pages[0] if context.pages else context.new_page()
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        def route(request):
            if request.request.url.startswith(base + "/"):
                request.continue_()
            else:
                outside.append(request.request.url)
                request.abort()
        page.route("**/*", route)
        return page

    def assert_pdf(page):
        show_tools(page)
        expect(page.locator("#mode")).to_be_enabled()
        expect(page.locator("output")).to_have_text("第 2 / 2 页 · 整页")
        image = Image.open(io.BytesIO(page.locator("main").screenshot())).convert("RGB")
        w = min(image.width, image.height * 2 / 3)
        h = w * 1.5
        assert image.getpixel((round((image.width - w)/2 + w*.25), round((image.height - h)/2 + h*.15))) == (214, 207, 250)

    with browser_type.launch_persistent_context(str(profile), channel="chrome", viewport={"width": width, "height": 800}) as context:
        page = open_page(context)
        page.goto(base + "/library?tab=downloaded")
        with page.expect_response(lambda r: "/api/books/import?" in r.url) as uploaded:
            page.locator("#local-book-file").set_input_files(str(ASSETS / asset))
        assert uploaded.value.status == 201, uploaded.value.text()
        open_work = page.get_by_role("link", name="打开作品", exact=True)
        expect(open_work).to_be_visible()
        key = parse_qs(urlsplit(open_work.get_attribute("href")).query)["key"][0]
        detail = client.get("/api/books/" + key).json
        assert detail["original_format"] == format
        original = root / "books" / key / ("original." + format)
        assert original.read_bytes() == (ASSETS / asset).read_bytes()
        open_work.click()
        if format == "pdf":
            show_tools(page)
            expect(page.locator("#mode")).to_be_enabled()
            slider = page.get_by_role("slider", name="PDF 原页进度")
            slider.focus()
            page.keyboard.press("End")
            assert_pdf(page)
        else:
            assert [chapter["name"] for chapter in detail["chapters"]] == ["第一章 北岸", "第二章 南岸"]
            # The import opens the detail page; enter the ordinary reader first.
            if "/reader?" not in page.url:
                page.locator("#read-btn").click()
            expect(page.locator("#paper")).to_contain_text("北岸测站记录")
            if not page.locator("#toc-chapter-2").is_visible():
                if not page.locator("#toc-toggle").is_visible():
                    page.locator("#reveal-reader-tools").focus()
                    page.locator("#reveal-reader-tools").press("Enter")
                page.locator("#toc-toggle").click()
            with page.expect_response(lambda r: r.url.endswith("/progress") and r.request.method == "POST"
                                      and r.request.post_data_json.get("idx") == 2) as saved:
                page.locator("#toc-chapter-2").click()
                expect(page.locator("#paper")).to_contain_text(SOUTH)
            assert saved.value.ok
            assert client.get("/api/books/" + key + "/progress").json["idx"] == 2
        page.screenshot(path=str(tmp_path / f"{format}-{width}-seed.png"))

    # Full Chrome process exit; keep only its ordinary on-disk user profile.
    with browser_type.launch_persistent_context(str(profile), channel="chrome", viewport={"width": width, "height": 800}) as context:
        page = open_page(context)
        page.goto(base + "/library?tab=downloaded")
        title = detail["name"]
        page.get_by_role("link", name=title, exact=True).click()
        if format == "pdf":
            assert_pdf(page)
        else:
            page.locator("#read-btn").click()
            expect(page.locator("#paper")).to_contain_text(SOUTH)
            expect(page.locator("#toolbar-chapter")).to_contain_text("第二章 南岸")
            if format == "epub":
                figure = page.locator("#paper img")
                expect(figure).to_have_count(1)
                page.wait_for_function("document.querySelector('#paper img')?.naturalWidth === 80")
        assert original.read_bytes() == (ASSETS / asset).read_bytes()
        assert not page.locator("vite-error-overlay,nextjs-portal").count()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(tmp_path / f"{format}-{width}-cold.png"))
    assert not errors
    assert not outside
