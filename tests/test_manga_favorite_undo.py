"""Single favorite membership transactions against isolated tracking and media stores."""
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
import test_favorite_auto_download as tracking

from engine import app_utils
from engine.manga.base import Chapter
from server import manga_favorite_undo as undo

shelf = tracking.shelf
URL = f"{tracking.FAVORITES}/{tracking.SOURCE}/{tracking.BOOK}"


def drop(client, url=URL):
    return client.delete(url, query_string={"undo": "1"})


def restore(client, receipt, url=URL):
    return client.post(url + "/undo", json={"undo_token": receipt["undo_token"]})


def test_restore_subscription_pending_download_and_inbox(shelf):
    c = shelf.client
    shelf.baseline()
    shelf.manual_task(pause=True)
    shelf.rows.append(Chapter("delta", "第3话 三角高程"))
    shelf.check()
    shelf.state(enabled=True, baseline_pending=False, pending_count=1)
    history = shelf.root / "_history.json"
    history.write_text(json.dumps({f"{tracking.SOURCE}:{tracking.BOOK}": {
        "chapter_id": "origin", "idx": 0, "read_chapter_ids": ["origin"]}}))
    page = shelf.root / "downloads" / tracking.SOURCE / tracking.BOOK / "origin" / "0000.png"
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_bytes(b"synthetic page bytes")
    library = shelf.root / "_library.json"
    if not library.exists():
        library.write_text("[]")
    untouched = [page, history, library, shelf.root / "_tasks.json"]
    before = [p.read_bytes() for p in untouched]
    favorite = shelf.root / "_favorites.json"
    saved = json.loads(favorite.read_text())
    sidecars = {p: json.loads(p.read_text()) for folder in ("_subscriptions", "_auto_download")
                for p in (shelf.root / folder).glob("*.json")}
    assert len(sidecars) == 2
    inbox = "/api/manga/inbox?kind=main"
    notices = c.get(inbox).json["items"]
    assert [n["chapter_id"] for n in notices] == ["delta"]
    response = drop(c)
    assert response.cache_control.no_store and response.json["removed"]
    assert not c.get(URL).json["favorite"] and all(not p.exists() for p in sidecars)
    assert not c.get(inbox).json["items"]
    shelf.state(available=False, enabled=False, pending_count=0)
    assert [p.read_bytes() for p in untouched] == before
    assert restore(c, response.json).json == {"ok": True, "restored": True}
    assert json.loads(favorite.read_text()) == saved
    assert {p: json.loads(p.read_text()) for p in sidecars} == sidecars
    assert c.get(inbox).json["items"] == notices
    shelf.state(enabled=True, baseline_pending=False, pending_count=1)
    assert [p.read_bytes() for p in untouched] == before
    assert restore(c, response.json).status_code == 410


def test_alias_rows_scope_consecutive_and_deadlines(isolated_comic_library, monkeypatch):
    c, root = isolated_comic_library
    path = root / "favorites.json"
    saved = {"jm:JM123": {"title": "旧版", "ts": 1}, "jm:123": {"ts": 2, "unread_count": 4},
             "copymanga:atlas": {"transport_source": "copymanga_web", "checked_at": 10}}
    path.write_text(json.dumps(saved))
    first, second = "/api/manga/favorites/jm/123", "/api/manga/favorites/copymanga_web/atlas"
    now = [100.]
    monkeypatch.setattr(undo, "monotonic", lambda: now[0])
    one = drop(c, first).json
    assert one["undo_seconds"] == 15 and one["expires_at"] > 0
    assert drop(c, first).json == {"ok": True, "removed": False}
    now[0] += 3
    two = drop(c, second).json
    assert restore(c, two, first).status_code == 410
    assert restore(c, one, first.replace("123", "JM123")).status_code == 200
    assert json.loads(path.read_text()) == {k:v for k,v in saved.items() if k.startswith("jm:")}
    now[0] += 15
    assert restore(c, two, second).status_code == 410
    assert not c.get(second).json["favorite"]
    assert c.delete(first).json == c.delete(first).json == {"ok": True}


@pytest.mark.parametrize("opt_in", [False, True])
def test_old_receipt_cannot_replace_subsequent_membership(shelf, opt_in):
    c = shelf.client
    shelf.baseline()
    old = drop(c).json
    payload = {"source": tracking.SOURCE, "comic_id": tracking.BOOK, "title": "重新收藏的版本"}
    assert c.post(tracking.FAVORITES, json=payload).json["ok"]
    fresh = (shelf.root / "_favorites.json").read_bytes()
    if not opt_in:
        assert restore(c, old).status_code == 409
    assert (shelf.root / "_favorites.json").read_bytes() == fresh
    shelf.state(enabled=False, pending_count=0)
    latest = drop(c) if opt_in else c.delete(URL)
    assert restore(c, old).status_code == 409
    assert not c.get(URL).json["favorite"]
    if opt_in:
        assert restore(c, latest.json).status_code == 200
        assert (shelf.root / "_favorites.json").read_bytes() == fresh


