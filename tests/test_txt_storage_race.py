"""Real storage, TXT and trash endpoints, with requests stopped at their disk writes."""
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from threading import Event

import pytest
from flask import request, request_started

from engine import app_utils, txt_catalog

CLEAR = "/api/storage/clear"
RAW = ("第一章 设站\r\n核验仪器高。\r\n测段 A\r\n记录北岸读数。\r\n"
       "第二章 岸线复测\r\n记录南岸读数。").encode("utf-8-sig")
RULE = {"kind": "custom", "pattern": "第一章 设站|测段 A|第二章 岸线复测"}


@pytest.fixture
def book(tmp_path, monkeypatch):
    from app import app
    from server import novel_api, storage

    books = tmp_path / "books"
    for module in (novel_api, storage):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(module, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "TRASH_DIR", str(tmp_path / "trash"))
    client = app.test_client()
    imported = client.post("/api/books/import?filename=测绘手记.txt", data=RAW)
    assert imported.status_code == 201
    key = imported.json["key"]
    return client, "/api/books/" + key, books / key


def preview(client, base):
    response = client.post(base + "/txt-chapters/preview", json={"rule": RULE})
    assert response.status_code == 200 and response.json["count"] == 3
    return {"rule": RULE, "revision": response.json["revision"]}


def clear_request(directory):
    return ("POST", CLEAR, {"scope": "book_chapters", "key": directory.name, "chapters": [2]})


def race(client, monkeypatch, first, second, pause_before):
    """Overlap two real service requests while the first is stopped at a disk write.

    The completion path also exercises the old unlocked implementation: the second
    request can then commit in full before we let the first write resume.
    """
    at_write, resume, first_owns_lock = Event(), Event(), Event()
    module, name = pause_before
    disk_write = getattr(module, name)
    lock = txt_catalog.catalog_change

    def gated_write(*args, **kwargs):
        if request.path == first[1]:
            at_write.set()
            assert resume.wait(10), "second request did not reach the publication boundary"
        return disk_write(*args, **kwargs)

    @contextmanager
    def observed_lock(directory):
        # DELETE's route decorator already holds the real lock at shutil.move.
        if request.path == second[1] and (first_owns_lock.is_set() or first[0] == "DELETE"):
            resume.set()
        with lock(directory):
            if request.path == first[1]:
                first_owns_lock.set()
            try:
                yield
            finally:
                if request.path == first[1]:
                    first_owns_lock.clear()

    def delete_started(sender, **kwargs):
        # This guard captures its lock at blueprint registration. Release the
        # paused owner once the competing DELETE has actually been dispatched.
        if request.method == "DELETE" and second[0] == "DELETE" and first_owns_lock.is_set():
            resume.set()

    def send(call):
        method, path, body = call
        return client.application.test_client().open(path, method=method, json=body)

    with monkeypatch.context() as patch, request_started.connected_to(delete_started, client.application):
        patch.setattr(module, name, gated_write)
        patch.setattr(txt_catalog, "catalog_change", observed_lock)
        with ThreadPoolExecutor(max_workers=1) as worker:
            pending = worker.submit(send, first)
            try:
                assert at_write.wait(10), "first request did not reach its disk write"
                result = send(second)
            finally:
                resume.set()
            return pending.result(timeout=10), result


def assert_split_book(client, base, directory):
    state = json.loads((directory / "_state.json").read_bytes())
    assert state["local_import"]["chapter_rule"] == RULE
    assert state["completed"] == [row["url"] for row in state["chapters"]]
    assert [row["name"] for row in state["chapters"]] == ["第一章 设站", "测段 A", "第二章 岸线复测"]
    for i, sample in enumerate(("核验仪器高。", "记录北岸读数。", "记录南岸读数。"), 1):
        response = client.get(f"{base}/chapter/{i}")
        assert response.status_code == 200 and sample in response.json["content"]
    assert (directory / "original.txt").read_bytes() == RAW


def test_clear_first_invalidates_inflight_apply_then_fresh_apply_succeeds(book, monkeypatch):
    client, base, directory = book
    apply = base + "/txt-chapters/apply"
    cleared, stale = race(client, monkeypatch, clear_request(directory),
                          ("POST", apply, preview(client, base)), (app_utils, "atomic_write"))
    assert cleared.status_code == 200 and cleared.json["freed_bytes"] > 0
    assert stale.status_code == 409
    state = json.loads((directory / "_state.json").read_bytes())
    first, removed = state["chapters"]
    assert state["completed"] == [first["url"]]
    assert not (directory / (app_utils.cache_key_of(removed["url"]) + ".cache")).exists()
    assert (directory / "original.txt").read_bytes() == RAW
    assert client.post(apply, json=preview(client, base)).status_code == 200
    assert_split_book(client, base, directory)


