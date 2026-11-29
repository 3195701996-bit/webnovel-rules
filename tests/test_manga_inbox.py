import json
import time

import pytest


@pytest.fixture
def inbox(tmp_path, monkeypatch):
    from app import app
    from server import manga_api as api, state
    client = app.test_client()
    fav = tmp_path / "favorites.json"
    hist = tmp_path / "history.json"
    for mod in (api, state):
        monkeypatch.setattr(mod, "MANGA_CACHE_DIR", str(tmp_path / "cache"))
        monkeypatch.setattr(mod, "MANGA_DOWNLOADS_DIR", str(tmp_path / "downloads"))
    monkeypatch.setattr(api, "MANGA_FAV_FILE", str(fav))
    monkeypatch.setattr(api, "MANGA_HISTORY_FILE", str(hist))
    comic = {"source": "copymanga", "comic_id": "inbox-book", "title": "合订本"}
    rows = [{"id": f"c{i}", "name": f"第{i}话"} for i in range(1, 31)]
    results = {"ok": True, "_catalog_chapters": rows}
    monkeypatch.setattr(api, "_manga_check_one", lambda *a, **kw: dict(results))
    assert client.post("/api/manga/favorites", json=comic).status_code == 200

    def check():
        started = client.post("/api/manga/favorites/check-updates/copymanga_web/inbox-book")
        assert started.status_code == 200, started.get_json()
        for _ in range(500):
            if not client.get("/api/manga/favorites/check-updates/status").json["running"]:
                return
            time.sleep(.01)
        pytest.fail("favorite check did not finish")

    def get(kind, **args):
        result = client.get("/api/manga/inbox", query_string={"kind": kind, **args})
        assert result.status_code == 200, result.get_json()
        return result.json
    return client, comic, rows, results, check, get, hist, fav, tmp_path


def test_subscription_baseline_read_gaps_checks_and_repairs(inbox):
    client, comic, rows, result, check, get, hist, _, root = inbox
    assert get("main")["pending"] == 1
    hist.write_text(json.dumps({"copymanga_web:inbox-book": {
        "read_chapter_ids": ["c" + str(n) for n in [*range(1,14), *range(19,31)]],
        "chapter_id": "c12", "pos": "第12话 P1",
    }}))
    check()
    assert get("main")["total"] == 0
    assert [r["chapter_id"] for r in get("gap")["items"]] == [f"c{i}" for i in range(14,19)]
    rows.append({"id": "c31", "name": "第31话"})
    rows.append({"id": "bonus", "name": "夏日贺图", "group": "其他系列"})
    check()
    first = get("main")["items"]
    assert [i["chapter_id"] for i in first] == ["c31"]
    assert get("extra")["items"][0]["chapter_id"] == "bonus"
    check()
    assert get("main")["items"] == first
    rows[-2]["name"] = "第31话 修订"
    check()
    assert get("main")["items"][0]["label"] == "第31话 修订"
    assert get("main")["items"][0]["detected_at"] == first[0]["detected_at"]
    result.update(ok=False, error="目录超时")
    check()
    assert get("failed")["items"][0]["reason"] == "目录超时"
    assert get("main")["items"][0]["chapter_id"] == "c31"
    assert client.post("/api/manga/history", json=dict(comic, chapter_id="c31", chapter_label="第31话 修订",
                                                      idx=30, pos="第31话 修订 P1")).status_code == 200
    assert get("main")["total"] == 0 and get("gap")["total"] == 5
    result["ok"] = True
    rows.append({"id": "unconfirmed", "name": "第31话 修订"})
    check()
    assert get("failed")["total"] == 0 and get("review")["total"] == 1
    # A missing middle page is a local repair even when a chapter has already been read.
    book = root / "downloads/copymanga/inbox-book"
    unit = book / "c4"
    unit.mkdir(parents=True)
    (book / "_info.json").write_text(json.dumps({"chapters": [{"id":"c4","name":"第4话","download_page_count":3}]}))
    for i in (0, 2):
        (unit / f"{i:04}.jpg").write_bytes(b"\xff\xd8\xff" + b"p"*1400)
    from server.state import _invalidate_manga_download_scan
    _invalidate_manga_download_scan("copymanga","inbox-book")
    assert [i["chapter_id"] for i in get("repair")["items"]] == ["c4"]
    (unit / "0001.jpg").write_bytes((unit/"0000.jpg").read_bytes())
    _invalidate_manga_download_scan("copymanga","inbox-book")
    assert get("repair")["total"] == 0
    assert get("gap", limit=2, page=8)["page"] == 3
    assert get("extra", q="无此书")["total"] == 0


