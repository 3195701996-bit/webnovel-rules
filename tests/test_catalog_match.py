"""Local field selections must survive mismatches, concurrent edits and recovery."""
import io
import json

import pytest
from PIL import Image

from engine import open_library as ol


def art():
    b = io.BytesIO()
    Image.new("RGB", (64, 96), "#2d775f").save(b, "JPEG")
    return b.getvalue()


def fixture_get(url, limit):
    edition = dict(key="/books/OL102M", title="Harbour Charts", isbn_13=["9780141439518"],
                   publishers=["Survey Press"], publish_date="2003", covers=[101],
                   description="Illustrated tide tables.", works=[dict(key="/works/OL11W")])
    other = dict(edition, key="/books/OL101M", publish_date="1950", isbn_13=["9780141439587"])
    if "/search.json?" in url:
        data = {"docs": [dict(key="/works/OL11W", author_name=["Mariner"], editions=dict(docs=[
            dict(edition, isbn=edition["isbn_13"]), dict(other, isbn=other["isbn_13"])]))]}
    elif "/editions.json?" in url:
        data = dict(entries=[other, edition])
    elif "/books/OL102M.json" in url:
        data = edition
    elif "/books/OL101M.json" in url:
        data = other
    elif "/b/id/101-M.jpg" in url:
        return art()
    else:
        pytest.fail("unexpected upstream call " + url)
    return json.dumps(data).encode()


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    import app
    from server import state, novel_api
    books = tmp_path / "books"
    for mod in (state, novel_api):
        monkeypatch.setattr(mod, "BOOKS_DIR", str(books))
    monkeypatch.setattr(state, "MANGA_DIR", str(tmp_path / "manga"))
    ol._json.cache_clear()
    ol.cover.cache_clear()
    monkeypatch.setattr(ol, "_get", fixture_get)
    for key in ("port-a", "port-b"):
        folder = books / key
        folder.mkdir(parents=True)
        (folder / "_state.json").write_text(json.dumps(dict(
            book=dict(name="港口校订本", author="我的署名", book_url="urn:qa:" + key, intro="旧简介", source_uid="local"),
            chapters=[dict(url="urn:one",name="潮汐表")], completed=[], failed={}, local_import=dict(format="txt"))))
    yield app.app.test_client(), books
    ol._json.cache_clear()
    ol.cover.cache_clear()


def choose(client, base):
    row, = client.post(base, json=dict(action="search", isbn="0-14-143951-3")).json["items"]
    return client.post(base, json=dict(action="preview", candidate=row["candidate"])).json


def test_version_selection_and_undo(catalog):
    client, books = catalog
    base = "/api/books/port-a/catalog-match"
    orig = (books/"port-a"/"_state.json").read_bytes()
    assert client.post(base, json=dict(action="search", isbn="9780141439519")).status_code == 400
    rows = client.post(base, json=dict(action="search", title="Harbour Charts",author="Mariner")).json["items"]
    assert len(rows) == 2
    editions = client.post(base, json=dict(action="editions",candidate=rows[0]["candidate"])).json["items"]
    assert [r["date"] for r in editions] == ["1950","2003"]
    p = choose(client, base)
    assert p["current"]["author"] == "我的署名"
    assert client.get(p["cover"]).data == art()
    body = dict(action="apply", token=p["token"], fields=["description","cover"], edits=dict(description="我的校订"))
    assert client.post(base.replace("port-a","port-b"),json=body).status_code == 409
    assert client.post(base,json=dict(body,fields=[])).status_code == 400
    assert not (books/"port-a"/"_metadata.json").exists()
    saved = client.post(base,json=body).json
    assert saved["restorable"] and "OL102M" in saved["matched"]
    assert client.post(base,json=body).status_code == 409
    detail = client.get("/api/books/port-a").json
    assert (detail["name"],detail["author"],detail["intro"]) == ("港口校订本","我的署名","我的校订")
    assert client.get("/api/books/port-a/local-cover").data == art()
    assert client.post(base,json=dict(action="restore",revision=p["revision"])).status_code == 409
    assert not client.post(base,json=dict(action="restore", revision=saved["revision"])).json["restorable"]
    assert client.get("/api/books/port-a").json["intro"] == "旧简介"
    assert client.get("/api/books/port-a/local-cover").status_code == 204
    assert (books/"port-a"/"_state.json").read_bytes() == orig


def test_manga_manual_edit_kept_after_restore(catalog):
    client,_ = catalog
    prefix = "/api/manga/xkcd/harbour"
    manual = prefix + "/personal-metadata"
    base = prefix + "/catalog-match"
    assert client.post(manual, data=dict(title="个人版", description="旧简介",revision=0),
                       content_type="multipart/form-data").status_code == 200
    p = choose(client,base)
    assert "author" not in p["fields"]
    saved = client.post(base,json=dict(action="apply",token=p["token"],fields=["title","description","cover"])).json
    rec = client.get(manual).json
    assert client.get(rec["cover"]).data == art()
    client.post(manual,data=dict(title="后来手改",description=rec["description"],revision=rec["revision"]),
                content_type="multipart/form-data")
    assert client.post(base,json=dict(action="restore",revision=saved["revision"])).status_code == 409
    data = client.post(base,json=dict(action="restore",revision=client.get(base).json["revision"])).json
    assert data["kept"] == ["书名"]
    assert client.get(manual).json == dict(title="后来手改",description="旧简介",cover="",revision=4)


