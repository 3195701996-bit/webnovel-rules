"""Fetch the selected edition from the same offline library used by the ordinary reader."""
import json
import posixpath
from io import BytesIO
from threading import Event, Thread
from zipfile import ZipFile

import pytest
from lxml import etree
from PIL import Image


def chart(color):
    output = BytesIO()
    Image.new("RGB", (42, 55), color).save(output, "PNG")
    return output.getvalue()


@pytest.fixture
def imported(isolated_comic_library):
    client, root = isolated_comic_library
    original = BytesIO()
    with ZipFile(original, "w") as source:
        source.writestr("第42话/1.png", chart("black"))
        source.writestr("第1卷/1.png", chart("white"))
        source.writestr("ComicInfo.xml", "<ComicInfo><Title>水尺观测图</Title><Manga>YesAndRightToLeft</Manga></ComicInfo>")
    raw = original.getvalue()
    r = client.post("/api/manga/import?filename=charts.cbz", data=raw)
    assert r.status_code == 201, r.json
    cid = r.json["comic_id"]
    path = root / "downloads/local_cbz" / cid
    chapters = json.loads((path / "_info.json").read_bytes())["chapters"]
    return client, "/api/manga/local_cbz/" + cid, path, raw, {c["name"]: c["id"] for c in chapters}


def png_pages(archive):
    return [Image.open(BytesIO(archive.read(name))) for name in archive.namelist() if name.endswith(".png")]


def epub_identifier(response):
    assert response.status_code == 200, response.get_json(silent=True)
    with ZipFile(BytesIO(response.data)) as archive:
        name, = [n for n in archive.namelist() if n.endswith(".opf")]
        return etree.fromstring(archive.read(name)).findtext(".//{*}identifier")


def test_imported_orientation_scope_original_and_stale_chapter(imported):
    client, base, path, raw, chapters = imported
    opts = {"height": 460, "width": 330, "palette": "gray4", "chapter_id": chapters["第42话"]}
    r = client.get(base + "/eink-export", query_string=opts)
    assert r.status_code == 200, r.get_json(silent=True)
    assert r.content_length == len(r.data) and r.cache_control.no_store
    assert r.mimetype == "application/vnd.comicbook+zip" and ".cbz" in r.headers["Content-Disposition"]
    with ZipFile(BytesIO(r.data)) as archive:
        page, = png_pages(archive)
        assert page.size == (330, 460) and page.getpixel((165, 230)) == 0
        info = etree.fromstring(archive.read("ComicInfo.xml"))
        assert info.findtext("Manga") == "YesAndRightToLeft"
        assert info.findtext("PageCount") == "1"
    assert client.get(base + "/eink-export?chapter_id=removed").status_code == 404
    assert client.get(base + "/original").data == raw
    (path / "original.cbz").write_bytes(raw + b"other revision")
    assert client.get(base + "/eink-export").status_code == 409


