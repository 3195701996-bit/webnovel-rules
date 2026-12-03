"""Delayed updates must not overwrite later choices, including unsubscribe and read."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Event

import pytest


@pytest.mark.parametrize("operation", ["newer", "resubscribe"])
def test_slow_refresh_keeps_latest_state(tmp_path, monkeypatch, operation):
    from app import app
    from engine import rss
    from server import state

    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    started, release = Event(), Event()
    url = "https://engineering.example/bulletins.xml"

    def edition(title):
        return title, [{"id": "laser", "title": title, "author": "Metrology", "published": "", "link": "", "text": title}]

    monkeypatch.setattr(rss, "fetch", lambda _: edition("Initial results"))
    client = app.test_client()
    fid = client.post("/api/rss", json={"url": url}).get_json()["feed"]["id"]
    path = f"/api/rss/{fid}"

    def slow(_):
        started.set()
        assert release.wait(5)
        return edition("Interim results")

    def delayed_request():
        with app.test_client() as worker:
            return worker.post(path + "/refresh").status_code

    monkeypatch.setattr(rss, "fetch", slow)
    with ThreadPoolExecutor(max_workers=1) as workers:
        delayed = workers.submit(delayed_request)
        try:
            assert started.wait(5)
            monkeypatch.setattr(rss, "fetch", lambda _: edition("Corrected results"))
            if operation == "newer":
                assert client.post(path + "/refresh").status_code == 200
            else:
                assert client.delete(path).status_code == 200
                new_id = client.post("/api/rss", json={"url": url}).get_json()["feed"]["id"]
                assert new_id != fid
                path = f"/api/rss/{new_id}"
            assert client.post(path + "/entries/laser/read", json={"read": True}).status_code == 200
        finally:
            release.set()
        assert delayed.result(5) == (200 if operation == "newer" else 404)
    article = client.get(path + "/entries/laser").get_json()
    assert article["entry"]["text"] == "Corrected results"
    assert article["entry"]["read"] is True
    assert article["feed"]["unread"] == 0


def test_index_upgrade_keeps_cached_text_and_read_marks(tmp_path, monkeypatch):
    from app import app
    from engine import rss
    from server import state

    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    item = {"id": "survey", "title": "Survey", "published": "", "author": "", "link": "", "text": "Survey procedure"}
    monkeypatch.setattr(rss, "fetch", lambda _: ("Metrology", [item]))
    client = app.test_client()
    feed = client.post("/api/rss", json={"url": "https://engineering.example/survey"}).get_json()["feed"]
    article = "/api/rss/" + feed["id"] + "/entries/survey"
    assert client.post(article + "/read", json={"read": True}).status_code == 200
    with closing(sqlite3.connect(tmp_path / "rss.sqlite3")) as db, db:
        db.execute("DROP INDEX rss_read_order")
        db.execute("PRAGMA user_version=1")
    monkeypatch.setattr(rss, "fetch", lambda _: pytest.fail("offline upgrade contacted publisher"))
    result = client.get(article).get_json()
    assert result["entry"]["text"] == item["text"] and result["entry"]["read"] is True
    assert (result["feed"]["count"], result["feed"]["unread"]) == (1, 0)
    with closing(sqlite3.connect(tmp_path / "rss.sqlite3")) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 5
