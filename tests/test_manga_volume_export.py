"""#072. Exercise saved editions through the catalog, exporter and both importers."""

import json
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from PIL import Image


def page(color, fmt="PNG"):
    stream = BytesIO()
    Image.new("RGB", (60, 84), color).save(stream, fmt)
    return stream.getvalue()


def upload(client, data):
    result = client.post("/api/manga/import?filename=harbor.cbz", data=data)
    assert result.status_code in (200, 201), result.json
    return "/api/manga/local_cbz/" + result.json["comic_id"]


@pytest.fixture
def anthology(isolated_comic_library):
    client, root = isolated_comic_library
    album = BytesIO()
    images = [
        page("teal"),
        page("olive", "JPEG"),
        page("navy", "GIF"),
        page("coral", "WEBP"),
    ]
    with ZipFile(album, "w") as book:
        for name, image in reversed(
            list(
                zip(
                    [
                        "航线/第1卷/第1话/2.png",
                        "航线/第1卷/第1话/10.jpg",
                        "航线/第1卷/第2话/1.gif",
                        "航线/第2卷/第1话/1.webp",
                    ],
                    images,
                )
            )
        ):
            book.writestr(name, image)
        book.writestr(
            "ComicInfo.xml",
            "<ComicInfo><Title>港湾色谱</Title><Series>色样</Series>"
            "<Writer>测绘组</Writer><Manga>YesAndRightToLeft</Manga><Pages>"
            '<Page Image="1" DoublePage="true" Bookmark="灯塔"/><Page Image="3" Bookmark="航标"/>'
            "</Pages></ComicInfo>",
        )
    return client, root, upload(client, album.getvalue()), images


def selection(plan, ids, formats=("cbz", "epub")):
    return {
        "revision": plan["revision"],
        "volumes": list(ids),
        "formats": list(formats),
    }


def test_exact_download_scope_and_conflicts(isolated_comic_library, monkeypatch):
    from server import manga_volume_export as exporter

    client, root = isolated_comic_library
    endpoint = "/api/manga/copymanga/atlas/volume-export"
    folder = root / "downloads/copymanga/atlas"
    alias = root / "downloads/copymanga_web/atlas"
    rows = [
        {"id": "episode-2", "name": "第2话", "group": "Vol.1"},
        {"id": "episode-1", "name": "第1话", "group": "Vol.1"},
        {"id": "reprint", "name": "第1卷"},
        {"id": "first", "name": "第1卷"},
        {"id": "absent", "name": "尾声"},
        {"id": "partial", "name": "第2卷 第1话"},
    ]
    for i, row in enumerate(rows):
        row["download_page_count"] = 2 if row["id"] == "partial" else 1
        if row["id"] == "absent":
            continue
        directory = (alias if row["id"] == "episode-2" else folder) / row["id"]
        directory.mkdir(parents=True)
        (directory / "0000.png").write_bytes(page((20, i * 32, 120)))
    manifest = {"title": "港湾色谱", "chapters": rows}
    for directory in (folder, alias):
        (directory / "_info.json").write_text(json.dumps(manifest))
    plan = client.get(endpoint).json
    scopes = {tuple(r["id"] for r in s["chapters"]): s for s in plan["volumes"]}
    grouped = scopes["episode-1", "episode-2"]
    assert (grouped["label"], grouped["pages"], grouped["missing"]) == ("Vol.1", 2, 0)
    assert (
        scopes["absent",]["label"] == "未分卷章节" and scopes["absent",]["missing"] == 1
    )
    assert scopes["partial",]["label"] == "第2卷" and scopes["partial",]["missing"] == 1
    duplicate_names = [scopes["first",]["id"], scopes["reprint",]["id"]]
    assert len(set(duplicate_names)) == 2
    exported = client.post(endpoint, json=selection(plan, duplicate_names, ["cbz"]))
    assert exported.status_code == 200, exported.json
    with ZipFile(BytesIO(exported.data)) as package:
        assert len(set(package.namelist())) == 2
        copies = []
        for name in package.namelist():
            with ZipFile(BytesIO(package.read(name))) as cbz:
                copies.append(
                    cbz.read(next(n for n in cbz.namelist() if n.endswith(".png")))
                )
        assert set(copies) == {
            (folder / key / "0000.png").read_bytes() for key in ("first", "reprint")
        }
    for ids, formats, code in [
        ([], ["epub"], 400),
        ([grouped["id"]], [], 400),
        ([grouped["id"]] * 2, ["cbz"], 400),
        (["episode-1"], ["cbz"], 400),
        ([grouped["id"]], ["pdf"], 400),
        ([scopes["partial",]["id"]], ["cbz"], 409),
    ]:
        assert (
            client.post(endpoint, json=selection(plan, ids, formats)).status_code
            == code
        )
    other = client.post(
        endpoint.replace("/atlas/", "/other/"), json=selection(plan, [grouped["id"]])
    )
    assert other.status_code == 409
    target = alias / "episode-2/0000.png"
    original = target.read_bytes()
    target.write_bytes(page("red"))
    request = selection(plan, [grouped["id"]])
    assert client.post(endpoint, json=request).status_code == 409
    refreshed = client.get(endpoint).json
    assert grouped["id"] in {s["id"] for s in refreshed["volumes"]}
    writer = exporter.write_color_epub

    def change_after_conversion(*args, **kwargs):
        writer(*args, **kwargs)
        target.write_bytes(original)

    monkeypatch.setattr(exporter, "write_color_epub", change_after_conversion)
    failed = client.post(endpoint, json=selection(refreshed, [grouped["id"]]))
    assert (
        failed.status_code == 409
        and failed.is_json
        and "Content-Disposition" not in failed.headers
    )


