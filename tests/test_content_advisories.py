"""Local-only topic preferences, edition identities, provenance and concurrent updates."""
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from threading import Barrier

import pytest

ROOT = "/api/content-advisories"
PREFS = ROOT + "/preferences"
PERSONAL = ROOT + "/personal"
EVAL = ROOT + "/evaluate"
NOVEL = {"kind": "novel", "source": "archives", "id": "https://reading.example/edition?rev=1"}
COMIC = {"kind": "manga", "source": "copymanga", "id": "bridge-survey"}


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app
    from server import state

    monkeypatch.setattr(state, "DATA_DIR", tmp_path)
    return app.test_client(), tmp_path / "content_advisories.sqlite3"


def assess(client, *works):
    result = client.post(EVAL, json={"works": works})
    assert result.status_code == 200 and result.cache_control.no_store
    return result.json["results"]


def tagged(work, *pairs):
    return {**work, "evidence": [{"origin": origin, "topic": topic} for origin, topic in pairs]}


def test_preferences_are_opt_in_and_assessment_creates_no_browsing_record(library):
    client, store = library
    assert client.get(PREFS).json == {"topics": []}
    assert assess(client, tagged(NOVEL, ("source", "地震"))) == [
        {"status": "off", "matches": [], "personal": []}]
    assert not store.exists()
    assert client.put(PREFS, json={"topics": ["地震"]}).json == {"topics": ["地震"]}
    before = store.read_bytes()
    result = assess(client, NOVEL, tagged(COMIC, ("community", "工程史")))
    assert [row["status"] for row in result] == ["unknown", "unmatched"]
    assert store.read_bytes() == before
    assert not list(store.parent.glob("*.sqlite3-*"))


def test_provenance_preserves_preference_order_and_never_guesses_from_titles(library):
    client, _ = library
    client.put(PREFS, json={"topics": ["地震", "戰爭", "WAR", "ｗａｒ", "重建"]})
    assert client.get(PREFS).json["topics"] == ["地震", "戰爭", "WAR", "重建"]
    assert client.put(PERSONAL, json={**NOVEL, "topics": ["战争", "重建"]}).status_code == 200
    evidence = tagged(NOVEL, ("community", "战争"), ("publisher", "戰爭"), ("source", "地震"),
                      ("source", "wAr"), ("publisher", "戰爭"))
    first, second = assess(client, evidence, dict(COMIC, title="地震記錄", description="WAR"))
    assert first == {"status": "matched", "personal": ["战争", "重建"], "matches": [
        {"topic": "地震", "origins": ["source"]},
        {"topic": "戰爭", "origins": ["publisher", "community", "personal"]},
        {"topic": "WAR", "origins": ["source"]}, {"topic": "重建", "origins": ["personal"]}]}
    assert second["status"] == "unknown"
    other, = assess(client, tagged(COMIC, ("publisher", "warning"), ("community", "地震仪器")))
    assert other["status"] == "unmatched"


def test_edition_notes_survive_reopen_with_no_work_url_on_disk(library):
    from app import app

    client, store = library
    for work in (NOVEL, COMIC, dict(COMIC, source="jm", id="JM123456")):
        assert client.put(PERSONAL, json={**work, "topics": ["密闭空间"]}).status_code == 200
    restarted = app.test_client()
    restarted.put(PREFS, json={"topics": ["密闭空间"]})
    rows = assess(restarted, dict(COMIC, source="copymanga_web"), dict(COMIC, source="jm", id="123456"),
                  NOVEL, dict(NOVEL, id=NOVEL["id"]+"0"), dict(NOVEL, source="archives-2"),
                  dict(NOVEL, kind="manga"), dict(NOVEL, id=NOVEL["id"]+"#annotated"))
    assert [r["status"] for r in rows] == ["matched"]*3 + ["unknown"]*4
    assert NOVEL["id"].encode() not in store.read_bytes()
    restarted.put(PERSONAL, json={**NOVEL, "topics": []})
    assert [r["status"] for r in assess(restarted, NOVEL, COMIC)] == ["unknown", "matched"]
    restarted.put(PREFS, json={"topics": []})
    assert assess(client, COMIC) == [{"status": "off", "matches": [], "personal": ["密闭空间"]}]


