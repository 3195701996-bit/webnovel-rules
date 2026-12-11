"""Subscription consent and private calendar exports against real local EPUB plans."""
import json
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from threading import Barrier
from uuid import uuid4

import pytest
import requests
import test_novel_daily_plan as plans
from test_novel_daily_plan import (
    AUTHOR,
    DAY,
    FILENAME,
    NOTE,
    TITLES,
    create,
    imported,
    ok,
    post_plan,
    reader_records,
)
from test_novel_daily_schedule import change, schedule

from engine.novel_daily_plan import DATABASE
from server import novel_calendar as api

book, client, epub = plans.book, plans.client, plans.epub

CONTROL = "/daily-plan/calendar-subscription"
FEED = "/daily-plan/schedule.ics"


def toggle(client, book, previous, enabled=True, zone="UTC"):
    body = {"enabled": enabled, "revision": previous["revision"]}
    if enabled:
        body["timezone"] = zone
    return client.post(book + CONTROL, json=body)


def events(client, book):
    result = client.get(book + FEED)
    assert result.status_code == 200 and result.mimetype == "text/calendar"
    assert result.cache_control.no_store and result.cache_control.private and "Cookie" in result.vary
    assert result.data.endswith(b"END:VCALENDAR\r\n") and b"\n" not in result.data.replace(b"\r\n", b"")
    assert max(map(len, result.data.splitlines())) <= 75
    text = result.get_data(as_text=True)
    for secret in (book.split("/")[-1], FILENAME, AUTHOR, NOTE, *TITLES, "工程测量作业手册", "记录测站",
                   "urn:webnovel", "/api/", "wr_auth", "://", ".sqlite3"):
        assert secret not in text
    items = []
    for block in text.split("BEGIN:VEVENT\r\n")[1:]:
        item, _ = block.split("END:VEVENT\r\n")
        assert "BEGIN:VALARM\r\nTRIGGER:PT0S\r\nACTION:DISPLAY\r\n" in item
        fields = dict(line.split(":", 1) for line in item.splitlines())
        assert fields["DTSTART"].endswith("T090000") and fields["DTSTAMP"].endswith("Z")
        items.append((int(fields["SUMMARY"].split()[-2]), fields["DTSTART"][:8], fields["UID"]))
    assert len({uid for _, _, uid in items}) == len(items)
    return items


@pytest.fixture
def midnight(monkeypatch):
    # Same instant: Shanghai is on March 2, Los Angeles still on March 1.
    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return datetime(2024, 3, 2, 0, 30, tzinfo=timezone.utc).astimezone(tz)
    monkeypatch.setattr(api, "datetime", Clock)


def test_per_book_midnight_and_bounded_read_only_legacy_feed(client, book, epub, tmp_path, midnight):
    # A ZIP comment changes the imported edition identity without changing its content.
    other = imported(client, "second.epub", epub[:-2] + b"\x01\x00B")
    identifiers = []
    for key, zone, second in ((book, "Asia/Shanghai", 4), (other, "America/Los_Angeles", 3)):
        create(client, key, target=100)
        ledger = tmp_path / "books" / key.split("/")[-1] / DATABASE
        original = ledger.read_bytes()
        before = reader_records(client, key)
        initial = ok(client.get(key + CONTROL))
        assert not initial["enabled"] and initial["url"] is None and client.get(key + FEED).status_code == 404
        active = ok(toggle(client, key, initial, zone=zone))
        assert active == {"enabled": True, "timezone": zone, "url": key + FEED, "revision": active["revision"]}
        assert ok(toggle(client, key, active, zone=zone)) == active
        items = events(client, key)
        assert [n for n, _, _ in items] == [1, *range(second, second + 30)]
        assert items[0][1] == "20240228" and items[1][1] == ("20240302" if second == 4 else "20240301")
        repeated = client.get(key + FEED)
        assert client.get(key + FEED + "?day=1900-01-01&timezone=UTC").data == repeated.data
        assert ok(client.get(key + CONTROL)) == active and ledger.read_bytes() == original
        assert reader_records(client, key) == before
        identifiers.append({uid for _, _, uid in items})
    assert not identifiers[0].intersection(identifiers[1])
    assert ok(toggle(client, other, active, False))["url"] is None
    assert client.get(other + FEED).status_code == 404 and events(client, book)


