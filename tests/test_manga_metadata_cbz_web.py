"""#074. Export self-authored survey sheets through Chrome and read the saved archive."""

import asyncio
import base64
import json
import os
import re
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile
from zlib import crc32

import pytest
from flask import request, request_finished, request_started
from PIL import Image, ImageDraw

expect = pytest.importorskip("playwright.sync_api").expect
ACTION = "导出带书目信息的 CBZ"
TITLE = "港湾断面测绘志"
VOLUME = "卷册+测段%21"
EPISODE = "断面 & 07"
DETAIL = "/manga_detail?source=xkcd&id=survey-atlas&catalog=local"


@pytest.fixture
def exports():
    """Count every request reaching the packer, including accidental HEADs/retries."""
    from app import app

    calls = []

    def record(sender, **kwargs):
        if request.path.endswith("/metadata-cbz"):
            calls.append(request.method)

    with request_started.connected_to(record, app):
        yield calls


@pytest.fixture
def http_browser(reader_browser):
    # Chrome treats localhost as secure. Resolve a LAN-style name to the same
    # isolated server so downloads and same-origin checks run as on phone HTTP.
    base, control = reader_browser
    origin = base.replace("127.0.0.1", "survey.local")
    with control.context.browser.browser_type.launch(
        channel="chrome",
        args=["--host-resolver-rules=MAP survey.local 127.0.0.1", "--no-proxy-server"],
    ) as browser:
        page = browser.new_page(
            is_mobile=True, has_touch=True, viewport={"width": 320, "height": 750}
        )
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(origin + "/")
                else route.abort()
            ),
        )
        yield origin, page


def sheet(index):
    image = Image.new("RGB", (100 + index, 144), "#edf3ed")
    draw = ImageDraw.Draw(image)
    for x in range(0, image.width, 12):
        draw.line((x, 0, x, 144), fill="#c2d4cf")
    draw.line(
        [(0, 96), (22, 67), (43, 80 - index), (68, 44 + index), (100, 20)],
        fill="#336862",
        width=3,
    )
    draw.text((8, 120), f"Station {index}", fill="#214438")
    out = BytesIO()
    image.save(out, format="PNG")
    return out.getvalue()


@pytest.fixture
def downloaded(isolated_comic_library, monkeypatch):
    from server import manga_api

    _, root = isolated_comic_library
    monkeypatch.setattr(
        manga_api, "_manga_adapter", lambda _: SimpleNamespace(name="测绘室")
    )
    book = root / "downloads" / "xkcd" / "survey-atlas"
    pages = {
        VOLUME: [sheet(1), sheet(2)],
        EPISODE: [sheet(3)],
        "incomplete": [sheet(4)],
    }
    for cid, images in pages.items():
        folder = book / cid
        folder.mkdir(parents=True)
        for i in reversed(range(len(images))):
            (folder / f"{i:04}.png").write_bytes(images[i])
    (book / "_info.json").write_text(
        json.dumps(
            {
                "title": TITLE,
                "description": "潮沟剖面记录",
                "author": "测绘室",
                "page_direction": "rtl",
                "chapters": [
                    {"id": EPISODE, "name": "第7话 断面", "download_page_count": 1},
                    {
                        "id": "incomplete",
                        "name": "待补测图幅",
                        "download_page_count": 2,
                    },
                    {"id": VOLUME, "name": "第2卷", "download_page_count": 2},
                ],
            }
        ),
        encoding="utf-8",
    )
    return pages


def open_export(page):
    more = page.get_by_role("dialog", name="更多操作")
    if not more.is_visible():
        page.get_by_role("button", name="更多操作").click()
    more.get_by_role("button", name=ACTION, exact=True).click()
    dialog = page.get_by_role("dialog", name=ACTION)
    expect(dialog).to_be_visible()
    return dialog


def save(page, dialog, filename):
    with page.expect_download() as download:
        dialog.get_by_role("button", name="导出 CBZ", exact=True).click()
    assert download.value.failure() is None
    assert urlsplit(download.value.url).path.endswith("/metadata-cbz")
    assert download.value.suggested_filename.endswith(".cbz")
    download.value.save_as(filename)
    return parse_qs(urlsplit(download.value.url).query)


