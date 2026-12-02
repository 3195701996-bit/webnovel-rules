from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from PIL import Image


def test_originals_conflicts_and_portable_edition_round_trip(isolated_comic_library):
    client, _ = isolated_comic_library
    colors = ["red", "blue", "green", "orange"]
    raw = BytesIO()
    with ZipFile(raw, "w") as z:
        for i, color in enumerate(colors):
            data = BytesIO()
            height = 80 if i == 1 else 160
            Image.new("RGB", (height // 2, height), color).save(data, "PNG")
            z.writestr(f"{'a' if i < 3 else 'b'}/{i}.png", data.getvalue())
        z.writestr("ComicInfo.xml", '<ComicInfo><Manga>YesAndRightToLeft</Manga><PageCount>4</PageCount>'
                   '<Pages><Page Image="1" Type="FrontCover" Bookmark="Seam"/>'
                   '<Page Image="3" Bookmark="Appendix"/></Pages></ComicInfo>')
        z.writestr("extras.txt", b"field notebook")
    original = raw.getvalue()

    def imported(data):
        result = client.post("/api/manga/import?filename=field-notes.cbz", data=data)
        base = "/api/manga/local_cbz/" + result.json["key"]
        first, second = client.get(base).json["chapters"]
        return base, base + "/chapter/" + first["id"], base + "/chapter/" + second["id"]

    base, a, b = imported(original)
    def edit(path, n, side, previous=None):
        return client.post(path + "/half-spreads", json={"first": n, "side": side, "previous": previous})
    assert edit(a, 1, "right").status_code == 200
    assert edit(a, 1, "left").status_code == 409
    assert edit(a, 2, "right").status_code == 409
    assert edit(a, 3, "left").status_code == 409
    assert edit(b, 1, "left").status_code == 409
    assert client.get(a + "/urls").json["count"] == 3
    joined = client.get(a + "/urls?joined=1").json
    assert joined["page_numbers"] == [1, 3] and joined["double_pages"] == [0]
    png = client.get(joined["images"][0]["url"]).data
    with Image.open(BytesIO(png)) as im:
        assert im.size == (80, 80)
        assert im.getpixel((39, 40))[:3] == (0, 0, 255)
        assert im.getpixel((40, 40))[:3] == (255, 0, 0)
    out = client.get(base + "/spread-cbz").data
    with ZipFile(BytesIO(out)) as z:
        assert z.read("extras.txt") == b"field notebook"
        assert z.read("a/000001.png") == png
        xml = ElementTree.fromstring(z.read("ComicInfo.xml"))
        assert xml.findtext("PageCount") == "3"
        first, _, appendix = xml.findall("Pages/Page")
        assert first.attrib == dict(Image="0", DoublePage="true", Type="FrontCover", Bookmark="Seam")
        assert appendix.get("Image") == "2" and appendix.get("Bookmark") == "Appendix"
    _, new_a, new_b = imported(out)
    new = client.get(new_a + "/urls").json
    assert new["count"] == 2 and new["double_pages"] == [0] and new["page_direction"] == "rtl"
    assert client.get(new["images"][0]["url"]).data == png
    assert client.get(new_b + "/urls").json["count"] == 1
    assert edit(a, 1, "remove", "right").status_code == 200
    assert client.get(a + "/urls?joined=1").json["page_numbers"] == [1, 2, 3]
    assert client.get(base + "/original").data == original
