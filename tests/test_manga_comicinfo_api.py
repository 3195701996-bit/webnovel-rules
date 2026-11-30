"""Export from an actual local shelf with personal edits and verifiable page order."""
import json
from io import BytesIO
from zipfile import ZipFile

import pytest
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


def survey_copy(book, rows, pages):
    book.mkdir(parents=True, exist_ok=True)
    if rows is not None:
        (book / "_info.json").write_text(json.dumps({"title": "岸线测绘", "chapters": rows}))
    for (chapter, index), data in pages.items():
        directory = book / chapter
        directory.mkdir(exist_ok=True)
        (directory / f"{index:04d}.png").write_bytes(data)


@pytest.mark.parametrize("source", ["copymanga", "copymanga_web"])
def test_export_and_inventory_share_complete_split_pages(isolated_comic_library, source):
    client, root = isolated_comic_library
    cid = "survey-sheets"
    first, second, reference = (image(color) for color in ("navy", "teal", "olive"))
    rows = [{"id": "span", "name": "第1话", "download_page_count": 2},
            {"id": "reference", "name": "第2话", "download_page_count": 1},
            {"id": "gap", "name": "第3话", "download_page_count": 3}]
    survey_copy(root / "downloads/copymanga" / cid, rows,
                {("span", 0): first, ("reference", 0): reference, ("gap", 0): first})
    survey_copy(root / "downloads/copymanga_web" / cid, rows,
                {("span", 1): second, ("gap", 2): second})
    # Reading a page online does not make it a permanent download.
    survey_copy(root / "cache/copymanga" / cid, None, {("gap", 1): reference})
    endpoint = f"/api/manga/{source}/{cid}"
    media = client.get(endpoint + "/local-media").get_json()["media"]
    assert [(r["id"], r["downloaded"], r["partial"]) for r in media] == [
        ("span", True, False), ("reference", True, False), ("gap", False, True)]
    base = endpoint + "/metadata-cbz"
    assert contents(client.get(base))[1] == [first, second, reference]
    assert contents(client.get(base, query_string={"chapter_id": "span"}))[1] == [first, second]
    assert client.get(base, query_string={"chapter_id": "gap"}).status_code == 404


@pytest.mark.parametrize("source", ["copymanga", "copymanga_web"])
@pytest.mark.parametrize("replica_root", ["downloads", "cache"])
def test_export_uses_bytes_and_count_from_matching_replica(isolated_comic_library, source, replica_root):
    client, root = isolated_comic_library
    cid = "survey-revision"
    first, second, stale = (image(color) for color in ("olive", "teal", "gray"))
    row = {"id": "shore", "name": "第1话"}
    survey_copy(root / "downloads/copymanga" / cid, [dict(row, download_page_count=3)], {("shore", 0): stale})
    survey_copy(root / replica_root / "copymanga_web" / cid, [dict(row, download_page_count=2)],
                {("shore", 0): first, ("shore", 1): second})
    base = f"/api/manga/{source}/{cid}/metadata-cbz"
    for query in ({}, {"chapter_id": "shore"}):
        info, data = contents(client.get(base, query_string=query))
        assert info.findtext("PageCount") == "2" and data == [first, second]


def test_unmatched_conflicting_copies_are_partial_even_when_their_union_has_two_pages(isolated_comic_library):
    client, root = isolated_comic_library
    cid = "survey-fragments"
    row = {"id": "gauge", "name": "水尺附图"}
    survey_copy(root / "downloads/copymanga" / cid, [dict(row, download_page_count=3)],
                {("gauge", 0): image("gray")})
    survey_copy(root / "downloads/copymanga_web" / cid, [dict(row, download_page_count=2)],
                {("gauge", 1): image("teal")})
    base = f"/api/manga/copymanga/{cid}"
    record, = client.get(base + "/local-media").get_json()["media"]
    assert record["partial"] and not record["downloaded"]
    assert client.get(base + "/metadata-cbz", query_string={"chapter_id": "gauge"}).status_code == 404


def test_catalog_page_count_does_not_make_read_cache_a_download(isolated_comic_library):
    client, root = isolated_comic_library
    cid = "survey-legacy"
    photo = image("teal")
    survey_copy(root / "downloads/copymanga" / cid, [{"id": "chart"}], {("chart", 0): photo})
    cache = root / "cache/copymanga_web" / cid
    survey_copy(cache, None, {("chart", 1): photo})
    (cache / "_info_full.json").write_text(json.dumps({"data": {"chapters": [
        {"id": "chart", "name": "剖面图", "download_page_count": 2}]}}))
    base = f"/api/manga/copymanga/{cid}"
    record, = client.get(base + "/local-media").get_json()["media"]
    assert record["name"] == "剖面图" and record["partial"] and not record["downloaded"]
    assert client.get(base + "/metadata-cbz").status_code == 404


def test_export_uses_catalog_names_and_never_numbers_an_unknown_id(isolated_comic_library):
    client, root = isolated_comic_library
    cid = "survey-catalog"
    ids = ["864321", "123456", "999999"]
    photos = [image(color) for color in ("navy", "olive", "teal")]
    rows = [{"id": key, "name": key, "download_page_count": 1} for key in ids]
    del rows[1]["name"]
    book = root / "downloads/copymanga" / cid
    survey_copy(book, rows, {(key, 0): photo for key, photo in zip(ids, photos)})
    catalog = root / "cache/copymanga_web" / cid
    catalog.mkdir(parents=True)
    labels = ["第1话", "第2话"]
    (catalog / "_info_full.json").write_text(json.dumps({"data": {
        "chapters": [{"id": key, "name": label} for key, label in zip(ids, labels)]}}))
    media = client.get(f"/api/manga/copymanga/{cid}/local-media").get_json()["media"]
    assert [r["name"] for r in media] == [*labels, ids[-1]]
    base = f"/api/manga/copymanga/{cid}/metadata-cbz"
    info, data = contents(client.get(base))
    assert data == photos
    assert [p.get("Bookmark") for p in info.findall("Pages/Page")][:2] == labels
    for n, (key, label) in enumerate(zip(ids, labels), 1):
        info, data = contents(client.get(base, query_string={"chapter_id": key}))
        assert info.findtext("Title") == "岸线测绘 · " + label
        assert info.findtext("Number") == str(n) and data == [photos[n - 1]]
    unknown, data = contents(client.get(base, query_string={"chapter_id": ids[-1]}))
    assert unknown.find("Number") is None and data == [photos[-1]]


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