def test_remove_and_refollow_or_legacy_progress_establishes_fresh_baseline(inbox):
    client, comic, rows, result, check, get, hist, fav, root = inbox
    hist.write_text(json.dumps({"copymanga:inbox-book": {"chapter_id": "c30", "pos": "第30话 P1"}}))
    check()
    assert get("gap")["total"] == 0
    rows.append({"id": "extra", "name": "番外"})
    check()
    assert get("extra")["total"] == 1
    assert client.delete("/api/manga/favorites/copymanga_web/inbox-book").status_code == 200
    assert get("extra")["total"] == 0
    assert client.post("/api/manga/favorites", json=comic).status_code == 200
    check()
    assert get("extra")["total"] == 0
    path = next((root / "_subscriptions").glob("*.json"))
    path.write_text("{")
    assert get("failed")["total"] == 1
    check()
    assert get("failed")["total"] == 0 and get("main")["total"] == 0
    assert len(list(path.parent.glob("*.damaged-*.json"))) == 1
    old_data = path.read_bytes()
    result["_catalog_chapters"] = []
    check()
    assert get("failed")["total"] == 1 and path.read_bytes() == old_data
    assert client.get("/api/manga/inbox?kind=invalid").status_code == 400
    fav.write_text("null")
    assert client.get("/api/manga/inbox").status_code == 503


def test_reissued_ids_need_explicit_read_and_reappearing_groups_keep_identity(inbox):
    client, comic, rows, _, check, get, *_ = inbox
    check()
    def read(chapter_id):
        response = client.post("/api/manga/history", json=dict(comic, chapter_id=chapter_id,
                               chapter_label="第30话", idx=29, pos="第30话 P1"))
        assert response.status_code == 200
    read("c30")
    rows[-1]["id"] = "reissued"
    check()
    assert [r["chapter_id"] for r in get("review")["items"]] == ["reissued"]
    read("reissued")
    assert get("review")["total"] == 0
    rows.extend([{"id": "n", "name": "新篇"}, {"id": "a", "name": "附录"}, {"id": "b", "name": "附录"}])
    check()
    initial = get("main")["items"]
    assert [r["chapter_id"] for r in initial] == ["n"]
    assert {r["chapter_id"] for r in get("review")["items"]} == {"a", "b"}
    dropped = [rows.pop(0), rows.pop(-3)]
    check()
    assert get("main")["total"] == 0
    rows.insert(0, dropped[0])
    rows.insert(-2, dropped[1])
    check()
    assert get("main")["items"] == initial


def test_reading_one_work_only_recalculates_that_work(inbox, monkeypatch):
    client, comic, rows, _, _, get, _, _, _ = inbox
    from server import manga_inbox
    other = dict(comic, comic_id="second")
    assert client.post("/api/manga/favorites", json=other).status_code == 200
    def check_all():
        assert client.post("/api/manga/favorites/check-updates").status_code == 200
        for _ in range(500):
            if not client.get("/api/manga/favorites/check-updates/status").json["running"]:
                return
            time.sleep(.01)
        pytest.fail("检查超时")
    check_all()
    rows.append({"id": "new", "name": "更新篇"})
    check_all()
    original = manga_inbox.load_snapshot
    opened = []
    def observe(path, token):
        opened.append(path)
        return original(path, token)
    monkeypatch.setattr(manga_inbox, "load_snapshot", observe)
    assert get("main")["total"] == 2
    assert len(opened) == 2
    assert get("main", q="拷贝", limit=1)["total"] == 2
    assert len(opened) == 2
    assert client.post("/api/manga/history", json=dict(comic, chapter_id="new", chapter_label="更新篇",
                                                       idx=30, pos="更新篇 P1")).status_code == 200
    assert [item["comic_id"] for item in get("main")["items"]] == ["second"]
    assert len(opened) == 3
