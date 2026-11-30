"""Export from an actual local shelf with personal edits and verifiable page order."""
import json
from io import BytesIO
from zipfile import ZipFile

from lxml import etree
from PIL import Image


def image(color):
    data = BytesIO()
    Image.new("RGB", (48, 64), color).save(data, "PNG", compress_level=0)
    return data.getvalue()


def contents(response):
    assert response.status_code == 200, response.get_json(silent=True)
    assert response.content_length == len(response.data)
    assert response.mimetype == "application/vnd.comicbook+zip"
    with ZipFile(BytesIO(response.data)) as archive:
        root = etree.fromstring(archive.read("ComicInfo.xml"))
        return root, [archive.read(key) for key in archive.namelist() if key.endswith(".png")]


def test_shelf_exports_complete_volumes_first_and_respects_requested_edition(isolated_comic_library):
    client, root = isolated_comic_library
    source, cid = "copymanga", "harbor-handbook"
    pages = {"volume": image("navy"), "weekly": image("olive"), "incomplete": image("gray")}
    rows = [
        {"id": "weekly", "name": "第42话", "download_page_count": 1},
        {"id": "incomplete", "name": "第43话", "download_page_count": 3},
        {"id": "volume", "name": "第1卷", "download_page_count": 1},
    ]
    for key, data in pages.items():
        # The older transport holds the collected volume.
        alias = "copymanga_web" if key == "volume" else source
        book = root / "downloads" / alias / cid
        folder = book / key
        folder.mkdir(parents=True)
        (folder / "0000.png").write_bytes(data)
        (book / "_info.json").write_text(json.dumps({
            "title": "潮位记录", "author": "港区测绘组", "chapters": rows}))
    endpoint = f"/api/manga/{source}/{cid}"
    revised = client.post(endpoint + "/personal-metadata", content_type="multipart/form-data", data={
        "revision": 0, "title": "潮位记录校订本", "description": "重核码头水准点。"})
    assert revised.status_code == 200, revised.json
    base = endpoint + "/metadata-cbz"
    info, data = contents(client.get(base))
    assert (info.findtext("Title"), info.findtext("Series"), info.findtext("Writer"), info.findtext("Summary")) == (
        "潮位记录校订本", "潮位记录", "港区测绘组", "重核码头水准点。")
    assert info.find("Volume") is None
    assert data == [pages["volume"], pages["weekly"]]
    info, data = contents(client.get(base, query_string={"chapter_id": "volume", "direction": "rtl"}))
    assert info.findtext("Volume") == "1" and info.findtext("Manga") == "YesAndRightToLeft"
    assert data == [pages["volume"]]
    chapter, data = contents(client.get(base, query_string={"chapter_id": "weekly"}))
    assert chapter.findtext("Number") == "42" and chapter.find("Volume") is None
    assert data == [pages["weekly"]]
    assert client.get(base, query_string={"chapter_id": "incomplete"}).status_code == 404
    assert client.get(base, query_string={"direction": "wrong"}).status_code == 400

    # The primary manifest can legitimately designate volume zero. A stale
    # extended or legacy transport manifest must not overwrite it.
    book = root / "downloads" / source / cid
    saved = json.loads((book / "_info.json").read_bytes())
    (book / "_info.json").write_text(json.dumps({**saved, "volume": 0}))
    (book / "_info_full.json").write_text(json.dumps({"data": {"volume": 3}}))
    info, data = contents(client.get(base))
    assert info.findtext("Volume") == "0" and data == [pages["volume"], pages["weekly"]]


def test_imported_export_preserves_publication_fields_and_verifies_original_identity(isolated_comic_library):
    client, root = isolated_comic_library
    file = BytesIO()
    photo = image("teal")
    with ZipFile(file, "w") as archive:
        archive.writestr("Harbor/001.png", photo)
        archive.writestr("ComicInfo.xml", "<ComicInfo><Title>潮位校样</Title><Series>港区测绘志</Series>"
                         "<Volume>3</Volume><Writer>岸线组</Writer><Publisher>测绘室</Publisher></ComicInfo>")
    initial = file.getvalue()
    result = client.post("/api/manga/import?filename=harbor.cbz", data=initial)
    assert result.status_code == 201, result.json
    cid = result.json["comic_id"]
    base = "/api/manga/local_cbz/" + cid
    revised = client.post(base + "/personal-metadata", content_type="multipart/form-data", data={"revision": 0, "title": "潮位复校稿", "description": ""})
    assert revised.status_code == 200, revised.json
    info, data = contents(client.get(base + "/metadata-cbz"))
    assert info.findtext("Title") == "潮位复校稿" and info.findtext("Volume") == "3"
    assert info.findtext("Writer") == "岸线组" and info.findtext("Publisher") == "测绘室"
    assert data == [photo]
    assert client.get(base + "/original").data == initial
    directory = root / "downloads" / "local_cbz" / cid
    manifest = directory / "_info.json"
    saved = json.loads(manifest.read_bytes())
    for mode in ("current", "before-series-was-preserved"):
        if mode != "current":
            saved.pop("series")
            saved.pop("volume")
            manifest.write_text(json.dumps(saved))
        fragment, data = contents(client.get(base + "/metadata-cbz", query_string={"chapter_id": saved["chapters"][0]["id"]}))
        assert fragment.findtext("Volume") == "3" and fragment.findtext("Series") == "港区测绘志"
        assert data == [photo]
    (directory / "original.cbz").write_bytes(initial + b"edited")
    assert client.get(base + "/metadata-cbz").status_code == 409
