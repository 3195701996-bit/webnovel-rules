import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest
import test_book_transfer
from test_novel_annotations import book, select, put


transfer_libraries = test_book_transfer.libraries


@pytest.fixture
def shelf(transfer_libraries):
    client, use = transfer_libraries
    root = use("activity")
    (root / "books").mkdir()
    return client, root


def fetch(client, work, **params):
    return client.get("/api/book-activity", query_string=dict(work, **params))


def note(client, work, at, mode="read", ident=None):
    return client.post("/api/book-activity/sessions", json=dict(work, session_id=ident or str(uuid4()), at_ms=at, mode=mode))


def test_same_second_scope_cursor_and_retries(shelf):
    from engine import book_activity as activity
    client, root = shelf
    works = [dict(kind="manga", source="komga", key="accountA~101"), dict(kind="manga", source="komga", key="accountB~101"),
             dict(kind="novel", key="101")]
    # Use valid connection IDs used by the real Komga routes.
    for work, ch in zip(works, "ab"):
        work["key"] = ch * 32 + "~101"
    ms = 1730613600000
    ident = str(uuid4())
    for i in range(12):
        assert note(client, works[0], ms + (i % 3), ident=ident if i == 0 else None).status_code == 200
    assert note(client, works[0], ms, ident=ident).status_code == 200
    assert note(client, works[0], ms, "reread", ident).status_code == 409
    assert note(client, works[1], ms, ident=ident).status_code == 409
    for work in works[1:]:
        assert fetch(client, work).json["empty_reason"] == "no_dated_evidence"
    assert note(client, works[0], ms - 86400000, "reread").status_code == 200
    ordered = []
    for order in ["asc", "desc"]:
        opts = dict(order=order, limit=2, tz="America/New_York")
        events = []
        while True:
            res = fetch(client, works[0], **opts)
            assert res.status_code == 200, res.data
            events.extend(res.json["events"])
            cursor = res.json["next_cursor"]
            if not cursor:
                break
            assert fetch(client, works[1], **dict(opts, cursor=cursor)).status_code == 400
            assert fetch(client, works[0], **dict(opts, cursor=cursor, tz="UTC")).status_code == 400
            opts["cursor"] = cursor
        assert len(set(e["id"] for e in events)) == len(events) == 13
        assert {e["day"] for e in events} == {"2024-11-02", "2024-11-03"}
        ordered.append([e["id"] for e in events])
    assert ordered[0] == ordered[1][::-1]
    for bad in [{"order":"sideways"}, {"tz":"bad/zone"}, {"cursor":"%%"}, {"limit":101}]:
        assert fetch(client, works[0], **bad).status_code == 400
    assert note(client, works[0], activity.millis()+900000).status_code == 400
    assert (root / activity.LEDGER).exists()


def test_evidence_and_legacy_dates(shelf, monkeypatch):
    from server import novel_api
    from engine import book_activity, novel_annotations
    client, root = shelf
    books = Path(novel_api.BOOKS_DIR)
    first, directory, _, _ = book(books, "one")
    book(books, "two")
    work = dict(kind="novel", key="one")
    os.utime(directory / "_state.json", (1700000000, 1700000000))
    assert fetch(client, work).json["events"] == []
    assert not (root / book_activity.LEDGER).exists()
    saved = put(client, first+"/annotations", select(client, first))
    marks = fetch(client, work).json["events"]
    assert [e["type"] for e in marks] == ["annotation"]
    assert fetch(client, dict(kind="novel", key="two")).json["events"] == []
    # An annotation from a store predating dated marks stays undated even after edits.
    with sqlite3.connect(directory / novel_annotations.STORE) as db:
        db.execute("UPDATE annotations SET at_ms=NULL")
    assert fetch(client, work).json["empty_reason"] == "no_dated_evidence"
    assert saved["id"]
    def no_text(*args, **kwargs):
        pytest.fail("Activity tried to read chapter text")
    monkeypatch.setattr(novel_annotations.loc, "local_chapter", no_text)
    state_file = directory / "_state.json"
    data = json.loads(state_file.read_text())
    data["chapters"] *= 10000
    state_file.write_text(json.dumps(data))
    (root / "book_progress.json").write_text(json.dumps({"one":{"idx":4,"pct":40,"name":"图谱","ts":1728000000}}))
    for _ in range(2):
        rows = fetch(client, work).json["events"]
        assert [(r["type"], r["at_ms"]) for r in rows] == [("progress",1728000000000)]
    (root / "book_progress.json").write_text("corrupt")
    assert fetch(client, work).status_code == 503