def test_read_rewind_pause_finish_and_revocation(client, book, midnight):
    plan = create(client, book, target=1200)
    initial = ok(client.get(book + CONTROL))
    active = ok(toggle(client, book, initial))
    ids = {n:uid for n, _, uid in events(client, book)}
    s = ok(schedule(client, book))
    s = ok(change(client, book, s, "mark_read", number=4))
    assert 4 not in [n for n, _, _ in events(client, book)]
    # Reread opens an anchor and does not re-add a read installment.
    assert ok(schedule(client, book, number=4, revision=s["revision"]))["portion"]["number"] == 4
    assert ok(change(client, book, s, "mark_read", number=4)) == s
    s = ok(change(client, book, s, "rewind", start_on="2024-03-10"))
    after = events(client, book)
    assert after[0] == (1, "20240310", ids[1]) and 4 not in [n for n, _, _ in after]
    p = ok(post_plan(client, book, "pause", s["revision"], "2024-03-10"))["plan"]
    assert events(client, book) == []
    p = ok(post_plan(client, book, "resume", p["revision"], "2024-03-10"))["plan"]
    assert events(client, book) == after
    assert ok(client.get(book + CONTROL)) == active and p["revision"] != plan["revision"]
    for number in range(1, p["total"] + 1):
        if number != 4:
            p = ok(change(client, book, p, "mark_read", day="2024-06-01", number=number))
    assert p["status"] == "done" and events(client, book) == []
    revoked = ok(toggle(client, book, active, False))
    assert revoked["revision"] != active["revision"] and revoked["url"] is None
    assert client.head(book + FEED).status_code == client.get(book + FEED).status_code == 404
    assert toggle(client, book, active).status_code == 409
    assert ok(toggle(client, book, revoked, False)) == revoked


def test_changed_edition_rebuild_and_legacy_completion(client, book, tmp_path, midnight):
    p = create(client, book, target=500)
    p = ok(post_plan(client, book, "complete", p["revision"]))["plan"]
    active = ok(toggle(client, book, ok(client.get(book + CONTROL))))
    items = events(client, book)
    assert items[0][0:2] == (2, "20240229") and all(n != 1 for n, _, _ in items)
    path = tmp_path / "books" / book.split("/")[-1] / "_state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state["chapters"][0]["name"] = "合成勘误章名"
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    changed = client.get(book + FEED)
    assert changed.status_code == 409 and changed.json["code"] == "edition_changed"
    assert "合成勘误章名" not in changed.get_data(as_text=True)
    # A rebuild replaces the SQLite file. Consent and its independent CAS survive.
    rebuilt = ok(post_plan(client, book, "create", p["revision"], target_chars=1500))["plan"]
    assert rebuilt["completed"] == 0 and rebuilt["revision"] != p["revision"]
    assert ok(client.get(book + CONTROL)) == active and events(client, book)[0][0] == 1
    revoked = ok(toggle(client, book, active, False))
    assert revoked["url"] is None and client.get(book + FEED).status_code == 404
    state["chapters"][0]["name"] = "再次校订"
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    rejected = toggle(client, book, revoked)
    assert rejected.status_code == 409 and rejected.json["code"] == "edition_changed"
    assert ok(client.get(book + CONTROL)) == revoked


def test_conflict_and_atomic_failure(client, book, monkeypatch):
    create(client, book)
    initial = ok(client.get(book + CONTROL))
    gate = Barrier(2)

    def enable(zone):
        with client.application.test_client() as peer:
            gate.wait(5)
            return toggle(peer, book, initial, zone=zone).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(enable, ["UTC", "Asia/Tokyo"])) == [200, 409]
    active = ok(client.get(book + CONTROL))

    def full(*args):
        raise OSError("synthetic private disk path")

    monkeypatch.setattr(api, "atomic_write", full)
    denied = toggle(client, book, active, False)
    assert denied.status_code == 503 and "synthetic" not in denied.get_data(as_text=True)
    assert ok(client.get(book + CONTROL)) == active and client.get(book + FEED).status_code == 200


def test_invalid_inputs_and_unavailable_storage(client, book, tmp_path):
    initial = ok(client.get(book + CONTROL))
    ineligible = toggle(client, book, initial)
    assert ineligible.status_code == 409 and ineligible.json["code"] == "ineligible"
    create(client, book)
    for zone in (None, 1, "", "Missing/Zone", "../UTC", "localtime", "/etc/localtime", "A" * 129):
        assert toggle(client, book, initial, zone=zone).status_code == 400
    for body in ([], None, {"enabled": 1}, {"enabled": False, "revision": ""}):
        assert client.post(book + CONTROL, json=body).status_code == 400
    assert client.post(book + CONTROL, content_type="application/json", data=b"{").status_code == 400
    assert client.post(book + CONTROL, data=b" " * 4097).status_code == 413
    assert ok(client.get(book + CONTROL)) == initial
    active = ok(toggle(client, book, initial))
    folder = tmp_path / "books" / book.split("/")[-1]
    plan = folder / DATABASE
    plan.write_bytes(b"synthetic broken ledger")
    bad = client.get(book + FEED)
    assert bad.status_code == 503 and bad.cache_control.no_store and "sqlite" not in bad.get_data(as_text=True)
    assert ok(toggle(client, book, active, False))["url"] is None
    assert client.get(book + FEED).status_code == 404
    settings = folder / api.SETTINGS
    settings.write_text("{")
    assert client.get(book + CONTROL).status_code == client.get(book + FEED).status_code == 503


