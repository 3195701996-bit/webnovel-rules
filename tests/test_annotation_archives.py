"""Round trips through real file, API, and business backup boundaries, on synthetic libraries."""
import json
import sqlite3
from contextlib import closing
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest

from engine import annotation_archive as archive
from engine import book_transfer as pack
from test_book_transfer import confirm, export, libraries as libraries, stage
from test_novel_annotations import NOTE, QUOTE, listed, put, select


def create(c):
    original = ("Préface 𐐷 " + QUOTE + " Straße.").encode()
    key = c.post("/api/books/import?filename=同名.txt", data=original).json["key"]
    base = "/api/books/" + key
    mark = put(c, base + "/annotations", select(c, base))
    return key, base + "/annotations", mark, original


def manifest(blob):
    with ZipFile(BytesIO(blob)) as zipfile:
        return json.loads(zipfile.read("manifest.json"))


def changed(blob, change):
    buf = BytesIO()
    with ZipFile(BytesIO(blob)) as old, ZipFile(buf, "w") as new:
        for entry in old.namelist():
            raw = old.read(entry)
            if entry == "manifest.json":
                m = json.loads(raw)
                change(m)
                raw = json.dumps(m).encode()
            new.writestr(entry, raw)
    return buf.getvalue()


def test_transfer_new_same_and_old_package(libraries):
    c, use = libraries
    src = use("from")
    key, api, mark, original = create(c)
    second = put(c, api, select(c, api.removesuffix("/annotations"), "Straße."))
    (src / "opds_publish.sqlite3").write_bytes(b"synthetic-private-reader-credential")
    preview = c.get("/api/transfer/preview", query_string={"kind": "novel", "key": key}).json
    assert "annotations" in preview["records"]
    blob = export(c, kind="novel", key=key)
    m = manifest(blob)
    assert len(m["personal"]["annotations"]["items"]) == 2
    assert not any("sqlite" in r["name"] for r in m["files"])
    assert b"synthetic-private-reader-credential" not in blob
    old = changed(blob, lambda m: m["personal"].pop("annotations"))
    use("to")
    assert confirm(c, stage(c, old)).json["ok"]
    assert listed(c, api) == []
    assert confirm(c, stage(c, blob)).json["ok"]
    assert {r["id"]: r for r in listed(c, api)} == {r["id"]: r for r in (mark, second)}
    assert c.post(api + "/" + mark["id"] + "/resolve", json={}).json["location"]["quote"] == QUOTE
    revision = stage(c, blob)
    local = put(c, api + "/" + mark["id"], {"revision": mark["revision"], "color": "rose", "note": "本机新记录"})
    assert confirm(c, revision).status_code == 409
    for raw in (blob, old, blob):
        assert confirm(c, stage(c, raw)).json["ok"]
        assert {r["id"]: r for r in listed(c, api)} == {r["id"]: r for r in (local, second)}
    use("new")
    assert confirm(c, stage(c, blob)).json["ok"]
    assert c.get(api.removesuffix("/annotations") + "/original").data == original
    assert len(listed(c, api)) == 2


def test_stale_export_and_interrupted_first_annotation_import(libraries, monkeypatch):
    c, use = libraries
    use("source")
    key, api, mark, _ = create(c)
    params = {"kind": "novel", "key": key}
    review = c.get("/api/transfer/preview", query_string=params).json
    edited = put(c, api + "/" + mark["id"], {"revision": mark["revision"], "color": "blue", "note": "新版"})
    assert c.get("/api/transfer/export", query_string={**params, "revision": review["revision"]}).status_code == 409
    blob = export(c, **params)
    root = use("receiver")
    assert confirm(c, stage(c, changed(blob, lambda m: m["personal"].pop("annotations")))).json["ok"]
    receipt = stage(c, blob)
    original_insert = archive._insert
    def full(directory, bundle):
        original_insert(directory, bundle)
        raise OSError(28, "synthetic out of space")
    with monkeypatch.context() as fault:
        fault.setattr(archive, "_insert", full)
        assert confirm(c, receipt).status_code == 507
    assert not (root / "books" / key / "_annotations.sqlite3").exists() and listed(c, api) == []
    assert confirm(c, receipt).json["ok"] and listed(c, api) == [edited]


def test_existing_id_owned_by_a_different_edition_rolls_back_all_rows(libraries):
    c, use = libraries
    src = use("source")
    key, api, item, _ = create(c)
    directory = src / "books" / key
    path = directory / "_state.json"
    catalog = json.loads(path.read_bytes())
    first = archive.snapshot(directory, catalog)
    catalog["book"]["source_uid"] = "another-edition"
    path.write_text(json.dumps(catalog))
    second = archive.snapshot(directory, catalog)
    row, = first["items"]
    second["items"] = [{**row, "id": "0" * 32}, row]
    with pytest.raises(pack.TransferError) as rejected:
        archive.merge(directory, archive.validate(second))
    assert rejected.value.status == 409 and listed(c, api) == []
    catalog["book"]["source_uid"] = "local"
    path.write_text(json.dumps(catalog))
    assert listed(c, api) == [item]