def test_legacy_download_and_dated_marks_without_media_scan(shelf, monkeypatch):
    from datetime import datetime
    from server import manga_api
    from engine import book_activity as activity
    client, root = shelf
    manga = root / "manga"
    manga.mkdir()
    lib = manga / "_library.json"
    lib.write_text(json.dumps([{"source":"copymanga_web", "comic_id":"one", "title":"同名", "downloaded_at":"2023-05-10 08:15:00"},
                               {"source":"copymanga", "comic_id":"two", "title":"同名"}]))
    def fail(*args):
        pytest.fail("Activity opened a manga catalog")
    monkeypatch.setattr(manga_api, "_manga_cached_chapters", fail)
    work = dict(kind="manga",source="copymanga",key="one")
    at = 1700000000
    ids = [str(uuid4()) for _ in range(9)]
    (manga/"_bookmarks.json").write_text(json.dumps({"copymanga:one":{
        ident:dict(created_at=at,id=ident,label="港口",page=n+1) for n,ident in enumerate(ids)
    }}))
    (manga/"_history.json").write_text(json.dumps({"copymanga_web:one":{"ts":at,"pos":"港口 P8","read_chapter_ids":["no-date"]*10000}}))
    assert note(client, work, at*1000).json["ok"]
    for order in ["asc","desc"]:
        full = fetch(client, work, order=order).json["events"]
        rows, cursor = [], ""
        while True:
            page = fetch(client, work, order=order, limit=1, cursor=cursor).json
            rows += page["events"]
            cursor = page["next_cursor"]
            if not cursor:
                break
        assert rows == full and len(rows) == 12
    assert not any(e["type"] == "added" for e in rows)
    download = next(e for e in rows if e["type"] == "download")
    assert download["at_ms"] == int(datetime(2023,5,10,8,15).timestamp()*1000)
    assert fetch(client, dict(work,key="two")).json["empty_reason"] == "no_dated_evidence"
    assert fetch(client, dict(work,source="copymanga_web")).json["events"] == rows
    assert activity.legacy_local("missing") is None


def test_new_novel_import_preserves_added_date(shelf):
    client, _root = shelf
    original = "第一章 风向\n今日东南风。".encode()
    def imported(raw):
        return client.post("/api/books/import?filename=同名.txt", data=raw).json["key"]
    key = imported(original)
    work = dict(kind="novel", key=key)
    initial = fetch(client, work).json["events"]
    assert [e["type"] for e in initial] == ["added"]
    assert key == imported(original)
    assert fetch(client, work).json["events"] == initial
    other = fetch(client, dict(work,key=imported(original+b" appendix"))).json["events"]
    assert len(other) == 1 and other[0]["id"] != initial[0]["id"]


def test_crawler_first_catalog_save_and_legacy_resume(shelf):
    from engine.crawler import Book, CrawlTask
    client, root = shelf
    directory = root / "books" / "survey"
    directory.mkdir()
    source, url = {"uid":"sourceA"}, "urn:survey:field"
    def save():
        job = CrawlTask(source, url, str(directory), resume=False)
        job.book = Book(source, url)
        job._save_state()
    save()
    work = dict(kind="novel",key="survey")
    first = fetch(client, work).json["events"]
    assert [e["type"] for e in first] == ["added"]
    save()
    assert fetch(client, work).json["events"] == first
    manifest = directory / "_state.json"
    state = json.loads(manifest.read_text())
    del state["added_at_ms"]
    manifest.write_text(json.dumps(state))
    save()
    assert fetch(client, work).json["empty_reason"] == "no_dated_evidence"


def test_concurrent_first_session_snapshot(shelf):
    from engine import book_activity
    client, root = shelf
    work = dict(kind="novel",key="first")
    with sqlite3.connect(root / book_activity.LEDGER) as creating:
        creating.execute("BEGIN IMMEDIATE")
        creating.execute("CREATE TABLE sessions(id TEXT PRIMARY KEY, work TEXT, kind TEXT, at_ms INTEGER)")
        creating.execute("INSERT INTO sessions VALUES(?,?,?,?)", (str(uuid4()),book_activity.work_identity(dict(work, source="")), "session",1700000000000))
        empty = fetch(client, work)
        assert empty.status_code == 200 and empty.json["empty_reason"] == "no_dated_evidence"
    assert [e["type"] for e in fetch(client,work).json["events"]] == ["session"]