def test_downloaded_combined_editions_order_and_epub_offline_links(isolated_comic_library):
    client, root = isolated_comic_library
    cid = "shorelines"
    rows = [{"id": "weekly", "name": "第42话", "download_page_count": 1},
            {"id": "volume", "name": "第2卷", "download_page_count": 1},
            {"id": "unready", "name": "第43话", "download_page_count": 3}]
    for key, source, color in (("weekly", "copymanga", "red"), ("volume", "copymanga_web", "blue"),
                                ("unready", "copymanga", "orange")):
        book = root / "downloads" / source / cid
        (book / key).mkdir(parents=True)
        (book / key / "0000.png").write_bytes(chart(color))
        (book / "_info.json").write_text(json.dumps({"title": "岸线观测图志", "chapters": rows}, ensure_ascii=False))
    base = f"/api/manga/copymanga/{cid}/eink-export"
    r = client.get(base + "?format=epub&direction=rtl&palette=color&width=320&height=371")
    assert r.status_code == 200 and r.mimetype == "application/epub+zip", r.get_json(silent=True)
    assert r.content_length == len(r.data) and ".epub" in r.headers["Content-Disposition"]
    with ZipFile(BytesIO(r.data)) as archive:
        container = etree.fromstring(archive.read("META-INF/container.xml"))
        package_name = container.find(".//{*}rootfile").get("full-path")
        package = etree.fromstring(archive.read(package_name))
        manifest = {i.get("id"): i.get("href") for i in package.findall(".//{*}manifest/{*}item")}
        spine = package.find(".//{*}spine")
        assert spine.get("page-progression-direction") == "rtl"
        assert package.find(".//{*}meta[@property='rendition:layout']").text == "pre-paginated"
        mids = []
        for node in spine:
            xhtml_path = posixpath.join(posixpath.dirname(package_name), manifest[node.get("idref")])
            xhtml = etree.fromstring(archive.read(xhtml_path))
            img = xhtml.find(".//{*}img")
            if img is not None:
                href = img.get("src")
            else:
                img = xhtml.find(".//{*}image")
                href = img.get("href") or img.get("{http://www.w3.org/1999/xlink}href")
            image_path = posixpath.normpath(posixpath.join(posixpath.dirname(xhtml_path), href))
            with Image.open(BytesIO(archive.read(image_path))) as image:
                assert image.size == (320, 371)
                mids.append(image.getpixel((160, 180)))
        assert mids == [(0, 0, 255), (255, 0, 0)]
    edition_id = epub_identifier(r)
    alias = base.replace("/copymanga/", "/copymanga_web/")
    alternate_screen = client.get(alias + "?format=epub&width=350&height=400")
    assert epub_identifier(alternate_screen) == edition_id
    chapter = client.get(base + "?format=epub&chapter_id=weekly&width=320&height=320")
    assert epub_identifier(chapter) != edition_id
    assert client.get(base + "?chapter_id=unready").status_code == 404


@pytest.mark.parametrize("query", ["width=NaN", "width=319", "width=90000", "height=4097", "palette=red",
                                   "format=mobi", "direction=unspecified"])
def test_invalid_requests_do_not_start_file_work(isolated_comic_library, query):
    client, _ = isolated_comic_library
    r = client.get("/api/manga/copymanga/empty/eink-export?" + query)
    assert r.status_code == 400
    assert r.is_json


def test_large_book_can_be_retried_for_one_chapter_at_a_smaller_size(imported, monkeypatch):
    from engine.manga import local_cbz

    client, base, _, raw, chapters = imported
    monkeypatch.setattr(local_cbz, "MAX_ARCHIVE", 4096)
    large = client.get(base + "/eink-export?width=1600&height=2400")
    assert large.status_code == 409 and "按章导出" in large.json["error"]
    assert "降低屏幕分辨率" in large.json["error"]
    retry = client.get(base + "/eink-export", query_string={
        "width": 320, "height": 320, "chapter_id": chapters["第42话"],
    })
    assert retry.status_code == 200, retry.get_json(silent=True)
    assert client.get(base + "/original").data == raw


def test_concurrent_render_and_retry_after_a_failed_conversion(imported, monkeypatch):
    from app import app
    from engine.manga import eink_book

    client, base, _, raw, _ = imported
    entered, release = Event(), Event()
    original_writer = eink_book.write_eink_book
    def unavailable(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        raise OSError("temporary output unavailable")
    monkeypatch.setattr(eink_book, "write_eink_book", unavailable)
    failed = []
    def request_book():
        with app.test_client() as other:
            failed.append(other.get(base + "/eink-export").status_code)
    worker = Thread(target=request_book)
    worker.start()
    try:
        assert entered.wait(5)
        assert client.get(base + "/eink-export").status_code == 429
        assert client.get(base + "/original").data == raw
    finally:
        release.set()
        worker.join(10)
    assert failed == [503]
    monkeypatch.setattr(eink_book, "write_eink_book", original_writer)
    assert client.get(base + "/eink-export?width=320&height=320").status_code == 200