@pytest.mark.parametrize("fault", ["edition", "color", "range", "quote", "context", "duplicate", "raw-db"])
def test_invalid_records_never_reach_either_library(libraries, fault):
    c, use = libraries
    use("source")
    key, api, mark, _ = create(c)
    blob = export(c, kind="novel", key=key)
    def damage(m):
        bundle = m["personal"]["annotations"]
        row = bundle["items"][0]
        if fault == "edition":
            bundle["edition"] = "b" * 64
        elif fault == "raw-db":
            m["files"][0]["name"] = "_annotations.sqlite3"
        elif fault == "range":
            row["start"]["offset"] += 1
        elif fault == "quote":
            row["quote"] = row["quote"].replace("Déjà", "Fake")
        elif fault == "context":
            row["before"] = "unrelated context"
        elif fault == "duplicate":
            bundle["items"].append(row)
        else:
            row["color"] = "unknown"
    broken = changed(blob, damage)
    target = use("target")
    assert c.post("/api/transfer/import", data=broken).status_code == 400
    assert not (target / "books" / key).exists() and not list((target / ".transfers").iterdir())
    assert confirm(c, stage(c, blob)).json["ok"]
    assert c.post("/api/transfer/import", data=broken).status_code == 400
    assert listed(c, api) == [mark]


def test_config_backup_restore_before_books_conflicts_scope_and_trash(libraries, monkeypatch):
    from server import storage
    c, use = libraries
    source = use("source")
    key, api, mark, original = create(c)
    # Simulate another edition formerly using the same physical directory.
    catalog = source / "books" / key / "_state.json"
    data = json.loads(catalog.read_bytes())
    catalog.write_text(json.dumps({**data, "book": {**data["book"], "source_uid": "other-source"}}))
    foreign = put(c, api, select(c, api.removesuffix("/annotations"), "Straße."))
    catalog.write_text(json.dumps(data))
    publish = c.get("/api/opds/publish").json
    (candidate,) = publish["items"]
    password = c.post("/api/opds/publish", json={"enabled": True, "revision": publish["revision"],
                                                 "selected": [candidate["id"]]}).json["password"]
    auth = ("reader", password)
    feed = c.get("/opds/library", auth=auth)
    assert feed.status_code == 200 and mark["id"].encode() not in feed.data and NOTE.encode() not in feed.data
    public = c.get("/opds/library/" + candidate["id"] + ".txt", auth=auth)
    assert public.data == original
    with closing(sqlite3.connect(source / "opds_publish.sqlite3")) as db:
        digest = db.execute("SELECT digest FROM publication").fetchone()[0]
    package = export(c, kind="novel", key=key)
    with ZipFile(BytesIO(package)) as z:
        assert all(password.encode() not in z.read(p) and digest.encode() not in z.read(p) for p in z.namelist())
    (name, raw), = archive.backup_records(source)
    assert mark["id"].encode() in raw and foreign["id"].encode() not in raw
    assert password.encode() not in raw and digest.encode() not in raw and b"opds_publish" not in raw
    monkeypatch.setattr(storage, "DATA_DIR", str(source))
    assert {"name": name, "bytes": len(raw)} in c.get("/api/backup/scope").json["include_detail"]["progress_files"]
    assert NOTE in json.loads(raw)["items"][0]["note"]
    dest = use("dest")
    edition = Path(name).stem
    restored = dest / name
    restored.parent.mkdir()
    restored.write_bytes(archive.prepare_restore(dest, edition, raw))
    assert list(archive.backup_records(dest)) == [(name, raw)] and not (dest / "books" / key).exists()
    assert c.get("/api/opds/publish").json["enabled"] is False
    different = c.post("/api/books/import?filename=同名.txt", data=b"another edition").json["key"]
    assert listed(c, f"/api/books/{different}/annotations") == [] and restored.exists()
    assert c.post("/api/books/import?filename=同名.txt", data=original).json["key"] == key
    assert listed(c, api) == [mark] and not restored.exists()
    updated = put(c, api + "/" + mark["id"], {"revision": mark["revision"], "color": "blue", "note": "保留新笔记"})
    restored.write_bytes(archive.prepare_restore(dest, edition, raw))
    assert listed(c, api) == [updated]
    assert c.post(api + "/" + mark["id"] + "/resolve", json={}).json["location"]["quote"] == QUOTE
    restored.write_bytes(archive.prepare_restore(dest, edition, raw))
    trash = Path(c.delete(api.removesuffix("/annotations")).json["trash"])
    assert (trash / "_annotations.sqlite3").is_file() and not restored.exists()
    assert c.get(api).status_code == 404 and not list(archive.backup_records(dest))
    # Existing soft-delete contract: returning the entire directory recovers its book-local records.
    trash.rename(dest / "books" / key)
    assert listed(c, api) == [updated]


def test_deferred_record_rechecks_original_on_arrival_without_losing_local_notes(libraries):
    c, use = libraries
    root = use("from")
    key, api, _, original = create(c)
    (name, raw), = archive.backup_records(root)
    saved = json.loads(raw)
    saved["items"][0]["quote"] = QUOTE.replace("Déjà", "Fake")
    dest = use("to")
    path = dest / name
    pending = archive.prepare_restore(dest, path.stem, json.dumps(saved).encode())
    assert c.post("/api/books/import?filename=同名.txt", data=original).json["key"] == key
    kept = put(c, api, select(c, api.removesuffix("/annotations"), "Straße."))
    path.parent.mkdir()
    path.write_bytes(pending)
    invalid = c.get(api)
    assert invalid.status_code == 409 and "隔离" in invalid.json["error"]
    assert listed(c, api) == [kept] and not path.exists()
    (rejected,) = (dest / "books" / key).glob(".annotations-*.rejected")
    assert rejected.read_bytes() == pending
    trash = Path(c.delete(api.removesuffix("/annotations")).json["trash"])
    assert (trash / rejected.name).read_bytes() == pending