def test_parallel_removals_restores_and_refollow(shelf):
    shelf.follow()
    def parallel(left, right):
        barrier = Barrier(2)
        def call(op):
            with shelf.client.application.test_client() as client:
                barrier.wait(5)
                return op(client)
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(call, (left, right)))
    removed = [r.json for r in parallel(drop, drop)]
    assert sorted(r["removed"] for r in removed) == [False, True]
    receipt = next(r for r in removed if r["removed"])
    def act(client):
        return restore(client, receipt)
    assert sorted(r.status_code for r in parallel(act, act)) == [200, 410]
    receipt = drop(shelf.client).json
    payload = {"source": tracking.SOURCE, "comic_id": tracking.BOOK, "title": "新收藏"}
    restored, added = parallel(act, lambda c: c.post(tracking.FAVORITES, json=payload))
    assert restored.status_code in (200, 409) and added.status_code == 200
    record = json.loads((shelf.root / "_favorites.json").read_bytes())
    assert list(record) == [f"{tracking.SOURCE}:{tracking.BOOK}"]
    assert next(iter(record.values()))["title"] == "新收藏"


@pytest.mark.parametrize("failure", ["snapshot", "policy", "membership"])
def test_failed_restore_never_publishes_partial_membership_and_can_retry(shelf, monkeypatch, failure):
    shelf.baseline()
    c = shelf.client
    favorite = shelf.root / "_favorites.json"
    snapshot = next((shelf.root / "_subscriptions").glob("*.json"))
    policy = next((shelf.root / "_auto_download").glob("*.json"))
    target = {"membership": favorite, "policy": policy, "snapshot": snapshot}[failure]
    saved = {p:json.loads(p.read_text()) for p in (favorite, snapshot, policy)}
    receipt = drop(c).json
    original = app_utils.atomic_write
    def no_space(path, data):
        if str(path) == str(target):
            raise OSError("synthetic disk full")
        return original(path, data)
    with monkeypatch.context() as patch:
        patch.setattr(app_utils, "atomic_write", no_space)
        patch.setattr(undo, "atomic_write", no_space)
        assert restore(c, receipt).status_code == 503
    assert not c.get(URL).json["favorite"] and not snapshot.exists() and not policy.exists()
    assert restore(c, receipt).json["restored"]
    assert {p:json.loads(p.read_text()) for p in saved} == saved


def test_failed_removal_keeps_membership_and_bad_sidecar(shelf):
    shelf.baseline()
    policy = next((shelf.root / "_auto_download").glob("*.json"))
    policy.write_bytes(b'{"pending":')
    favorite = shelf.root / "_favorites.json"
    before = favorite.read_bytes()
    response = drop(shelf.client)
    assert response.status_code >= 400 and "undo_token" not in response.json
    assert favorite.read_bytes() == before and policy.read_bytes() == b'{"pending":'
    assert shelf.client.get(URL).json["favorite"]


def test_restart_preserves_removal_and_rejects_old_receipt(shelf):
    import os
    import subprocess
    import sys

    shelf.baseline()
    receipt = drop(shelf.client).json
    script = """
import sys
from app import app
from server import manga_api
manga_api.MANGA_FAV_FILE, url, token = sys.argv[1:]
with app.test_client() as client:
    assert client.get(url).json == {"favorite": False}
    assert client.post(url + "/undo", json={"undo_token": token}).status_code == 410
"""
    env = dict(os.environ, WR_DATA_DIR=str(shelf.root.parent), WR_DISABLE_BACKGROUND="1")
    subprocess.run([sys.executable, "-c", script, str(shelf.root / "_favorites.json"), URL, receipt["undo_token"]],
                   env=env, check=True, capture_output=True, timeout=20)


def test_remove_commit_failure_leaves_subscription_intact(shelf, monkeypatch):
    shelf.baseline()
    files = [shelf.root / "_favorites.json", *shelf.root.glob("_subscriptions/*.json"),
             *shelf.root.glob("_auto_download/*.json")]
    before = {p: p.read_bytes() for p in files}
    def reject_write(path, data):
        raise OSError("simulated full disk")
    with monkeypatch.context() as patch:
        patch.setattr(app_utils, "atomic_write", reject_write)
        response = drop(shelf.client)
    assert response.status_code == 500 and "undo_token" not in response.json
    assert {p: p.read_bytes() for p in files} == before
    assert shelf.client.get(URL).json["favorite"]
