"""Unmarked double-leaf scans, publisher overrides and older local editions."""
from io import BytesIO
import json
from zipfile import ZipFile

from PIL import Image
import pytest

from engine.manga import local_cbz


def plate(size, fmt="PNG", *, orientation=None, **options):
    data = BytesIO()
    with Image.new("RGB", size, (12, 60, 92)) as image:
        if orientation:
            exif = Image.Exif()
            exif[274] = orientation
            options["exif"] = exif
        image.save(data, format=fmt, **options)
    return data.getvalue()


def portfolio():
    portrait = plate((120, 180))
    wide = plate((240, 180))
    turned = plate((240, 180), "JPEG", orientation=6)
    xml = ('<ComicInfo><Manga>YesAndRightToLeft</Manga><Pages>'
           '<Page Image="0" Type="FrontCover"/>'
           '<Page Image="2" Type="Story"/>'
           '<Page Image="3" DoublePage="false"/>'
           '<Page Image="4" DoublePage="true"/>'
           '</Pages></ComicInfo>')
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for i, data in enumerate((wide, portrait, wide, wide, portrait, turned, portrait)):
            archive.writestr(f"海岸断面/{i:02d}." + ("jpg" if i == 5 else "png"), data)
        for i in range(4):
            archive.writestr(f"航道全景/{i:02d}.png", wide)
        archive.writestr("ComicInfo.xml", xml)
    return stream.getvalue(), wide


def test_untagged_spreads_old_and_new_imports_use_same_page_identity(isolated_comic_library, monkeypatch):
    client, root = isolated_comic_library
    raw, wide = portfolio()
    key = client.post("/api/manga/import?filename=survey.cbz", data=raw).json["key"]
    base = f"/api/manga/local_cbz/{key}"
    folder = root / "downloads" / "local_cbz" / key
    path = folder / "_info.json"
    current = json.loads(path.read_bytes())
    coastal, panorama = current["chapters"]
    assert coastal["name"] == "海岸断面" and coastal["double_pages"] == [2, 4]
    assert panorama["double_pages"] == []
    url = f"{base}/chapter/{coastal['id']}/urls?catalog=local"
    calls = []
    actual = local_cbz._header_size
    def counted(data):
        calls.append(len(data))
        return actual(data)
    monkeypatch.setattr(local_cbz, "_header_size", counted)
    new = client.get(url).json
    assert new["page_direction"] == "rtl" and new["double_pages"] == [2, 4]
    assert not calls and client.get(new["images"][2]["url"]).data == wide

    del current["spread_version"]
    coastal["double_pages"] = [4]
    original_info = json.dumps(current, ensure_ascii=False).encode()
    path.write_bytes(original_info)
    assert client.get(base).status_code == 200 and not calls
    for _ in range(2):
        assert client.get(url).json == new
    assert len(calls) == 7 and max(calls) <= 64 * 1024
    other = client.get(f"{base}/chapter/{panorama['id']}/urls").json
    assert other["double_pages"] == [] and len(calls) == 11
    assert path.read_bytes() == original_info
    assert client.get(base + "/original").data == raw
    # Keep reading the extracted pages even if the old original can no longer be inspected.
    original = folder / "original.cbz"
    external = folder / "other-edition.cbz"
    original.rename(external)
    original.symlink_to(external)
    assert client.get(url).json["double_pages"] == [4]
    original.unlink()
    original.write_bytes(b"damaged")
    assert client.get(url).json["double_pages"] == [4]


@pytest.mark.parametrize("fmt,kwargs", [
    ("JPEG", {}), ("JPEG", {"orientation": 6}), ("PNG", {}), ("GIF", {}),
    ("WEBP", {"lossless": True}), ("WEBP", {"lossless": False})])
def test_old_page_headers_match_decoded_display_shape(fmt, kwargs):
    raw = plate((240, 175), fmt, **kwargs)
    expected = (175, 240) if kwargs.get("orientation") else (240, 175)
    assert local_cbz._header_size(raw[:64 * 1024]) == expected
    assert local_cbz.page_info(raw, "断面图", local_cbz.IMAGE_FORMATS, oriented=True)[1:] == expected