@pytest.mark.parametrize("source", ["komga", "xkcd"])
def test_offline_book_identity_and_volume_zero(isolated_comic_library, source):
    client, root = isolated_comic_library
    cid = "a" * 32 + "~series" if source == "komga" else "series"
    folder = root / "downloads" / source / cid
    rows = []
    for i in range(2):
        key = f"book-{i}"
        (folder / key).mkdir(parents=True)
        (folder / key / "0000.png").write_bytes(page("olive" if i else "blue"))
        rows.append(
            {
                "id": key,
                "name": "潮位",
                "number": str(i),
                "group": f"第 {i} 册" if source == "komga" else "正篇",
                "download_page_count": 1,
            }
        )
    manifest = folder / "_info.json"
    manifest.write_text(json.dumps({"title": "潮汐表", "volume": 0, "chapters": rows}))
    endpoint = f"/api/manga/{source}/{cid}/volume-export"
    plan = client.get(endpoint).json
    first = plan["volumes"][0]
    if source == "komga":
        assert [(r["label"], r["pages"]) for r in plan["volumes"]] == [
            ("第 0 册 · 潮位", 1),
            ("第 1 册 · 潮位", 1),
        ]
    else:
        assert (first["label"], first["pages"], len(plan["volumes"])) == ("第0卷", 2, 1)
    saved = client.post(endpoint, json=selection(plan, [first["id"]], ["cbz"]))
    with (ZipFile(BytesIO(saved.data)) as package,
          ZipFile(BytesIO(package.read(package.namelist()[0]))) as cbz):
        assert ET.fromstring(cbz.read("ComicInfo.xml")).findtext("Volume") == "0"
    if source == "komga":
        rows[0]["name"] = "校订潮位"
        manifest.write_text(json.dumps({"title": "潮汐表", "chapters": rows[::-1]}))
        refreshed = client.get(endpoint).json
        assert [r["id"] for r in refreshed["volumes"] if "校订" in r["label"]] == [
            first["id"]
        ]
        assert (
            client.post(endpoint, json=selection(plan, [first["id"]])).status_code
            == 409
        )


def check_epub(data, expected):
    with ZipFile(BytesIO(data)) as epub:
        assert (
            epub.namelist()[0] == "mimetype"
            and epub.read("mimetype") == b"application/epub+zip"
        )
        opf = ET.fromstring(epub.read("EPUB/package.opf"))
        items = {m.get("id"): m for m in opf.findall(".//{*}manifest/{*}item")}
        spine = opf.find("{*}spine")
        assert spine.get("page-progression-direction") == "rtl"
        pages = []
        for ref in spine:
            item = items[ref.get("idref")]
            xhtml = ET.fromstring(epub.read("EPUB/" + item.get("href")))
            image = xhtml.find(".//{*}img")
            assert (image.get("width"), image.get("height")) == ("60", "84")
            pages.append(epub.read("EPUB/" + image.get("src")))
        assert pages == expected
        nav = ET.fromstring(epub.read("EPUB/nav.xhtml"))
        return opf.findtext(".//{*}identifier"), [
            a.text for a in nav.findall(".//{*}nav[1]//{*}a")
        ]