def test_error_retry_and_no_cross_edition_candidate(catalog, monkeypatch):
    client, books = catalog
    base = "/api/books/port-a/catalog-match"
    args = dict(action="search",isbn="9780141439518")
    calls = []
    def fail_once(url, limit):
        calls.append(url)
        if len(calls)==1:
            raise ol.CatalogUnavailable("故障夹具")
        return fixture_get(url,limit)
    monkeypatch.setattr(ol,"_get",fail_once)
    assert client.post(base,json=args).status_code == 503
    row, = client.post(base,json=args).json["items"]
    assert client.post(base.replace("port-a","port-b"),json=dict(action="preview",candidate=row["candidate"])).status_code == 409
    assert all("port-a" not in url and "urn:" not in url for url in calls)
    assert list((books/"port-a").iterdir()) == [books/"port-a"/"_state.json"]


def test_pending_receipt_recovers_after_interrupted_finalization(catalog, monkeypatch):
    from server import catalog_match
    client, books = catalog
    base = "/api/books/port-a/catalog-match"
    p = choose(client, base)
    write = catalog_match.atomic_write
    def fail_compaction(path, data):
        if path.name == "_catalog_match_undo.json" and "pending" not in data:
            raise OSError("simulated interruption")
        write(path, data)
    monkeypatch.setattr(catalog_match, "atomic_write", fail_compaction)
    assert client.post(base,json=dict(action="apply",token=p["token"],fields=["title"])).status_code == 200
    saved = client.get(base).json
    assert saved["restorable"] and saved["current"]["title"] == "Harbour Charts"
    # Re-previewing the same value cannot replace the original recovery point.
    p = choose(client, base)
    assert client.post(base,json=dict(action="apply",token=p["token"],fields=["title"])).json["unchanged"]
    assert client.post(base,json=dict(action="restore",revision=saved["revision"])).status_code == 200
    assert not client.get(base).json["restorable"]
    assert client.get("/api/books/port-a").json["name"] == "港口校订本"


def test_matched_fields_not_baked_into_source_and_manual_repair_survives(catalog):
    from engine.novel_metadata import metadata_snapshot, save_metadata
    from server.state import load_book_state
    client, books = catalog
    path = books/"port-a"/"_state.json"
    base = "/api/books/port-a/catalog-match"
    p = choose(client,base)
    assert client.post(base,json=dict(action="apply",token=p["token"],fields=["title","description"])).status_code == 200
    assert load_book_state(str(path), include_catalog=False)["book"]["name"] == "港口校订本"
    assert load_book_state(str(path))["book"]["name"] == "Harbour Charts"
    save_metadata(str(path), metadata_snapshot(str(path))[1], {"name":"后续校订"})
    result = client.post(base,json=dict(action="restore",revision=client.get(base).json["revision"]))
    assert result.json["kept"] == ["书名"]
    assert client.get("/api/books/port-a").json["name"] == "后续校订"
    assert client.get("/api/books/port-a").json["intro"] == "旧简介"


def test_alt_edition_pages_are_explicit_and_target_bound(catalog, monkeypatch):
    client, _ = catalog
    base = "/api/books/port-a/catalog-match"
    contacted = []
    def fetch(url, limit):
        contacted.append(url)
        raw = fixture_get(url, limit)
        if "/editions.json?" in url and "offset=0" in url:
            return json.dumps(dict(json.loads(raw), links={"next": "/works/OL11W/editions.json?offset=12"})).encode()
        return raw
    monkeypatch.setattr(ol, "_get", fetch)
    candidate = client.post(base, json=dict(action="search",title="Harbour Charts",author="Mariner")).json["items"][0]
    result = client.post(base, json=dict(action="editions",candidate=candidate["candidate"])).json
    assert result["next"] and len(contacted) == 2
    assert client.post(base.replace("port-a","port-b"), json=dict(action="editions",page=result["next"])).status_code == 409
    assert not client.post(base, json=dict(action="editions",page=result["next"])).json["next"]
    assert "offset=12" in contacted[-1]


def test_preview_rechecks_isbn_against_edition_and_marks_work_description(catalog, monkeypatch):
    client, books = catalog
    base = "/api/books/port-a/catalog-match"
    original = (books / "port-a" / "_state.json").read_bytes()
    candidate, = client.post(base, json=dict(action="search", isbn="0141439513")).json["items"]
    raw = json.loads(fixture_get(ol.SITE + "/books/OL102M.json", 1 << 20))
    def fetch(url, limit):
        if "/books/OL102M.json" in url:
            return json.dumps(raw).encode()
        if "/works/OL11W.json" in url:
            return b'{"description":"Shared work description"}'
        return fixture_get(url, limit)
    monkeypatch.setattr(ol, "_get", fetch)
    raw["isbn_13"] = ["9780141439587"]
    req = dict(action="preview", candidate=candidate["candidate"])
    assert "ISBN" in client.post(base, json=req).json["error"]
    ol._json.cache_clear()
    raw["isbn_13"] = ["9780141439518"]
    del raw["description"]
    preview = client.post(base, json=req).json
    assert preview["fields"]["description"] == "Shared work description" and "同作" in preview["notice"]
    assert (books / "port-a" / "_state.json").read_bytes() == original