@pytest.mark.parametrize("legacy", [False, True])
def test_export_marked_edition_preserves_all_leaves_and_reimports(isolated_comic_library, legacy):
    from xml.etree import ElementTree as ET
    client, root = isolated_comic_library
    raw, _ = portfolio()
    stream = BytesIO(raw)
    with ZipFile(stream, "a") as source:
        source.comment = "测绘日志".encode()
        source.writestr("校勘记录.txt", "坐标复核")
    raw = stream.getvalue()
    key = client.post("/api/manga/import?filename=断面.cbz", data=raw).json["key"]
    base = "/api/manga/local_cbz/" + key
    meta = root / "downloads" / "local_cbz" / key / "_info.json"
    if legacy:
        data = json.loads(meta.read_bytes())
        del data["spread_version"]
        data["chapters"][0]["double_pages"] = [4]
        meta.write_text(json.dumps(data))
    saved = meta.read_bytes()
    response = client.get(base + "/spread-cbz")
    assert response.status_code == 200 and response.content_length == len(response.data)
    with ZipFile(BytesIO(response.data)) as marked, ZipFile(BytesIO(raw)) as original:
        assert marked.namelist() == original.namelist() and marked.comment == original.comment
        assert all(marked.read(n) == original.read(n) for n in original.namelist() if n != "ComicInfo.xml")
        tree = ET.fromstring(marked.read("ComicInfo.xml"))
        pages = tree.findall("Pages/Page")
        assert tree.findtext("Manga") == "YesAndRightToLeft"
        assert [int(p.get("Image")) for p in pages] == list(range(11))
        assert [(p.get("Image"), p.get("DoublePage")) for p in pages if p.get("DoublePage")] == [
            ("2", "true"), ("3", "false"), ("4", "true")]
        assert pages[0].get("Type") == "FrontCover" and pages[2].get("Type") == "Story"
    imported = client.post("/api/manga/import?filename=带标记.cbz", data=response.data).json["key"]
    assert imported != key and client.get("/api/manga/local_cbz/" + imported).json["chapters"][0]["double_pages"] == [2, 4]
    assert client.get(base + "/original").data == raw and meta.read_bytes() == saved
    meta.with_name("original.cbz").write_bytes(b"changed")
    assert client.get(base + "/spread-cbz").status_code == 409


def test_export_creates_comicinfo_with_global_natural_indices(isolated_comic_library):
    from xml.etree import ElementTree as ET
    client, _ = isolated_comic_library
    raw = BytesIO()
    with ZipFile(raw, "w") as src:
        src.writestr("2/10.png", plate((240, 180)))
        src.writestr("2/2.png", plate((120, 180)))
        src.writestr("2/3.png", plate((120, 180)))
        src.writestr("1.png", plate((120, 180)))
    key = client.post("/api/manga/import?filename=航图.cbz", data=raw.getvalue()).json["key"]
    derived = client.get("/api/manga/local_cbz/" + key + "/spread-cbz")
    assert derived.status_code == 200
    with ZipFile(BytesIO(derived.data)) as output:
        tree = ET.fromstring(output.read("ComicInfo.xml"))
        assert tree.findtext("Title") == "航图"
        assert [p.get("Image") for p in tree.findall("Pages/Page") if p.get("DoublePage") == "true"] == ["3"]


def test_spread_metadata_preserves_publisher_extensions_and_schema_order(isolated_comic_library):
    from lxml import etree
    client, _ = isolated_comic_library
    raw = BytesIO()
    with ZipFile(raw, "w") as source:
        source.writestr("ComicInfo.xml", (
            '<ComicInfo xmlns="urn:comic-edition" xmlns:pub="urn:publisher">'
            '<Title>植物测绘</Title><!--print revision--><CommunityRating>4</CommunityRating>'
            '<pub:Edition issue="002">A</pub:Edition></ComicInfo>'))
        for index, width in enumerate((120, 240, 120)):
            source.writestr(f"{index}.png", plate((width, 180)))
    key = client.post("/api/manga/import?filename=field-survey.cbz", data=raw.getvalue()).json["key"]
    response = client.get("/api/manga/local_cbz/" + key + "/spread-cbz")
    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as marked:
        root = etree.fromstring(marked.read("ComicInfo.xml"))
        ns = {"c": "urn:comic-edition", "pub": "urn:publisher"}
        assert root.xpath("local-name(c:Pages/following-sibling::*[1])", namespaces=ns) == "CommunityRating"
        assert root.xpath("c:Pages/c:Page[@DoublePage='true']/@Image", namespaces=ns) == ["1"]
        assert root.xpath("pub:Edition[@issue='002']/text()", namespaces=ns) == ["A"]
        assert root.xpath("comment()")[0].text == "print revision"
