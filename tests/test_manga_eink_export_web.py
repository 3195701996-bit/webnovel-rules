"""Exercise the detail menu with self-drawn calibration charts in real Chrome."""

import json
from io import BytesIO
from threading import Event
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw

expect = pytest.importorskip("playwright.sync_api").expect
TITLE = "色阶校准图册"
CHAPTER = "测线+02 & 50%"
DETAIL = "/manga_detail?source=xkcd&id=calibration&catalog=local"
ACTION = "导出墨水屏版"


@pytest.fixture
def charts(isolated_comic_library):
    _, root = isolated_comic_library
    book = root / "downloads" / "xkcd" / "calibration"
    chapters = []
    for index, (cid, name) in enumerate(
        [
            ("axis", "坐标轴"),
            (CHAPTER, "灰阶与色块"),
            ("partial", "未完成的试图"),
        ]
    ):
        folder = book / cid
        folder.mkdir(parents=True)
        image = Image.new("RGB", (144, 180), "white")
        draw = ImageDraw.Draw(image)
        for x in range(8, 136, 8):
            draw.line((x, 14, x, 88), fill=(24, x, 168), width=4)
        draw.line((8, 90, 136, 90), fill="black", width=2)
        draw.text((8, 100), f"Scan line {index + 1}", fill="black")
        image.save(folder / "0000.png")
        chapters.append(
            {
                "id": cid,
                "name": name,
                "download_page_count": 2 if cid == "partial" else 1,
            }
        )
    (book / "_info.json").write_text(
        json.dumps({"title": TITLE, "chapters": chapters}), encoding="utf-8"
    )
    return book


@pytest.fixture
def healthy_console(reader_browser):
    _, page = reader_browser
    problems = []
    page.on(
        "console",
        lambda msg: (
            problems.append(msg.text) if msg.type in {"warning", "error"} else None
        ),
    )
    yield
    assert not problems


@pytest.fixture
def detail(charts, reader_browser):
    base, page = reader_browser
    calls = []
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on(
        "request",
        lambda req: (
            calls.append(req)
            if urlsplit(req.url).path.endswith("/eink-export")
            else None
        ),
    )
    page.goto(base + DETAIL)
    expect(page).to_have_title(TITLE + " · 漫画详情")
    assert page.url == base + DETAIL
    yield page, calls
    assert not errors


def open_dialog(page):
    page.get_by_role("button", name="更多操作").click()
    page.get_by_role("button", name=ACTION, exact=True).click()
    dialog = page.get_by_role("dialog", name=ACTION)
    expect(dialog).to_be_visible()
    return dialog


def archive_from_ui(page, dialog, calls, expected, tmp_path):
    with page.expect_download(timeout=15000) as event:
        dialog.get_by_role("button", name="开始导出").click()
    item = event.value
    assert item.failure() is None
    assert item.suggested_filename.lower().endswith("." + expected["format"])
    assert [(r.method, r.url) for r in calls] == [("GET", item.url)]
    parts = urlsplit(item.url)
    assert parts.path == "/api/manga/xkcd/calibration/eink-export"
    assert parse_qs(parts.query) == {k: [v] for k, v in expected.items()}
    path = tmp_path / item.suggested_filename
    item.save_as(path)
    return path


@pytest.mark.usefixtures("healthy_console")
def test_full_book_default_cbz(detail, tmp_path):
    page, calls = detail
    dialog = open_dialog(page)
    scope = dialog.get_by_label("导出范围")
    expect(scope).to_be_enabled()
    assert set(scope.locator("option").all_text_contents()) == {
        "整本（本地完整章节）",
        "坐标轴",
        "灰阶与色块",
    }
    expect(scope).to_have_value("")
    dialog.screenshot(path=tmp_path / "desktop.png")
    path = archive_from_ui(
        page,
        dialog,
        calls,
        {
            "width": "1072",
            "height": "1448",
            "palette": "gray16",
            "format": "cbz",
            "direction": "auto",
        },
        tmp_path,
    )
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        pages = [name for name in archive.namelist() if name.lower().endswith(".png")]
        assert len(pages) == 2
        for name in pages:
            with Image.open(BytesIO(archive.read(name))) as image:
                assert image.size == (1072, 1448)
                assert image.mode == "L" and image.getcolors(16)


@pytest.mark.usefixtures("healthy_console")
def test_custom_chapter_epub(detail, tmp_path):
    page, calls = detail
    page.set_viewport_size({"width": 320, "height": 690})
    dialog = open_dialog(page)
    dialog.get_by_label("导出范围").select_option(label="灰阶与色块")
    preset = dialog.get_by_label("屏幕预设")
    width = dialog.get_by_label("宽度（像素）")
    height = dialog.get_by_label("高度（像素）")
    palette = dialog.get_by_label("色彩模式")
    preset.select_option("compact")
    expect(width).to_have_value("758")
    expect(height).to_have_value("1024")
    expect(palette).to_have_value("gray4")
    preset.select_option("color")
    expect(palette).to_have_value("color")
    dialog.get_by_label("文件格式").select_option("epub")
    dialog.get_by_label("阅读方向").select_option("rtl")
    for invalid in ["319", "4097", "320.5", ""]:
        width.fill(invalid)
        dialog.get_by_role("button", name="开始导出").click()
        assert not width.evaluate("el => el.validity.valid")
    assert not calls

    width.fill("320")
    height.fill("461")
    expect(preset).to_have_value("custom")
    assert dialog.evaluate("el => el.scrollWidth <= el.clientWidth")
    page.screenshot(path=tmp_path / "narrow.png")
    path = archive_from_ui(
        page,
        dialog,
        calls,
        {
            "width": "320",
            "height": "461",
            "palette": "color",
            "format": "epub",
            "direction": "rtl",
            "chapter_id": CHAPTER,
        },
        tmp_path,
    )
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        assert archive.read("mimetype") == b"application/epub+zip"
        container = ElementTree.fromstring(archive.read("META-INF/container.xml"))
        opf = container.find(".//{*}rootfile").get("full-path")
        spine = ElementTree.fromstring(archive.read(opf)).find("{*}spine")
        assert spine.get("page-progression-direction") == "rtl"
        pages = [name for name in archive.namelist() if name.lower().endswith(".png")]
        assert len(pages) == 1
        with Image.open(BytesIO(archive.read(pages[0]))) as image:
            assert image.size == (320, 461)
            assert any(
                r != g or g != b
                for _, (r, g, b) in image.convert("RGB").getcolors(1 << 16)
            )


