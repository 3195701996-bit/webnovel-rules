from io import BytesIO
import json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from PIL import Image


def cbl(name, *items):
    root = ET.Element("ReadingList")
    ET.SubElement(root, "Name").text = name
    books = ET.SubElement(root, "Books")
    for fields in items:
        ET.SubElement(books, "Book", fields)
    ET.SubElement(root, "Matchers")
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def comic(spec, title, color):
    root = ET.Element("ComicInfo")
    for field, value in {**spec, "Title":title}.items():
        ET.SubElement(root, field).text = value
    stream = BytesIO()
    with ZipFile(stream, "w") as book:
        book.writestr("ComicInfo.xml", ET.tostring(root, encoding="utf-8"))
        for index in range(2):
            page = BytesIO()
            Image.new("RGB", (48, 72), tuple(n + index for n in color)).save(page, format="PNG")
            book.writestr(f"{index+1}.png", page.getvalue())
    return stream.getvalue()


@pytest.fixture
def library(isolated_comic_library, monkeypatch):
    from server import state
    client, folder = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(folder))
    return client, folder


def test_versions_missing_duplicates_and_import_identity(library):
    client, folder = library
    api = "/api/read-lists"
    spec = {"Series":"海岸", "Number":"01A", "Volume":"2012", "Year":"2014"}
    refs = [{"Series":"海岸", "Number":"1A", "Volume":"2012"}, {"Series":"海岸","Number":"2"}]
    copies = [comic(spec, "海岸测绘", (x, 18, 33)) for x in (30, 70)]
    targets = []
    for n, data in enumerate(copies):
        uploaded = client.post("/api/manga/import", query_string={"filename":f"版{n}.cbz"}, data=data).json
        targets.append(uploaded["key"])
    work = {"kind":"manga", "source":"local_cbz", "key":targets[1], "local":True}
    label = client.post("/api/edition-links", json={"work":work,"action":"label","label":"修订本","revision":"0"})
    assert label.status_code == 200
    assert client.post("/api/edition-links", json={"work":work,"action":"prefer","revision":label.json["revision"]}).status_code == 200
    # Exercise a legacy import which predates the Number/Year manifest projection.
    manifest = folder / "downloads" / "local_cbz" / targets[1] / "_info.json"
    mt = json.loads(manifest.read_text())
    del mt["number"], mt["year"]
    manifest.write_text(json.dumps(mt))
    raw = cbl("先海岸后河口", *refs)
    created = client.post(api + "/import", data=raw)
    assert created.status_code == 201
    doc = created.json["list"]
    route = api + "/" + doc["id"]
    first, missing = doc["entries"]
    assert [first["status"], missing["status"]] == ["ambiguous", "missing"]
    assert first["book"] is None
    assert {b["target"]["comic_id"] for b in first["candidates"]} == set(targets)
    assert {b["year"] for b in first["candidates"]} == {"2014"}
    assert {b["edition"] for b in first["candidates"]} == {"", "修订本"}
    picked = first["candidates"][1]["target"]
    patch = dict(revision=doc["revision"], name="实地顺序", entries=[{"id":missing["id"]},{"id":first["id"],"target":picked}])
    assert client.put(route, json=patch).json["list"]["entries"][1]["book"]["target"] == picked
    assert client.put(route, json=patch).status_code == 409
    pos = dict(entry_id=first["id"],target=picked)
    assert client.post(route+"/position", json=pos).json == {"ok": True}
    again = client.post(api+"/import", data=raw).json
    assert again["created"] is False and again["list"]["name"] == "实地顺序"
    assert again["list"]["position"] == first["id"] and again["list"]["entries"][0]["id"] == missing["id"]
    second = client.post(api+"/import",data=cbl("另一份清单",refs[0])).json["list"]
    assert second["id"] != doc["id"] and second["position"] is None
    base = folder / "downloads" / "local_cbz" / picked["comic_id"] / picked["chapter_id"]
    next(base.glob("*.png")).unlink()
    removed = client.get(route).json["list"]["entries"][1]
    assert removed["status"] == "missing" and removed["target"] == picked
    assert client.post(route+"/position", json=pos).status_code == 409
    assert client.get(api+"/books",query_string={"q":"海岸"}).json["total"] == 1


def test_manual_list_and_bad_inputs(library):
    client, _ = library
    api = "/api/read-lists"
    for raw in (b'<html/>',b'<ReadingList>', b'<!DOCTYPE ReadingList><ReadingList/>', b'x'*(2*1024*1024+1)):
        assert client.post(api+"/import", data=raw).status_code in (400,413)
    assert client.get(api).json["lists"] == []
    spec = {"Series":"河口 (2020)", "Number":"2"}
    data = comic(spec,"水文",(1,2,3))
    client.post("/api/manga/import", query_string={"filename":"水文.cbz"}, data=data)
    matched = client.post(api+"/import", data=cbl("自动",{"Series":"河口","Number":"02","Volume":"2020"})).json["list"]
    assert matched["entries"][0]["book"]["series"] == "河口 (2020)"
    doc = client.post(api,json={"name":"现场"}).json["list"]
    route = api+"/"+doc["id"]
    t = client.get(api+"/books").json["books"][0]["target"]
    change = dict(revision=1,name="现场",entries=[{"target":t},{"target":t}])
    new = client.put(route,json=change).json["list"]
    one,two = new["entries"]
    assert one["id"] != two["id"] and one["target"] == two["target"]
    assert client.post(route+"/position",json={"entry_id":two["id"],"target":t}).json["ok"]
    bad = dict(change,revision=new["revision"],entries=[{"id":one["id"]},{"id":one["id"]}])
    assert client.put(route,json=bad).status_code == 400
    empty = client.put(route,json=dict(bad,entries=[])).json["list"]
    assert empty["position"] is None and empty["entries"] == []
    assert client.get(api+"/books").json["total"] == 1

def test_missing_volume_proof_requires_explicit_choice(library):
    client, _ = library
    data = comic({"Series":"桥梁","Number":"1"}, "独立版本", (5,7,9))
    client.post("/api/manga/import",query_string={"filename":"桥梁.cbz"},data=data)
    doc = client.post("/api/read-lists/import", data=cbl("卷核对",{"Series":"桥梁","Number":"1","Volume":"2"})).json["list"]
    row, = doc["entries"]
    assert row["book"] is None and row["match_count"] == 1 and row["status"] == "ambiguous"
    selected = row["candidates"][0]["target"]
    route = "/api/read-lists/" + doc["id"]
    assert client.post(route+"/position",json={"entry_id":row["id"],"target":selected}).status_code == 409
    new = client.put(route,json={"name":doc["name"],"revision":1,"entries":[{"id":row["id"],"target":selected}]})
    assert new.json["list"]["entries"][0]["book"]["target"] == selected
