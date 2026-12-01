"""Exercise the recap with actual local chapters, reader progress, and revision changes."""

import json
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from engine import novel_recap
from engine.app_utils import cache_key_of
from server import novel_api, state

PUBLIC = "林舟在旧桥下找到了一张褪色的船票。"
GAP = "不能出现在回顾里的暗号。"
ENDING = "守桥人收起钥匙，向北岸走去。"
TEXT = [
    PUBLIC + GAP + ENDING,
    "第一个证人正在等候调查。",
    "他们把小船拖到了树下。",
    "灯塔在三更时再次点亮。",
]


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app

    root = tmp_path / "books"
    root.mkdir()
    for mod in (state, novel_api):
        monkeypatch.setattr(mod, "BOOKS_DIR", str(root))
    monkeypatch.setattr(
        novel_api, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json")
    )
    chapters = [{"name": f"第{i + 1}章", "url": f"urn:c:{i}"} for i in range(4)]
    for key in ("a", "b"):
        folder = root / key
        folder.mkdir()
        (folder / "_state.json").write_text(
            json.dumps(
                {
                    "book": {
                        "name": "渡口",
                        "source_uid": key,
                        "book_url": "urn:novel:" + key,
                    },
                    "chapters": chapters,
                }
            )
        )
        for chapter, line in zip(chapters, TEXT):
            (folder / (cache_key_of(chapter["url"]) + ".cache")).write_text(
                chapter["name"] + "\n" + line
            )
    return app, root


def notice(client, n, spans, key="a"):
    base = f"/api/books/{key}"
    chapter = client.get(f"{base}/chapter/{n}").json
    return client.post(
        f"{base}/recap/passages",
        json={
            "chapter_url": chapter["url"],
            "revision": chapter["revision"],
            "passages": [{"paragraph": 0, "start": a, "end": b} for a, b in spans],
        },
    )


def report(client, key="a"):
    response = client.get(f"/api/books/{key}/recap")
    assert response.status_code == 200 and response.cache_control.no_store
    return response.json


def test_jump_rewind_and_no_synthesized_history(library):
    app, root = library
    c = app.test_client()
    assert (
        c.post("/api/books/a/progress", json={"idx": 4, "pct": 90}).status_code == 200
    )
    assert report(c)["entries"] == []
    assert not (root / "a" / novel_recap.STORE).exists()
    assert notice(c, 1, [(0, len(PUBLIC))]).status_code == 200
    assert notice(c, 3, [(0, len(TEXT[2]))]).status_code == 200
    assert notice(c, 4, [(0, len(TEXT[3]))]).status_code == 200
    items = report(c)["entries"]
    assert [(item["index"], item["quote"]) for item in items] == [
        (1, PUBLIC),
        (3, TEXT[2]),
        (4, TEXT[3]),
    ]
    assert TEXT[1] not in str(items) and ENDING not in str(items)
    assert report(c, "b")["entries"] == []
    assert c.post("/api/books/a/progress", json={"idx": 1, "pct": 0}).status_code == 200
    # A chapter-only progress number cannot reveal how far into its text the reader returned.
    assert report(c)["entries"] == []
    assert notice(c, 1, [(0, 7)]).status_code == 200
    assert [it["quote"] for it in report(c)["entries"]] == [PUBLIC[:7]]


def test_disjoint_ranges_rereads_and_concurrent_replays(library):
    app, root = library
    c = app.test_client()
    a = len(PUBLIC) + len(GAP)
    points = [(0, len(PUBLIC)), (a, len(TEXT[0]))]
    with ThreadPoolExecutor(6) as pool:
        jobs = [
            pool.submit(notice, app.test_client(), 1, [span]) for span in points * 4
        ]
        assert all(f.result().status_code == 200 for f in jobs)
    assert notice(c, 1, points).status_code == 200
    with sqlite3.connect(root / "a" / novel_recap.STORE) as db:
        assert (
            db.execute("SELECT start,end FROM passages ORDER BY start").fetchall()
            == points
        )
    latest = report(c)["entries"][0]
    assert latest["quote"] == ENDING and latest["start"] == a
    assert notice(c, 1, [(0, 6)]).status_code == 200
    assert report(c)["entries"][0]["quote"] == PUBLIC[:6]
    assert GAP not in str(report(c)["entries"])