def read_saved(path, expected):
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        names = archive.namelist()
        assert names.count("ComicInfo.xml") == 1
        assert [
            archive.read(name) for name in names if name.endswith(".png")
        ] == expected
        info = ElementTree.fromstring(archive.read("ComicInfo.xml"))
    assert info.tag == "ComicInfo" and int(info.findtext("PageCount")) == len(expected)
    return info


@pytest.fixture
def picker(reader_browser, downloaded):
    base, page = reader_browser
    page.goto(base + DETAIL)
    dialog = open_export(page)
    # Substitute only the native chooser. Chrome supplies the real disk-backed
    # file handle, writable stream, fetch and transactional close/abort.
    page.evaluate("""async () => {
        const root = await navigator.storage.getDirectory();
        const file = await root.getFileHandle('survey.cbz', {create:true});
        const initial = await file.createWritable();
        await initial.write('original');
        await initial.close();
        window.surveyFile = file;
        window.showSaveFilePicker = async options => {
            if (!navigator.userActivation.isActive) throw Error('missing user gesture');
            window.surveyName = options.suggestedName;
            return file;
        };
        const createWritable = file.createWritable.bind(file);
        file.createWritable = async () => window.surveyWriter = await createWritable();
        for (const method of ['blob', 'arrayBuffer', 'bytes', 'text']) {
            const original = Response.prototype[method];
            if (!original) continue;
            Response.prototype[method] = function(...args) {
                if (this.ok && this.url.includes('/metadata-cbz?')) throw Error('whole-body read');
                return original.apply(this, args);
            };
        }
    }""")
    return page, dialog


def test_picker_streams_saved_file(picker, downloaded, exports):
    page, dialog = picker
    dialog.get_by_label("导出范围").select_option(VOLUME)
    dialog.get_by_label("阅读方向").select_option("ltr")
    dialog.get_by_role("button", name="导出 CBZ").click()
    expect(dialog.get_by_role("status")).to_have_text("CBZ 已保存。")
    assert page.evaluate("window.surveyName") == TITLE + " · 第2卷-书目版.cbz"
    # Read back only this small fixture after the native writer has closed.
    saved = page.evaluate("""async () =>
        btoa(String.fromCharCode(...new Uint8Array(await (await surveyFile.getFile()).arrayBuffer())))
    """)
    info = read_saved(BytesIO(base64.b64decode(saved)), downloaded[VOLUME])
    assert (
        info.findtext("Volume") == "2" and info.findtext("Manga") != "YesAndRightToLeft"
    )
    assert exports == ["GET"]


def test_picker_unavailable_uses_native_download_once(
    picker, downloaded, exports, tmp_path
):
    page, dialog = picker
    page.evaluate("""() => {
        window.showSaveFilePicker = async () => { throw new DOMException('blocked', 'SecurityError'); };
    }""")
    path = tmp_path / "native.cbz"
    save(page, dialog, path)
    read_saved(path, downloaded[VOLUME] + downloaded[EPISODE])
    assert exports == ["GET"]


def test_destination_write_error_does_not_repack(picker, exports):
    page, dialog = picker
    page.evaluate("""() => {
        surveyFile.createWritable = async () => { throw new DOMException('空间不足', 'QuotaExceededError'); };
    }""")
    dialog.get_by_role("button", name="导出 CBZ").click()
    expect(dialog.get_by_role("status")).to_contain_text("导出失败：空间不足")
    assert (
        page.evaluate("async () => (await surveyFile.getFile()).text()") == "original"
    )
    assert exports == ["GET"]


