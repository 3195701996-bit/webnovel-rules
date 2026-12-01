"""Daily slots, exact editions, exclusion, durable crash receipts and meaningful dates."""
import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
import pytest

API = "/api/manga/favorites/check-schedule"


@pytest.fixture
def library(isolated_comic_library, monkeypatch):
    from server import manga_api, state
    client, root = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(root))
    monkeypatch.setattr(state, "_manga_chapters_cache", {})
    calls = []

    def check(src, cid, force_refresh):
        assert force_refresh
        calls.append(cid)
        return dict(ok=True, _catalog_chapters=[dict(id="one", name="第1话")])

    monkeypatch.setattr(manga_api, "_manga_check_one", check)
    for cid in ("a", "b", "outside"):
        assert client.post("/api/manga/favorites", json=dict(source="xkcd", comic_id=cid, title="同名漫画")).status_code == 200
    gid = client.post("/api/shelves", json=dict(op="create", name="追连载")).json["id"]
    for cid in ("a", "b", "not-favorite"):
        item = dict(kind="manga", source="xkcd", key=cid, title="同名漫画")
        assert client.post("/api/shelves", json=dict(op="add", id=gid, item=item)).status_code == 200
    return client, root, gid, calls


def enable(client, gid, **changes):
    config = dict(enabled=True, scope="shelves", shelf_ids=[gid], skip_unread=True,
                  time="09:30", revision=client.get(API).json["revision"])
    result = client.post(API, json=dict(config, **changes))
    assert result.status_code == 200, result.json
    return result.json


def next_slot():
    return datetime.combine(date.today() + timedelta(days=1), datetime.strptime("09:30", "%H:%M").time()).timestamp()


def test_settings_scope_backlog_and_daily_dedup(library):
    from server import favorite_schedule as schedule
    client, root, gid, calls = library
    assert client.get(API).json["next_run_at"] is None
    due = next_slot()
    assert not schedule.tick(due)
    data = enable(client, gid)
    assert data["revision"] == 1 and data["enabled"]
    assert client.post(API, json=data).json["revision"] == 1
    assert client.post(API, json=dict(data, revision=0)).status_code == 409
    for change in [dict(time="24:00"), dict(shelf_ids=[]), dict(shelf_ids=["missing"]), dict(skip_unread="false")]:
        assert client.post(API, json=dict(data, **change)).status_code == 400
    fav = root / "favorites.json"
    saved = json.loads(fav.read_text())
    saved["xkcd:b"]["unread_count"] = 2
    fav.write_text(json.dumps(saved))
    assert not schedule.tick(due - 1)
    for _ in range(5):
        schedule.tick(due)
    assert calls == ["a"]
    assert client.get(API).json["last_run"] == dict(date=datetime.fromtimestamp(due).date().isoformat(),
        status="done", succeeded=1, skipped=1, failed=0, pending=0, error="")
    # Current read identities override the previous check's stale unread count.
    (root / "history.json").write_text(json.dumps({"xkcd:a": {"read_chapter_ids": ["one"]}}))
    for _ in range(4):
        schedule.tick(due + 86400 + 3600)
    assert calls == ["a", "a"]
    group = client.get("/api/shelves/" + gid).json["group"]
    assert client.post("/api/shelves", json=dict(op="delete", id=gid, revision=group["revision"])).status_code == 200
    assert not schedule.tick(due + 2 * 86400)
    assert calls == ["a", "a"] and client.get(API).json["last_run"]["succeeded"] == 0


def test_corrupt_scope_retry_and_source_failure(library, monkeypatch):
    from server import favorite_schedule as schedule, manga_api
    client, root, gid, calls = library
    enable(client, gid)
    due = next_slot()
    path = root / "personal_shelves.json"
    saved = path.read_bytes()
    path.write_text("{")
    assert not schedule.tick(due)
    assert calls == [] and path.read_bytes() == b"{"
    path.write_bytes(saved)
    assert client.get(API).json["last_run"]["error"]
    original = manga_api._manga_check_one
    def check(src, cid, force_refresh):
        if cid == "a":
            calls.append("a-failure")
            return dict(ok=False)
        return original(src, cid, force_refresh=force_refresh)
    monkeypatch.setattr(manga_api, "_manga_check_one", check)
    assert schedule.tick(due)
    assert schedule.tick(due)
    assert not schedule.tick(due + 60)
    assert client.get(API).json["last_run"]["pending"] == 1
    assert calls == ["a-failure", "b"]
    monkeypatch.setattr(manga_api, "_manga_check_one", original)
    assert schedule.tick(due + schedule.RETRY_SECONDS)
    assert not schedule.tick(due + schedule.RETRY_SECONDS)
    assert calls == ["a-failure", "b", "a"]
    assert client.get(API).json["last_run"]["succeeded"] == 2


def test_process_dies_after_catalog_commit_and_other_worker_resumes(library):
    from server import favorite_schedule as schedule
    client, root, gid, calls = library
    enable(client, gid)
    due = next_slot()
    # The fault point is after the production favorites snapshot/receipt commit, before
    # the queue transaction. Another process must acquire the released OS-backed lock.
    script = """
import os, sys
from pathlib import Path
from server import favorite_schedule as s, manga_api as m, state
root = Path(sys.argv[1])
state.DATA_DIR = str(root)
for module in (m,state):
    for key, path in dict(MANGA_FAV_FILE='favorites.json',MANGA_HISTORY_FILE='history.json',
                          MANGA_CACHE_DIR='cache',MANGA_DOWNLOADS_DIR='downloads').items():
        setattr(module,key,str(root/path))
def get(src,cid,force_refresh):
    (root/'child-request').write_text(cid)
    return dict(ok=True,_catalog_chapters=[dict(id='one',name='第1话')])
m._manga_check_one=get
check = m.check_favorite_catalog
def crash(*args):
    assert check(*args) == 'succeeded'
    os._exit(73)
m.check_favorite_catalog=crash
s.tick(float(sys.argv[2]))
"""
    result = subprocess.run([sys.executable, "-c", script, str(root), str(due)],
                            env=dict(os.environ, WR_DATA_DIR=str(root)), timeout=25)
    assert result.returncode == 73
    assert (root / "child-request").read_text() == "a"
    assert client.get(API).json["last_run"]["pending"] == 2
    for _ in range(4):
        schedule.tick(due)
    assert calls == ["b"]
    assert client.get(API).json["last_run"]["succeeded"] == 2