def test_revision_and_edition_ownership_are_rechecked(library):
    app, root = library
    c = app.test_client()
    initial = c.get("/api/books/a/chapter/1").json
    assert notice(c, 1, [(0, 5)]).status_code == 200
    shutil.copyfile(root / "a" / novel_recap.STORE, root / "b" / novel_recap.STORE)
    assert report(c, "b")["entries"] == []
    (root / "a" / (cache_key_of(initial["url"]) + ".cache")).write_text(
        "第1章\n后来出版的不同结局。"
    )
    page = report(c)
    assert page["skipped"] == 1 and page["entries"] == []
    r = c.post(
        "/api/books/a/recap/passages",
        json={
            "chapter_url": initial["url"],
            "revision": initial["revision"],
            "passages": [{"paragraph": 0, "start": 0, "end": 5}],
        },
    )
    assert r.status_code == 409
    assert notice(c, 1, [(0, 8)]).status_code == 200
    assert report(c)["entries"][0]["quote"] == "后来出版的不同结"


def test_cache_ambiguity_bounds_and_unicode(library):
    app, root = library
    c = app.test_client()
    url = "urn:c:0"
    p = root / "a" / (cache_key_of(url) + ".cache")
    p.write_text("第1章\n🌁𠮷野岸边 e\u0301 还有人在等船。")
    assert notice(c, 1, [(1, 5)]).status_code == 200
    assert report(c)["entries"][0]["quote"] == "𠮷野岸边"
    for spans in [[(1, True)], [(10, 1000)], [(0, 2), (-1, 3)], []]:
        assert notice(c, 1, spans).status_code == 400
    assert report(c)["entries"][0]["quote"] == "𠮷野岸边"
    catalog = root / "a" / "_state.json"
    state_json = json.loads(catalog.read_text())
    state_json["chapters"].append({"url": url, "name": "另一章"})
    catalog.write_text(json.dumps(state_json))
    assert report(c)["entries"] == []


def test_changed_chapter_order_follows_urls_and_does_not_read_future_bodies(
    library, monkeypatch
):
    app, root = library
    c = app.test_client()
    for n in (1, 3, 4):
        assert notice(c, n, [(0, 5)]).status_code == 200
    path = root / "a" / "_state.json"
    obj = json.loads(path.read_text())
    obj["chapters"].reverse()
    path.write_text(json.dumps(obj))
    seen = []
    original = novel_recap._chapter

    def watch(directory, chapters, index, urls, ambiguous):
        seen.append(urls[index - 1])
        return original(directory, chapters, index, urls, ambiguous)

    monkeypatch.setattr(novel_recap, "_chapter", watch)
    assert [r["chapter_url"] for r in report(c)["entries"]] == ["urn:c:3"]
    assert seen == ["urn:c:3"]


def test_scroll_reuses_lengths_and_rechecks_same_size_rewrite(library, monkeypatch):
    import os
    from pathlib import Path

    app, root = library
    c = app.test_client()
    chapter = c.get("/api/books/a/chapter/1").json
    path = root / "a" / (cache_key_of(chapter["url"]) + ".cache")
    reads = []
    original_read = Path.read_text

    def count_read(self, *args, **kwargs):
        if self == path:
            reads.append(self)
        return original_read(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", count_read)
    data = {
        "chapter_url": chapter["url"],
        "revision": chapter["revision"],
        "passages": [{"paragraph": 0, "start": 0, "end": 3}],
    }
    endpoint = "/api/books/a/recap/passages"
    for end in [3, 4, 5]:
        data["passages"][0]["end"] = end
        assert c.post(endpoint, json=data).status_code == 200
    assert reads == [path]
    before = path.stat()
    replacement = path.with_suffix(".incoming")
    replacement.write_text(original_read(path).replace("林舟", "何帆"))
    assert replacement.stat().st_size == before.st_size
    os.utime(replacement, ns=(before.st_atime_ns, before.st_mtime_ns))
    replacement.replace(path)
    assert c.post(endpoint, json=data).status_code == 409
    assert reads == [path, path]
    assert report(c)["entries"] == []
