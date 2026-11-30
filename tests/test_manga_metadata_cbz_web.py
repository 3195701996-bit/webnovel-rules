"""#074. Export self-authored survey sheets through Chrome and read the saved archive."""

import json
import re
from io import BytesIO
from threading import Event
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from flask import request, request_started
from PIL import Image, ImageDraw

expect = pytest.importorskip("playwright.sync_api").expect
ACTION = "导出带书目信息的 CBZ"
TITLE = "港湾断面测绘志"
VOLUME = "卷册+测段%21"
EPISODE = "断面 & 07"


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
    with (
        page.expect_response(
            lambda r: urlsplit(r.url).path.endswith("/metadata-cbz")
        ) as response,
        page.expect_download() as download,
    ):
        dialog.get_by_role("button", name="导出 CBZ", exact=True).click()
    assert response.value.ok and response.value.request.method == "GET"
    assert download.value.failure() is None
    assert download.value.suggested_filename.endswith(".cbz")
    download.value.save_as(filename)
    return parse_qs(urlsplit(response.value.url).query)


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


def test_complete_downloads_volume_and_chapter(downloaded, reader_browser, tmp_path):
    base, page = reader_browser
    page.set_viewport_size({"width": 320, "height": 750})
    page.goto(base + "/manga_detail?source=xkcd&id=survey-atlas&catalog=local")
    expect(page).to_have_title(TITLE + " · 漫画详情")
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


def test_imported_original_and_library_zip_have_separate_downloads(
    isolated_comic_library, reader_browser, tmp_path, monkeypatch
):
    from server import state

    base, page = reader_browser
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
    page.goto(base + "/library")
    with page.expect_download() as zipped:
        page.get_by_role("button", name=re.compile("打包 ZIP")).click()
    assert zipped.value.suggested_filename.endswith(".zip")
    with ZipFile(zipped.value.path()) as archive:
        assert "ComicInfo.xml" not in archive.namelist()
        assert set(pages) <= {archive.read(n) for n in archive.namelist()}


def test_cancel_before_and_during_export(downloaded, reader_browser):
    from app import app

    base, page = reader_browser
    page.goto(base + "/manga_detail?source=xkcd&id=survey-atlas&catalog=local")
    expect(page).to_have_title(TITLE + " · 漫画详情")
    exports, downloads = [], []
    page.on(
        "request",
        lambda r: (
            exports.append(r)
            if urlsplit(r.url).path.endswith("/metadata-cbz")
            else None
        ),
    )
    page.on("download", lambda download: downloads.append(download))
    dialog = open_export(page)
    dialog.get_by_label("导出范围").select_option(label="第2卷")
    dialog.get_by_role("button", name="取消").click()
    expect(dialog).to_be_hidden()
    expect(page.get_by_role("button", name=ACTION, exact=True)).to_be_focused()
    assert not exports and not downloads

    started, release = Event(), Event()

    def hold(sender, **kwargs):
        if request.path.endswith("/metadata-cbz"):
            started.set()
            release.wait(5)

    dialog = open_export(page)
    expect(dialog.get_by_label("导出范围")).to_have_value("")
    with request_started.connected_to(hold, app):
        try:
            dialog.get_by_role("button", name="导出 CBZ").click()
            assert started.wait(3)
            expect(dialog.get_by_role("button", name="导出 CBZ")).to_be_disabled()
            with page.expect_event(
                "requestfailed", predicate=lambda r: r.url == exports[0].url
            ):
                page.keyboard.press("Escape")
        finally:
            release.set()
    expect(dialog).to_be_hidden()
    expect(page.get_by_role("dialog", name="更多操作")).to_be_visible()
    assert len(exports) == 1 and not downloads


def test_selected_chapter_removed_before_export(
    downloaded, isolated_comic_library, reader_browser
):
    base, page = reader_browser
    _, root = isolated_comic_library
    page.goto(base + "/manga_detail?source=xkcd&id=survey-atlas&catalog=local")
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
    assert not response.value.ok
    assert parse_qs(urlsplit(response.value.url).query)["chapter_id"] == [EPISODE]
    expect(dialog.get_by_role("status")).to_contain_text("导出失败")
    expect(dialog.get_by_label("导出范围")).to_have_value(EPISODE)
    assert not downloads