def test_forecast_changes_without_arrival_and_history_estimate(library, monkeypatch):
    from server import manga_api as api, manga_inbox
    client, root, _, _ = library
    rows = api._manga_identity_rows(json.loads((root / "favorites.json").read_text()), "xkcd", "a")
    result = dict(ok=True, publisher_next_date="2026-11-01", _catalog_chapters=[dict(id="one",name="第1话")])
    monkeypatch.setattr(api, "_manga_check_one", lambda *args, **kw: result)
    for date_text in ("2026-11-01", "2026-11-12", ""):
        result["publisher_next_date"] = date_text
        assert api.check_favorite_catalog("xkcd", "a", rows) == "succeeded"
        item = client.get(API + "/dates").json["items"][0]
        assert item["publisher_next_date"] == (date_text or None) and item["checked_at"]
        assert item["estimated_next_date"] is None
        assert client.get("/api/manga/inbox?kind=main").json["total"] == 0
        assert json.loads((root / "favorites.json").read_text())["xkcd:a"]["unread_count"] == 1
    snap = dict(added={}, chapters=[])
    for i, delta in enumerate([0, 7, 14, 17]):
        when = datetime(2026, 11, 1) + timedelta(days=delta)
        snap["chapters"].append(dict(id=str(i), name="番外" if i == 3 else f"第{i+1}话"))
        snap["added"][str(i)] = ["new", when.timestamp()]
    assert manga_inbox.estimated_next_date(snap) == "2026-11-22"


def test_parallel_tick_and_disable_while_one_source_is_in_flight(library, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from server import favorite_schedule as schedule, manga_api
    client, _, gid, calls = library
    cfg = enable(client, gid)
    due = next_slot()
    entered, release = Event(), Event()
    original = manga_api._manga_check_one
    def wait_for_source(*args, **kwargs):
        entered.set()
        assert release.wait(5)
        return original(*args, **kwargs)
    monkeypatch.setattr(manga_api, "_manga_check_one", wait_for_source)
    with ThreadPoolExecutor(max_workers=1) as workers:
        done = workers.submit(schedule.tick, due)
        assert entered.wait(5)
        try:
            assert not schedule.tick(due)
            assert client.post("/api/manga/favorites/check-updates?trigger=startup").json["scheduled"]
            assert client.post("/api/manga/favorites/check-updates").json["already_running"]
            assert client.post(API, json=dict(cfg, enabled=False)).status_code == 200
        finally:
            release.set()
        assert done.result(timeout=5)
    assert not schedule.tick(due + 3600)
    assert calls == ["a"]
    last = client.get(API).json["last_run"]
    assert last["status"] == "interrupted" and last["pending"] == 1


def test_transient_failures_stop_after_three_attempts(library, monkeypatch):
    from server import favorite_schedule as schedule, manga_api
    client, _, gid, calls = library
    enable(client, gid)
    def fail(src, cid, **kw):
        calls.append(cid)
        return {"ok":False, "error":"合成来源暂时停止"}
    monkeypatch.setattr(manga_api, "_manga_check_one", fail)
    due = next_slot()
    for i in range(4):
        for _ in range(3):
            schedule.tick(due + schedule.RETRY_SECONDS * i)
    assert calls == ["a", "b"] * 3
    last = client.get(API).json["last_run"]
    assert last["status"] == "partial" and last["failed"] == 2 and last["pending"] == 0


def test_slot_in_daylight_saving_gap_and_repeat(monkeypatch):
    import time
    from server import favorite_schedule as schedule
    if not hasattr(time, "tzset"):
        pytest.skip("TZ fixture needs tzset")
    with monkeypatch.context() as patch:
        patch.setenv("TZ", "America/New_York")
        time.tzset()
        try:
            spring = schedule._slot(date(2026,3,8), {"time":"02:30"})
            assert datetime.fromtimestamp(spring).strftime("%H:%M") == "03:30"
            autumn = schedule._slot(date(2026,11,1), {"time":"01:30"})
            assert datetime.fromtimestamp(autumn).fold == 0
            assert datetime.fromtimestamp(autumn+3600).date() == datetime.fromtimestamp(autumn).date()
        finally:
            patch.undo()
            time.tzset()


def test_smart_and_manual_union_excludes_removed_and_new_subscriptions(library):
    from server import favorite_schedule as schedule
    client, root, gid, calls = library
    smart = client.post("/api/shelves", json=dict(op="create", name="智能漫画", rule={"kind":"manga"})).json["id"]
    enable(client, gid, shelf_ids=[gid, smart], skip_unread=False)
    due = next_slot()
    assert schedule.tick(due)
    # A new subscription for the same edition must wait for the next daily scope.
    assert client.delete("/api/manga/favorites/xkcd/b").status_code == 200
    assert client.post("/api/manga/favorites", json=dict(source="xkcd", comic_id="b", title="重收")).status_code == 200
    for _ in range(4):
        schedule.tick(due)
    assert calls == ["a", "outside"]
    assert client.get(API).json["last_run"]["skipped"] == 1