@pytest.mark.parametrize(("url", "reference"), [(PREFS, {}), (PERSONAL, NOVEL)])
def test_concurrent_editors_detect_conflict_and_allow_idempotent_retry(library, url, reference):
    from app import app

    client, _ = library
    barrier = Barrier(2)

    def save(label):
        with app.test_client() as concurrent:
            barrier.wait(timeout=5)
            response = concurrent.put(url, json={**reference, "topics": [label], "previous": []})
            return response.status_code, response.json["topics"]

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(save, ["甲", "乙"]))
    assert sorted(code for code, _ in results) == [200, 409]
    winning = results[0][1]
    assert results[1][1] == winning
    assert client.put(url, json={**reference, "topics": winning, "previous": []}).status_code == 200
    assert client.put(url, json={**reference, "topics": ["终版"], "previous": winning}).status_code == 200


def test_batch_reads_one_snapshot_does_not_store_remote_classifications(library, monkeypatch):
    from server import content_advisories as advisory

    client, store = library
    client.put(PREFS, json={"topics": ["船舶"]})
    traces = []
    real = sqlite3.connect

    def traced(*args, **kwargs):
        db = real(*args, **kwargs)
        db.set_trace_callback(traces.append)
        return db

    monkeypatch.setattr(advisory.sqlite3, "connect", traced)
    works = [tagged(dict(NOVEL, id=f"https://survey.example/{i}"), ("publisher", "船舶")) for i in range(200)]
    assert all(row["status"] == "matched" for row in assess(client, *works))
    assert sum(s.startswith("SELECT ") for s in traces) == 1
    with closing(real(store)) as db:
        assert db.execute("SELECT count(*) FROM topic_lists").fetchone() == (1,)
    assert client.post(EVAL, json={"works": works+[COMIC]}).status_code == 400


@pytest.mark.parametrize(("method", "url", "body"), [
    ("put", PREFS, {"topics": "地震"}), ("put", PREFS, {"topics": [" "]}),
    ("put", PREFS, {"topics": ["a"*81]}), ("put", PREFS, {"topics": ["a"]*65}),
    ("put", PERSONAL, {**NOVEL, "id": "a\0b", "topics": []}),
    ("put", PERSONAL, {**NOVEL, "kind": {}, "topics": []}),
    ("post", EVAL, {"works": [tagged(NOVEL, ("personal", "pretend"))]}),
    ("post", EVAL, {"works": [{**NOVEL, "evidence": [{"origin": [], "topic": "x"}]}]}),
    ("post", EVAL, {"works": [{**NOVEL, "evidence": ["topic"]}]}),
    ("post", EVAL, {"works": [{**NOVEL, "evidence": [{"origin":"source","topic":"x"}]*129}]}),
    ("post", EVAL, {"works": {}}), ("post", EVAL, []),
])
def test_invalid_data_leaves_preferences_and_notes_intact(library, method, url, body):
    client, store = library
    client.put(PREFS, json={"topics": ["运输"]})
    before = store.read_bytes()
    assert getattr(client, method)(url, json=body).status_code == 400
    assert store.read_bytes() == before


def test_unreadable_saved_preferences_are_reported_as_unavailable(library):
    client, store = library
    client.put(PREFS, json={"topics":["运输"]})
    with closing(sqlite3.connect(store)) as db, db:
        db.execute("UPDATE topic_lists SET topics='broken'")
    assert client.get(PREFS).status_code == 503
    assert client.post(EVAL, json={"works": [NOVEL]}).status_code == 503
    assert client.put(PREFS, json={"topics":[]}).status_code == 503
    with closing(sqlite3.connect(store)) as db:
        assert db.execute("SELECT topics FROM topic_lists").fetchone() == ("broken",)