def test_imported_original_with_no_extracted_chapters(
    charts, isolated_comic_library, reader_browser
):
    client, root = isolated_comic_library
    source = BytesIO()
    with ZipFile(source, "w") as archive:
        archive.write(charts / "axis" / "0000.png", "chart.png")
    imported = client.post(
        "/api/manga/import",
        query_string={"filename": TITLE + ".cbz"},
        data=source.getvalue(),
    )
    assert imported.status_code == 201
    cid = imported.json["comic_id"]
    book = root / "downloads" / "local_cbz" / cid
    for row in json.loads((book / "_info.json").read_text())["chapters"]:
        for page_file in (book / row["id"]).glob("*.png"):
            page_file.unlink()

    base, page = reader_browser
    page.goto(base + "/manga_detail?source=local_cbz&id=" + cid)
    dialog = open_dialog(page)
    scope = dialog.get_by_label("导出范围")
    expect(scope).to_be_enabled()
    assert scope.locator("option").all_text_contents() == ["整本（已导入的原书）"]
    dialog.get_by_label("文件格式").select_option("epub")
    dialog.get_by_label("色彩模式").select_option("gray4")
    dialog.get_by_label("宽度（像素）").fill("4096")
    dialog.get_by_label("高度（像素）").fill("320")
    with page.expect_download() as event:
        dialog.get_by_role("button", name="开始导出").click()
    assert event.value.failure() is None
    assert "chapter_id" not in parse_qs(urlsplit(event.value.url).query)
    with ZipFile(event.value.path()) as archive:
        assert archive.testzip() is None
        images = [name for name in archive.namelist() if name.endswith(".png")]
        assert len(images) == 1
        with Image.open(BytesIO(archive.read(images[0]))) as image:
            assert (
                image.size == (4096, 320) and image.mode == "L" and image.getcolors(4)
            )


def test_double_submit_and_retry_after_error(detail, charts):
    from flask import request, request_started

    from app import app

    page, calls = detail
    dialog = open_dialog(page)
    dialog.get_by_label("导出范围").select_option(CHAPTER)
    file = charts / CHAPTER / "0000.png"
    data = file.read_bytes()
    file.unlink()
    started, release = Event(), Event()
    page.expose_function("einkExportStarted", started.is_set)

    def hold_export(sender, **kwargs):
        if request.path.endswith("/eink-export"):
            started.set()
            release.wait(10)

    submit = dialog.get_by_role("button", name="开始导出")
    with request_started.connected_to(hold_export, app):
        try:
            submit.click()
            page.wait_for_function("() => window.einkExportStarted()", timeout=5000)
            expect(submit).to_be_disabled()
            dialog.locator("form").evaluate("form => form.requestSubmit()")
        finally:
            release.set()
    expect(dialog.get_by_role("status")).to_contain_text("本地缺少完整章节")
    expect(dialog.get_by_label("导出范围")).to_have_value(CHAPTER)
    assert len(calls) == 1
    assert calls[0].response().status == 404
    file.write_bytes(data)
    dialog.get_by_label("阅读方向").select_option("ltr")
    with page.expect_download() as event:
        submit.click()
    assert event.value.failure() is None
    assert len(calls) == 2 and parse_qs(urlsplit(calls[-1].url).query)["direction"] == [
        "ltr"
    ]
    page.keyboard.press("Escape")
    expect(page.get_by_role("button", name=ACTION)).to_be_focused()


def test_inventory_failure_empty_and_retry(detail):
    page, calls = detail
    attempts = []

    def inventory(route):
        attempts.append(1)
        if len(attempts) == 1:
            route.fulfill(status=503, json={"error": "目录暂不可用"})
        elif len(attempts) == 2:
            route.fulfill(
                json={
                    "ok": True,
                    "local_only": True,
                    "source": "xkcd",
                    "comic_id": "calibration",
                    "media": [],
                }
            )
        else:
            route.continue_()

    page.route("**/local-media", inventory)
    dialog = open_dialog(page)
    submit = dialog.get_by_role("button", name="开始导出")
    expect(dialog.get_by_role("status")).to_contain_text("目录暂不可用")
    expect(submit).to_be_disabled()
    dialog.get_by_role("button", name="重新读取").click()
    expect(dialog.get_by_role("status")).to_contain_text("暂无完整的本地章节")
    expect(submit).to_be_disabled()
    dialog.get_by_role("button", name="重新读取").click()
    expect(submit).to_be_enabled()
    dialog.get_by_role("button", name="返回").click()
    expect(page.get_by_role("button", name=ACTION)).to_be_focused()
    assert not calls