def test_picker_cancel_before_request_and_http_error(
    picker, isolated_comic_library, exports
):
    page, dialog = picker
    button = dialog.get_by_role("button", name="导出 CBZ")
    page.evaluate("""() => {
        window.surveyPicker = window.showSaveFilePicker;
        window.showSaveFilePicker = async () => { throw new DOMException('cancel', 'AbortError'); };
    }""")
    button.click()
    expect(dialog.get_by_role("status")).to_have_text("已取消保存。")
    assert exports == []

    page.evaluate("() => { window.showSaveFilePicker = window.surveyPicker; }")
    dialog.get_by_label("导出范围").select_option(EPISODE)
    book = isolated_comic_library[1] / "downloads" / "xkcd" / "survey-atlas"
    (book / EPISODE / "0000.png").unlink()
    button.click()
    expect(dialog.get_by_role("status")).to_contain_text("HTTP 404 · 本地缺少完整章节")
    expect(button).to_be_enabled()
    assert (
        page.evaluate("async () => (await surveyFile.getFile()).text()") == "original"
    )
    assert exports == ["GET"]


@pytest.fixture
def paused_transfer():
    from app import app

    release = Event()

    def slow_transfer(sender, response, **kwargs):
        if request.path.endswith("/metadata-cbz"):
            original = response.response

            def chunks():
                try:
                    iterator = iter(original)
                    first = next(iterator)
                    yield first[:512]
                    release.wait(15)
                    yield first[512:]
                    yield from iterator
                finally:
                    original.close()

            response.response = chunks()

    with request_finished.connected_to(slow_transfer, app):
        try:
            yield
        finally:
            release.set()


def test_cancel_active_file_write(picker, paused_transfer, exports):
    page, dialog = picker
    dialog.get_by_role("button", name="导出 CBZ").click()
    page.wait_for_function("window.surveyWriter?.locked")
    dialog.get_by_role("button", name="取消").click()
    page.wait_for_function("!window.surveyWriter.locked")
    expect(dialog).to_be_hidden()
    assert (
        page.evaluate("async () => (await surveyFile.getFile()).text()") == "original"
    )
    assert exports == ["GET"]


def test_cancel_in_browser_downloads(
    downloaded, http_browser, paused_transfer, exports
):
    base, page = http_browser
    page.goto(base + DETAIL)
    dialog = open_export(page)
    with page.expect_download() as saving:
        dialog.get_by_role("button", name="导出 CBZ").click()
    expect(dialog.get_by_role("status")).to_contain_text("浏览器下载列表")
    saving.value.cancel()
    assert saving.value.failure() == "canceled"
    assert exports == ["GET"]


@pytest.mark.skipif(
    os.getenv("WR_TEST_LARGE_CBZ") != "1", reason="opt-in ~1 GiB download"
)
def test_near_gib_http_download(
    downloaded, isolated_comic_library, http_browser, exports
):
    base, page = http_browser
    book = isolated_comic_library[1] / "downloads" / "xkcd" / "survey-atlas"
    folder = book / VOLUME
    # Two self-authored, uncompressed full-size sheets alternate over 84 pages.
    # Hard links keep fixture disk usage small; the exported ZIP stores every page.
    checksums = []
    for i in range(84):
        path = folder / f"{i:04}.png"
        if i < 2:
            with Image.open(BytesIO(downloaded[VOLUME][i])) as original:
                original.resize((2048, 2048)).save(path, compress_level=0)
            checksums.append(crc32(path.read_bytes()))
        else:
            path.hardlink_to(folder / f"{i % 2:04}.png")
    manifest = book / "_info.json"
    info = json.loads(manifest.read_text())
    volume = next(ch for ch in info["chapters"] if ch["id"] == VOLUME)
    volume["download_page_count"] = 84
    manifest.write_text(json.dumps(info))

    page.goto(base + DETAIL)
    dialog = open_export(page)
    dialog.get_by_label("导出范围").select_option(VOLUME)
    with page.expect_download(timeout=120_000) as saving:
        dialog.get_by_role("button", name="导出 CBZ").click()
    assert urlsplit(saving.value.url).path.endswith("/metadata-cbz")
    path = saving.value.path()
    assert (1008 << 20) <= path.stat().st_size < (1 << 30)
    with ZipFile(path) as archive:
        assert archive.testzip() is None
        pages = [
            entry for entry in archive.infolist() if entry.filename.endswith(".png")
        ]
        assert [entry.CRC for entry in pages] == checksums * 42
        xml = ElementTree.fromstring(archive.read("ComicInfo.xml"))
        assert (
            xml.findtext("Title") == TITLE + " · 第2卷"
            and xml.findtext("PageCount") == "84"
        )
        assert [int(p.get("Image")) for p in xml.findall("Pages/Page")] == list(
            range(84)
        )
    assert exports == ["GET"]