def test_imported_nested_volume_round_trip(anthology, monkeypatch):
    from server import novel_api

    client, root, base, images = anthology
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(root / "novels"))
    endpoint = base + "/volume-export"
    plan = client.get(endpoint).json
    v1, v2 = plan["volumes"]
    assert [(r["label"], r["pages"]) for r in (v1, v2)] == [
        ("航线/第1卷", 3),
        ("航线/第2卷", 1),
    ]
    assert v1["chapters"][0]["id"].startswith("ch_")
    result = client.post(endpoint, json=selection(plan, [v2["id"], v1["id"]]))
    assert result.status_code == 200, result.json
    assert result.content_length == len(result.data)
    identifiers = []
    with ZipFile(BytesIO(result.data)) as package:
        assert len(set(package.namelist())) == 4 and package.testzip() is None
        for name in package.namelist():
            volume = 1 if "第1卷" in name else 2
            expected = images[:3] if volume == 1 else images[3:]
            data = package.read(name)
            if name.endswith(".cbz"):
                with ZipFile(BytesIO(data)) as cbz:
                    xml = ET.fromstring(cbz.read("ComicInfo.xml"))
                    assert (xml.findtext("Series"), xml.findtext("Volume")) == (
                        "色样",
                        str(volume),
                    )
                    mark = xml.find(
                        "Pages/Page[@Bookmark='灯塔']"
                        if volume == 1
                        else "Pages/Page[@Bookmark='航标']"
                    )
                    assert mark.get("Image") == ("1" if volume == 1 else "0")
                imported = upload(client, data)
                detail = client.get(imported).json
                read = []
                for row in detail["chapters"]:
                    urls = client.get(imported + "/chapter/" + row["id"] + "/urls").json
                    read.extend(
                        client.get(image["url"]).data for image in urls["images"]
                    )
                assert read == expected
            else:
                uid, toc = check_epub(data, expected)
                identifiers.append(uid)
                assert ("灯塔" if volume == 1 else "航标") in toc
                saved = client.post("/api/books/import?filename=harbor.epub", data=data)
                assert saved.status_code == 201, saved.json
                novel = "/api/books/" + saved.json["key"]
                assert client.get(novel + "/original").data == data
    assert len(set(identifiers)) == 2
    selected_names = package.namelist()
    result = client.post(endpoint, json=selection(plan, [v2["id"]], ["epub"]))
    with ZipFile(BytesIO(result.data)) as package:
        (member,) = package.namelist()
        assert member in selected_names
        assert check_epub(package.read(member), images[3:])[0] == identifiers[1]
    original = root / "downloads/local_cbz" / base.split("/")[-1] / "original.cbz"
    original.write_bytes(original.read_bytes() + b"third-party change")
    for view in (plan, client.get(endpoint).json):
        assert (
            client.post(endpoint, json=selection(view, [v2["id"]])).status_code == 409
        )


@pytest.mark.parametrize("width", [320, 1280])
def test_chrome_detail_download_and_recheck(anthology, reader_browser, width, tmp_path):
    expect = pytest.importorskip("playwright.sync_api").expect
    client, root, base, images = anthology
    origin, desktop = reader_browser
    if width == 320:
        page = desktop.context.browser.new_page(
            is_mobile=True, has_touch=True, viewport={"width": 320, "height": 730}
        )
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(origin + "/")
                else route.abort()
            ),
        )
    else:
        page = desktop
    cid = base.split("/")[-1]
    page.set_viewport_size({"width": width, "height": 730})
    original = root / "downloads/local_cbz" / cid / "original.cbz"
    page.goto(origin + "/library")
    page.get_by_label("导入 TXT、EPUB 或 CBZ").set_input_files(
        {
            "name": "港湾色谱.cbz",
            "mimeType": "application/vnd.comicbook+zip",
            "buffer": original.read_bytes(),
        }
    )
    page.get_by_role("link", name="打开作品").click()
    page.get_by_role("button", name="更多操作").click()
    action = page.get_by_role("button", name="按卷与格式导出")
    action.focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog", name="按卷与格式导出")
    first = dialog.get_by_role("checkbox", name="航线/第1卷")
    expect(first).to_be_enabled()
    if width == 320:
        first.tap()
    else:
        first.focus()
        page.keyboard.press("Space")
    dialog.get_by_role("checkbox", name="固定版式 EPUB").check()
    dialog.locator("summary").first.click()
    expect(dialog.get_by_text("航线/第1卷/第2话", exact=True)).to_be_visible()
    expect(dialog.get_by_text("ZIP 内将包含 2 个文件", exact=False)).to_be_visible()
    assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")
    button = dialog.get_by_role("button", name="下载组合包（ZIP）")
    original.touch()
    button.click()
    expect(dialog.get_by_role("status")).to_contain_text("变动")
    dialog.get_by_role("button", name="重新核对").click()
    dialog.get_by_role("checkbox", name="航线/第2卷").check()
    dialog.get_by_role("checkbox", name="固定版式 EPUB").check()
    page.screenshot(path=tmp_path / f"volume-selection-{width}.png")
    with page.expect_download() as saved:
        button.click()
    assert saved.value.failure() is None
    saved.value.save_as(tmp_path / "组合.zip")
    with ZipFile(tmp_path / "组合.zip") as package:
        assert len(package.namelist()) == 2
        for name in package.namelist():
            assert "第2卷" in name and "/" not in name
            dest = tmp_path / Path(name).name
            dest.write_bytes(package.read(name))
            if name.endswith(".epub"):
                check_epub(dest.read_bytes(), images[3:])
            else:
                assert (
                    client.get(upload(client, dest.read_bytes()))
                    .json["title"]
                    .endswith("航线/第2卷")
                )
    page.keyboard.press("Escape")
    expect(action).to_be_focused()