@pytest.mark.parametrize("leaf", ["directory", "_state.json", DATABASE, api.SETTINGS])
def test_refuse_linked_storage(client, book, tmp_path, leaf):
    create(client, book)
    active = ok(toggle(client, book, ok(client.get(book + CONTROL))))
    folder = tmp_path / "books" / book.split("/")[-1]
    target = folder if leaf == "directory" else folder / leaf
    moved = tmp_path / "original"
    target.rename(moved)
    target.symlink_to(moved)
    assert client.get(book + FEED).status_code in (404, 409, 503)
    if leaf == api.SETTINGS:
        assert toggle(client, book, active, False).status_code == 503
        assert active["revision"] in moved.read_text()


@contextmanager
def running_shelf(sandbox, password):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    root = Path(__file__).resolve().parents[1]
    env = dict(os.environ, WR_DATA_DIR=str(sandbox / "data"), WR_SOURCES_DIR=str(sandbox / "sources"),
               WR_DISABLE_BACKGROUND="1", WR_AUTH_PASSWORD=password)
    env['PYTHONUNBUFFERED'] = '1'
    with (sandbox / 'calendar-server.log').open('ab') as log, subprocess.Popen(
            [sys.executable, "app.py", "--host", "127.0.0.1", "--port", str(port)],
            cwd=root, env=env, stdout=log, stderr=subprocess.STDOUT) as process:
        try:
            with requests.Session() as http:
                http.trust_env = False
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    assert process.poll() is None, "app exited during startup"
                    try:
                        if http.get(base + "/api/health", timeout=1).status_code == 401:
                            break
                    except requests.ConnectionError:
                        pass
                    time.sleep(.05)
                else:
                    pytest.fail("isolated app did not start:\n" + (sandbox / 'calendar-server.log').read_text(errors='replace'))
                yield http, base
        finally:
            process.terminate()
            process.wait(timeout=5)


def test_real_startup_restart_and_access_boundaries(tmp_path, epub):
    password = uuid4().hex
    (tmp_path / "sources").mkdir()

    def login(http, base):
        reply = http.post(base + "/login", data={"password": password}, allow_redirects=False, timeout=3)
        assert reply.is_redirect
        health = http.get(base + "/api/health", timeout=5).json()["runtime"]
        assert health["initialized"] and health["state"].lower() == "ready"

    with running_shelf(tmp_path, password) as (http, base):
        login(http, base)
        r = http.post(base + "/api/books/import", params={"filename": FILENAME}, data=epub, timeout=5)
        assert r.status_code == 201
        key = "/api/books/" + r.json()["key"]
        plan = {"revision": "", "day": DAY, "action": "create", "target_chars": 1500}
        assert http.post(base + key + "/daily-plan", json=plan, timeout=5).ok
        off = http.get(base + key + CONTROL, timeout=3).json()
        body = {"enabled": True, "timezone": "UTC", "revision": off["revision"]}
        assert http.post(base + key + CONTROL, json=body, headers={"Origin": "https://other.invalid"},
                         timeout=3).status_code == 403
        on = http.post(base + key + CONTROL, json=body, timeout=3).json()
        assert on["url"] == key + FEED
        published = http.get(base + key + FEED, timeout=3)
        assert published.ok and "BEGIN:VEVENT" in published.text and password not in published.text

    with running_shelf(tmp_path, password) as (http, base):
        for path in (key + CONTROL, key + FEED):
            denied = http.get(base + path, timeout=3)
            assert denied.status_code == 401 and "no-store" in denied.headers["Cache-Control"]
        assert http.post(base + key + CONTROL, json=body, timeout=3).status_code == 401
        login(http, base)
        assert http.get(base + key + CONTROL, timeout=3).json() == on
        assert http.get(base + key + FEED, headers={"Host": "other.invalid"}, timeout=3).status_code == 403
        assert http.get(base + key + FEED, timeout=3).content == published.content