def test_complete_downloads_volume_and_chapter(
    downloaded, http_browser, tmp_path, exports
):
    base, page = http_browser
    page.goto(base + DETAIL)
    expect(page).to_have_title(TITLE + " · 漫画详情")
    assert not page.evaluate("window.isSecureContext")
    dialog = open_export(page)
    scope = dialog.get_by_label("导出范围")
    expect(scope).to_be_enabled()
    expect(scope.locator("option")).to_have_text(
        ["整册（所有完整下载的章节）", "第2卷", "第7话 断面"]
    )
    bounds = dialog.bounding_box()
    assert 0 <= bounds["x"] and bounds["x"] + bounds["width"] <= 320
    for selection, label, direction, expected in [
        ("", None, "auto", downloaded[VOLUME] + downloaded[EPISODE]),
        (VOLUME, "第2卷", "ltr", downloaded[VOLUME]),
        (EPISODE, "第7话 断面", "rtl", downloaded[EPISODE]),
    ]:
        if label:
            scope.select_option(label=label)
        dialog.get_by_label("阅读方向").select_option(direction)
        file = tmp_path / f"{direction}.cbz"
        args = save(page, dialog, file)
        assert args == (
            {"chapter_id": [selection], "direction": [direction]}
            if selection
            else {"direction": [direction]}
        )
        info = read_saved(file, expected)
        assert info.findtext("Title") == (TITLE + " · " + label if label else TITLE)
        assert info.findtext("Summary") == "潮沟剖面记录"
        assert info.findtext("Writer") == "测绘室"
        assert info.findtext("Series") == TITLE
        if selection == VOLUME:
            assert info.findtext("Volume") == "2"
        assert (info.findtext("Manga") == "YesAndRightToLeft") == (direction != "ltr")
        assert [int(p.get("Image")) for p in info.findall("Pages/Page")] == list(
            range(len(expected))
        )
    assert exports == ["GET"] * 3


def test_imported_original_and_library_zip_have_separate_downloads(
    isolated_comic_library, http_browser, tmp_path, monkeypatch
):
    from server import state

    base, page = http_browser
    original = BytesIO()
    pages = [sheet(6), sheet(5)]
    members = ["图册/10.png", "图册/2.png"]
    with ZipFile(original, "w") as archive:
        for name, payload in zip(members, pages):
            archive.writestr(name, payload)
        archive.writestr(
            "ComicInfo.xml",
            f"<ComicInfo><Title>{TITLE}</Title><Writer>观潮组</Writer>"
            "<Manga>YesAndRightToLeft</Manga></ComicInfo>",
        )
    page.goto(base + "/library")
    page.get_by_label("导入 TXT、EPUB 或 CBZ").set_input_files(
        {
            "name": TITLE + ".cbz",
            "mimeType": "application/vnd.comicbook+zip",
            "buffer": original.getvalue(),
        }
    )
    page.get_by_role("link", name="打开作品").click()
    expect(page).to_have_title(TITLE + " · 漫画详情")
    dialog = open_export(page)
    path = tmp_path / "whole.cbz"
    expect(dialog.get_by_label("阅读方向")).to_have_value("auto")
    assert save(page, dialog, path) == {"direction": ["auto"]}
    info = read_saved(path, pages)
    with ZipFile(path) as saved_book:
        assert [
            name for name in saved_book.namelist() if name.endswith(".png")
        ] == members
    assert [info.findtext(k) for k in ("Title", "Writer", "Manga")] == [
        TITLE,
        "观潮组",
        "YesAndRightToLeft",
    ]
    dialog.get_by_role("button", name="关闭").click()
    more = page.get_by_role("dialog", name="更多操作")
    with page.expect_download() as saved:
        more.get_by_role("link", name="保存原 CBZ").click()
    assert saved.value.path().read_bytes() == original.getvalue()
    expect(more.get_by_role("link", name="导出跨页标记版 CBZ")).to_be_visible()

    # The isolated runner has no background library scanner.
    cid = parse_qs(urlsplit(page.url).query)["id"][0]
    stats = state._manga_stats_compute_entry("local_cbz", cid)
    monkeypatch.setitem(
        state._manga_lib_stats, state._manga_stats_skey("local_cbz", cid), stats
    )
    page.goto(base + "/library?tab=downloaded")
    with page.expect_download() as zipped:
        page.get_by_role("button", name=re.compile("打包 ZIP")).click()
    assert zipped.value.suggested_filename.endswith(".zip")
    with ZipFile(zipped.value.path()) as archive:
        assert "ComicInfo.xml" not in archive.namelist()
        assert set(pages) <= {archive.read(n) for n in archive.namelist()}


