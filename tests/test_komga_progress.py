"""An offline page belongs to a Komga server, account, series and book together."""

import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from flask import Flask, abort, jsonify, request
from werkzeug.serving import make_server

from engine import komga_client as kc, komga_progress as kp


@pytest.fixture
def library(tmp_path, monkeypatch):
    upstream = Flask(__name__)
    state = dict(online=True, lost=False, misidentified=False, writes=[], remote={})
    keys = {"test-a": "A", "test-b": "B"}

    def account():
        if not state["online"]:
            abort(503)
        return keys[request.headers["X-API-Key"]]

    @upstream.get("/api/v2/users/me")
    def user():
        who = account()
        return jsonify(
            id="B" if state["misidentified"] else who, email="display@example.invalid"
        )

    @upstream.get("/api/v1/books/<book>")
    def info(book):
        who = account()
        return jsonify(
            id=book,
            seriesId="reassigned" if book == "gone" else "series",
            media={"pagesCount": 3},
            readProgress=state["remote"].get((who, book)),
        )

    @upstream.patch("/api/v1/books/<book>/read-progress")
    def send(book):
        who = account()
        body = request.get_json()
        state["writes"].append((who, book, body))
        state["remote"][who, book] = body
        if state["lost"]:
            state["lost"] = False
            abort(503)
        return "", 204

    upstream_server = make_server("127.0.0.1", 0, upstream)
    t = threading.Thread(target=upstream_server.serve_forever, daemon=True)
    t.start()
    try:
        url = f"http://127.0.0.1:{upstream_server.server_port}"
        a, b = [
            kc.KomgaClient(url, key).connect(tmp_path, "家中")["id"] for key in keys
        ]
        monkeypatch.setattr(kp, "kick", lambda *args: None)
        yield a, b, state, url
    finally:
        upstream_server.shutdown()
        t.join(5)
        upstream_server.server_close()


def test_offline_then_other_account_then_same_account(library, tmp_path):
    a, b, state, url = library
    work = a + "~series"
    state["online"] = False
    kp.record(tmp_path, work, "book", "第 P90 册 P2", 10)
    with pytest.raises(kc.KomgaError):
        kp.flush(tmp_path, a)
    kc.forget(tmp_path, a)
    state["online"] = True
    kp.flush(tmp_path, b)
    assert not state["writes"] and kp.pending_count(tmp_path, a) == 1
    assert kc.KomgaClient(url, "test-a").connect(tmp_path, "更新的名字")["id"] == a
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda _: kp.flush(tmp_path, a), range(2)))
    assert state["writes"] == [("A", "book", {"page": 2})]
    assert kp.pending_count(tmp_path, a) == 0
    kp.record(tmp_path, work, "book", "第 P90 册 P2", 12)
    kp.record(tmp_path, work, "book", "上一条迟到的记录 P1", 11)
    kp.flush(tmp_path, a)
    assert len(state["writes"]) == 1


def test_ack_lost_and_partial_failure(library, tmp_path):
    a, _, state, _ = library
    work = a + "~series"
    kp.record(tmp_path, work, "gone", "旧册 P2", 1)
    kp.record(tmp_path, work, "kept", "有效册 P3", 2)
    state["lost"] = True
    with pytest.raises(kc.KomgaError):
        kp.flush(tmp_path, a)
    assert kp.pending_count(tmp_path, a) == 2
    with pytest.raises(kc.KomgaError, match="系列标识"):
        kp.flush(tmp_path, a)
    assert state["writes"] == [("A", "kept", {"completed": True})]
    assert kp.pending_count(tmp_path, a) == 1


def test_server_identity_change_never_writes(library, tmp_path):
    a, _, state, _ = library
    kp.record(tmp_path, a + "~series", "book", "章名 P1", 1)
    state["misidentified"] = True
    with pytest.raises(kc.KomgaError, match="其他账号"):
        kp.flush(tmp_path, a)
    assert not state["writes"] and kp.pending_count(tmp_path, a) == 1


def test_history_and_local_resume_use_only_trailing_page(
    library, tmp_path, monkeypatch
):
    from app import app
    from server import manga_api

    a, _, _, _ = library
    history = tmp_path / "history.json"
    monkeypatch.setattr(manga_api, "MANGA_HISTORY_FILE", str(history))
    monkeypatch.setattr(manga_api, "MANGA_STATE_DIR", str(tmp_path))
    client = app.test_client()
    target = a + "~series"
    data = dict(
        source="komga",
        comic_id=target,
        chapter_id="book",
        chapter_label="馆藏 P90 卷",
        idx=0,
        pos="馆藏 P90 卷 P2 ",
    )
    for invalid in [dict(comic_id="series"), dict(chapter_id="bad/id"), dict(pos={})]:
        assert (
            client.post("/api/manga/history", json={**data, **invalid}).status_code
            == 400
        )
    assert not history.exists()
    assert client.post("/api/manga/history", json=data).json == {"ok": True}
    assert (
        manga_api._resume_payload(
            "komga", target, [{"id": "book", "title": data["chapter_label"]}]
        )["page"]
        == 2
    )
    assert kp.pending_count(tmp_path, a) == 1
