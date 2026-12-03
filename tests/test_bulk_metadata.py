"""Real edition stores, including interruption between a record write and its batch receipt."""
import hashlib
import io
import json
from zipfile import ZipFile

import pytest
from PIL import Image

from test_book_transfer import libraries as libraries

API = "/api/bulk-metadata"


@pytest.fixture
def mixed(libraries):
    client, use = libraries
    root = use("bulk")
    keys = []
    for label in ("甲", "乙", "丙"):
        added = client.post("/api/books/import", query_string={"filename":"潮汐.txt"},
                            data=f"第一章 海港\n{label}版港口观察记录。\n第二章 山谷\n次日的观察。".encode())
        assert added.status_code == 201, added.json
        keys.append(added.json["key"])
    page = io.BytesIO()
    Image.new("RGB", (140,180), "#557588").save(page, "PNG")
    buf = io.BytesIO()
    with ZipFile(buf, "w") as z:
        z.writestr("01.png", page.getvalue())
        z.writestr("ComicInfo.xml", "<ComicInfo><Title>潮汐</Title><Series>沿岸旧集</Series></ComicInfo>")
    added = client.post("/api/manga/import?filename=潮汐.cbz", data=buf.getvalue())
    assert added.status_code == 201, added.json
    manga = added.json["key"]
    (root / "book_progress.json").write_text(json.dumps({keys[0]: {"idx":1,"paragraph":4}}))
    (root / "manga/_history.json").write_text(json.dumps({"local_cbz:"+manga: {"pos":"海港 P1","ts":100}}))
    items = client.get(API).json["items"]
    by_key = {row["key"]:row["id"] for row in items}
    selection = [by_key[key] for key in (keys[0], keys[1], manga)]
    return client, root, keys, manga, selection


def originals(root):
    names = {"_state.json", "original.txt", "original.cbz", "_info.json", "book_progress.json", "_history.json"}
    return {p.relative_to(root):hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.name in names or p.suffix == ".cache"}


def planned(client, selection):
    req = dict(selection=selection, edits=dict(author="林岚", series="海港观测", description="新编说明"))
    report = client.post(API, json=dict(action="preview", **req)).json
    return dict(action="apply", batch=report["batch"], revision=report["revision"], **req)


def test_partial_apply_resume_and_undo_after_record_commit(mixed, monkeypatch):
    from server import catalog_match
    client, root, keys, manga, ids = mixed
    before = originals(root)
    req = planned(client, ids)
    assert not (root / "bulk-metadata").exists()
    write = catalog_match.Edition.write
    def interrupt(book, record):
        write(book, record)
        raise OSError("stop after replacing one edition")
    monkeypatch.setattr(catalog_match.Edition, "write", interrupt)
    assert client.post(API, json=req).status_code == 503
    stored = client.get(API, query_string={"batch":req["batch"]}).json
    assert stored["status"] == "pending"
    assert [r["fields"]["series"]["applied"] for r in stored["rows"]] == [True,False,False]
    assert originals(root) == before
    assert not (root / "books" / keys[2] / "_metadata.json").exists()
    monkeypatch.setattr(catalog_match.Edition, "write", write)
    assert client.post(API, json={"action":"resume","batch":req["batch"]}).json["status"] == "applied"
    assert client.post(API, json=req).json["status"] == "applied"
    from engine.novel_metadata import metadata_snapshot, save_metadata
    book = root / "books" / keys[0] / "_state.json"
    save_metadata(book, metadata_snapshot(book)[1], {"author":"本人校订"})
    undo = dict(action="undo",batch=req["batch"],targets={ids[0]:["series","author"]})
    monkeypatch.setattr(catalog_match.Edition, "write", interrupt)
    assert client.post(API, json=undo).status_code == 503
    monkeypatch.setattr(catalog_match.Edition, "write", write)
    receipt = client.post(API, json=undo).json
    assert receipt["rows"][0]["fields"]["author"]["result"] == "已保留后续编辑"
    assert receipt["rows"][0]["fields"]["series"]["result"] == "已恢复"
    assert receipt["rows"][0]["fields"]["description"]["applied"]
    assert receipt["rows"][1]["fields"]["series"]["applied"]
    assert client.get("/api/books/"+keys[0]).json["author"] == "本人校订"
    assert client.post(API,json=req).json["status"] == "undo"
    assert originals(root) == before


def test_stale_preview_and_duplicate_selection(mixed):
    from engine.novel_metadata import metadata_snapshot, save_metadata
    client, root, keys, _, ids = mixed
    req = planned(client, ids)
    path = root / "books" / keys[1] / "_state.json"
    save_metadata(path, metadata_snapshot(path)[1], {"author":"预览后修改"})
    assert client.post(API,json=req).status_code == 409
    assert not (root / "books" / keys[0] / "_metadata.json").exists()
    assert client.post(API, json=dict(action="preview", selection=ids+ids, edits={"author":"甲"})).status_code == 400



def test_interrupt_then_undo_without_touching_unapplied_or_replacement(mixed, monkeypatch):
    from server import catalog_match
    client, root, keys, _, ids = mixed
    req = planned(client, ids)
    write = catalog_match.Edition.write
    def stop_before_second(book, record):
        if book.target[1] == keys[1]:
            raise OSError("interrupted before second edition")
        write(book, record)
    monkeypatch.setattr(catalog_match.Edition, "write", stop_before_second)
    assert client.post(API, json=req).status_code == 503
    monkeypatch.setattr(catalog_match.Edition, "write", write)
    def undo(batch):
        return dict(action="undo",batch=batch,targets={i:["author","series","description"] for i in ids})
    result = client.post(API, json=undo(req["batch"]))
    assert result.status_code == 200
    assert result.json["rows"][0]["fields"]["series"]["result"] == "已恢复"
    assert not (root/"books"/keys[1]/"_metadata.json").exists()
    assert not client.post(API, json=req).json["rows"][1]["fields"]["author"]["applied"]
    fresh = planned(client, ids)
    assert client.post(API, json=fresh).status_code == 200
    path = root / "books" / keys[1] / "_state.json"
    replacement = json.loads(path.read_text())
    replacement["book"].update(book_url="urn:other-edition", author="同名新版作者")
    path.write_text(json.dumps(replacement))
    path.with_name("_metadata.json").unlink()
    result = client.post(API,json=undo(fresh["batch"]))
    assert result.json["rows"][1]["note"] == "版本已更换"
    assert client.get("/api/books/"+keys[1]).json["author"] == "同名新版作者"
    assert not path.with_name("_metadata.json").exists()



def test_concurrent_clients_retry_and_restore_different_fields(mixed):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    client, root, keys, _, ids = mixed
    req = planned(client, ids)

    def submit_together(requests):
        barrier = Barrier(len(requests))
        def post(body):
            with client.application.test_client() as window:
                barrier.wait(timeout=10)
                response = window.post(API, json=body)
                assert response.status_code == 200, response.json
        with ThreadPoolExecutor(max_workers=len(requests)) as workers:
            list(workers.map(post, requests))

    submit_together([req, req])
    submit_together([dict(action="undo", batch=req["batch"], targets={ids[0]:[field]})
                     for field in ("series", "author")])
    receipt = client.get(API, query_string={"batch":req["batch"]}).json["rows"][0]["fields"]
    assert all(receipt[k]["result"] == "已恢复" for k in ("series","author"))
    assert receipt["description"]["applied"]
    assert client.get("/api/books/"+keys[0]).json["author"] != "林岚"
    assert not (root/"books"/keys[2]/"_metadata.json").exists()