def test_cancel_before_and_during_export(downloaded, http_browser, exports):
    from app import app

    base, page = http_browser
    page.goto(base + DETAIL)
    expect(page).to_have_title(TITLE + " · 漫画详情")
    downloads = []
    page.on("download", lambda download: downloads.append(download))
    dialog = open_export(page)
    dialog.get_by_label("导出范围").select_option(label="第2卷")
    dialog.get_by_role("button", name="取消").click()
    expect(dialog).to_be_hidden()
    expect(page.get_by_role("button", name=ACTION, exact=True)).to_be_focused()
    assert not exports and not downloads

    started, release = Event(), Event()
    page.expose_function("waitForCbzRequest", lambda: asyncio.to_thread(started.wait, 3))

    def hold(sender, **kwargs):
        if request.path.endswith("/metadata-cbz"):
            started.set()
            release.wait(5)

    dialog = open_export(page)
    expect(dialog.get_by_label("导出范围")).to_have_value("")
    with request_started.connected_to(hold, app):
        try:
            dialog.get_by_role("button", name="导出 CBZ").click()
            # Wait off the Playwright thread so it can forward the iframe GET to Flask.
            assert page.evaluate("() => window.waitForCbzRequest()")
            expect(dialog.get_by_role("button", name="导出 CBZ")).to_be_disabled()
            with page.expect_event(
                "requestfailed",
                predicate=lambda r: urlsplit(r.url).path.endswith("/metadata-cbz"),
            ):
                page.keyboard.press("Escape")
        finally:
            release.set()
    expect(dialog).to_be_hidden()
    expect(page.get_by_role("dialog", name="更多操作")).to_be_visible()
    assert exports == ["GET"] and not downloads


def test_selected_chapter_removed_before_export(
    downloaded, isolated_comic_library, http_browser, exports
):
    base, page = http_browser
    _, root = isolated_comic_library
    page.goto(base + DETAIL)
    expect(page).to_have_title(TITLE + " · 漫画详情")
    dialog = open_export(page)
    dialog.get_by_label("导出范围").select_option(label="第7话 断面")
    (root / "downloads" / "xkcd" / "survey-atlas" / EPISODE / "0000.png").unlink()
    downloads = []
    page.on("download", lambda download: downloads.append(download))
    with page.expect_response(
        lambda r: urlsplit(r.url).path.endswith("/metadata-cbz")
    ) as response:
        dialog.get_by_role("button", name="导出 CBZ").click()
    assert response.value.status == 404
    assert parse_qs(urlsplit(response.value.url).query)["chapter_id"] == [EPISODE]
    expect(dialog.get_by_role("status")).to_contain_text("HTTP 404 · 本地缺少完整章节")
    expect(dialog.get_by_role("button", name="导出 CBZ")).to_be_enabled()
    expect(dialog.get_by_label("导出范围")).to_have_value(EPISODE)
    assert exports == ["GET"] and not downloads