def test_clear_cannot_recreate_book_after_soft_delete(book, monkeypatch):
    client, base, directory = book
    first, removed = client.get(base).json["chapters"]
    cache = app_utils.cache_key_of(first["url"]) + ".cache"
    body = (directory / cache).read_bytes()
    cleared, deleted = race(client, monkeypatch, clear_request(directory), ("DELETE", base, None),
                            (app_utils, "atomic_write"))
    assert cleared.status_code == deleted.status_code == 200
    assert not directory.exists(), "a late _state.json write recreated the deleted book"
    trash = Path(deleted.json["trash"])
    assert (trash / "original.txt").read_bytes() == RAW
    assert (trash / cache).read_bytes() == body
    assert not (trash / (app_utils.cache_key_of(removed["url"]) + ".cache")).exists()
    assert json.loads((trash / "_state.json").read_bytes())["completed"] == [first["url"]]


def test_apply_first_rejects_queued_clear_of_old_ordinal(book, monkeypatch):
    client, base, directory = book
    old = client.get(base).json["chapters"][1]
    old_cache = directory / (app_utils.cache_key_of(old["url"]) + ".cache")
    old_body = old_cache.read_bytes()
    applied, stale = race(client, monkeypatch, ("POST", base + "/txt-chapters/apply", preview(client, base)),
                          clear_request(directory), (txt_catalog, "atomic_write"))
    assert applied.status_code == 200
    # Old chapter 2 is now chapter 3 and reuses the very same cache file.
    assert client.get(base).json["chapters"][2]["url"] == old["url"]
    assert old_cache.read_bytes() == old_body
    assert stale.status_code == 400 and stale.json["freed_bytes"] == 0
    assert "刷新" in stale.json["error"]
    assert_split_book(client, base, directory)


@pytest.mark.parametrize("waiting", ["clear", "apply"])
def test_soft_delete_preserves_original_and_caches_with_waiting_writer(book, monkeypatch, waiting):
    from server import novel_api

    client, base, directory = book
    files = {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}
    queued = (clear_request(directory) if waiting == "clear" else
              ("POST", base + "/txt-chapters/apply", preview(client, base)))
    deleted, rejected = race(client, monkeypatch, ("DELETE", base, None), queued,
                             (novel_api.shutil, "move"))
    assert deleted.status_code == 200
    if waiting == "clear":
        assert rejected.status_code == 400 and rejected.json["freed_bytes"] == 0
    else:
        assert rejected.status_code in (404, 409)
    assert not directory.exists()
    trash = Path(deleted.json["trash"])
    assert {p.name: p.read_bytes() for p in trash.iterdir() if p.is_file()} == files
    assert (trash / "original.txt").read_bytes() == RAW


def test_missing_cache_read_cannot_undo_a_completed_restore(book, monkeypatch):
    client, base, directory = book
    old = client.get(base).json['chapters'][0]
    cache = directory / (app_utils.cache_key_of(old['url']) + '.cache')
    cache.unlink()
    rule = {"kind": "default"}
    preview = client.post(base + "/txt-chapters/preview", json={"rule": rule}).json
    observed, restored = Event(), Event()
    lock = txt_catalog.catalog_change

    @contextmanager
    def pause_old_reader(path):
        if request.path.endswith("/chapter/1"):
            observed.set()
            assert restored.wait(10)
        with lock(path) as fd:
            yield fd

    monkeypatch.setattr(txt_catalog, "catalog_change", pause_old_reader)
    with ThreadPoolExecutor(max_workers=1) as pool:
        read = pool.submit(lambda: client.application.test_client().get(base + "/chapter/1"))
        try:
            assert observed.wait(10)
            result = client.post(base + "/txt-chapters/apply", json={"rule": rule, "revision": preview["revision"]})
            assert result.status_code == 200
        finally:
            restored.set()
        assert read.result().status_code == 200
    info = client.get(base).json
    assert info["done"] == info["state_completed"] == len(info["chapters"])
    assert client.get(base + "/chapter/1").json["downloaded"]
