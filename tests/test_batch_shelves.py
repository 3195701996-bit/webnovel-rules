import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from server import manga_api, shelves, state


@pytest.fixture
def library(tmp_path, monkeypatch):
    import app
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(manga_api, "MANGA_FAV_FILE", str(tmp_path / "favorites.json"))
    return app.app


def batch(client, items, **destination):
    return client.post("/api/shelves/batch", json={"items": items, **destination})


def novel(source, title="港口志"):
    return {"kind": "novel", "title": title, "author": "吴平", "tags": ["航运史"],
            "source": source, "url": "https://example.org/port"}


def comic(source, key):
    return {"kind": "manga", "title": "测绘纪实", "source": source, "key": key, "author": "林舟"}


def test_preserves_choice_order_edition_and_idempotence(library):
    client = library.test_client()
    a, b = novel("archive"), novel("press")
    works = [a, comic("copymanga_web", "port"), b, comic("copymanga", "port"), a]
    response = batch(client, works, id="later")
    assert response.json == {"ok": True, "added": 3, "existing": 0, "total": 3}
    rows = client.get("/api/shelves/later").json
    assert [item["source"] for item in rows["entries"]] == ["archive", "copymanga_web", "press"]
    assert rows["entries"][0]["tags"] == a["tags"] and not rows["entries"][0]["cached"]
    store = Path(shelves._path())
    before = store.read_bytes()
    assert batch(client, works[::-1], id="later").json == {"ok": True, "added": 0, "existing": 3, "total": 3}
    assert store.read_bytes() == before
    assert not Path(manga_api.MANGA_FAV_FILE).exists()


def test_favorite_preserves_read_identity_updates_and_transport_alias(library):
    client = library.test_client()
    path = Path(manga_api.MANGA_FAV_FILE)
    old = {"title": "原版", "ts": 17, "inbox_subscription": "same", "latest_ts": 301,
           "known_chapter_ids": ["v1", "c1"], "cover": "https://example.org/old.jpg"}
    path.write_text(json.dumps({"copymanga_web:port": old}))
    result = batch(client, [comic("copymanga", "port"), comic("new", "port"),
                            comic("jm", "jm123"), comic("jm", "123")], favorite=True)
    assert result.json == {"ok": True, "added": 2, "existing": 1, "total": 3}
    store = json.loads(path.read_text())
    assert store["copymanga_web:port"] == {**old, "author": "林舟"}
    assert store["new:port"]["title"] == "测绘纪实" and store["jm:123"]["transport_source"] == "jm"
    assert not Path(shelves._path()).exists()
    stamp = store["jm:123"]["ts"]
    assert batch(client, [comic("jm", "jm123")], favorite=True).json["added"] == 0
    assert json.loads(path.read_text())["jm:123"]["ts"] == stamp


@pytest.mark.parametrize("bad", [
    {"items": []}, {"items": [novel("a")], "favorite": True},
    {"id": "later", "favorite": True, "items": [comic("x", "1")]},
    {"id": "later", "items": [novel("a"), comic("source", "../invalid")]},
    {"id": "missing", "items": [novel("a")]},
    {"id": "later", "items": [novel("only"), comic("peppercarrot", "withdrawn-reference")]},
    {"favorite": True, "items": [comic("a", "b"), comic("bad:source", "x")]},
    {"id": "later", "items": [novel("www.aozora.gr.jp")]},
])
def test_invalid_or_withdrawn_selection_writes_nothing(library, bad):
    c = library.test_client()
    assert c.post("/api/shelves/batch", json=bad).status_code >= 400
    assert not Path(shelves._path()).exists() and not Path(manga_api.MANGA_FAV_FILE).exists()


def test_picker_omits_hidden_and_smart_and_rechecks_at_submit(library, monkeypatch):
    c = library.test_client()
    def change(op, **kwargs):
        return c.post("/api/shelves", json={"op": op, **kwargs}).json
    smart = change("create", name="待查文集", rule={"status": "paused"})["id"]
    hidden = change("create", name="暂藏")["id"]
    change("visibility", id=hidden, hidden=True, revision=0)
    monkeypatch.setattr(shelves, "_catalog", lambda _: pytest.fail("picker scanned library"))
    groups = c.get("/api/shelves?manual_only=1&include_hidden=1").json["groups"]
    assert [g["id"] for g in groups] == ["later"]
    for gid in (hidden, smart):
        assert batch(c, [novel("press")], id=gid).status_code == 409
    assert change("delete", id=hidden, revision=1)["ok"]
    assert batch(c, [novel("press")], id=hidden).status_code == 404


def test_stale_official_edition_in_mixed_batch_preserves_shelf(library):
    c = library.test_client()
    preserved = dict(novel("custom"), url="https://example.org/ebooks/14838")
    assert batch(c, [preserved], id="later").json["added"] == 1
    path = Path(shelves._path())
    before = path.read_bytes()
    for url in ("https://www.gutenberg.org/ebooks/14838",
                "https://www.gutenberg.org/cache/epub/14838/pg14838-images-3.epub",
                "https://unglue.it/download_ebook/433500/?feed=opds"):
        items = [novel("press"), dict(novel("old-search"), url=url)]
        assert batch(c, items, id="later").status_code == 409
        assert path.read_bytes() == before


def test_added_or_restored_single_reference_respects_current_catalog(isolated_comic_library, monkeypatch):
    from server import novel_api
    c, root = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(root))
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(root / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(root / "progress.json"))
    old = dict(novel("old-search"), url="https://www.gutenberg.org/ebooks/14838")
    def add(item):
        return c.post("/api/shelves", json=dict(op="add", id="later", item=item))

    assert add(old).status_code == 409
    legacy_manga = comic("peppercarrot", "retired-reference")
    assert add(legacy_manga).status_code == 409
    assert not Path(shelves._path()).exists()
    # Emulate an old saved reference, without fetching or importing the book.
    with monkeypatch.context() as previous:
        previous.setattr(shelves, "withdrawn_novel_edition", lambda *_: False)
        assert add(old).status_code == 200
    personal = dict(legacy_manga, local=True)
    assert add(personal).status_code == 200
    saved = Path(shelves._path()).read_bytes()
    for path in ("/api/shelves/later", "/api/shelves/search?kind=novel"):
        entries = c.get(path).json["entries"]
        row = next(e for e in entries if e["kind"] == "novel")
        assert not row["cached"] and "url" not in row and "source" not in row
    picked = c.get("/api/shelves/later/pick", query_string={"q":old["title"]}).json["entry"]
    assert "url" not in picked
    assert Path(shelves._path()).read_bytes() == saved


@pytest.mark.parametrize("favorite", [False, True])
def test_concurrent_saves_and_io_failure_are_atomic(library, monkeypatch, favorite):
    from engine import app_utils
    dest = {"favorite": True} if favorite else {"id": "later"}
    def save():
        with library.test_client() as c:
            return batch(c, [comic("src", str(i)) for i in range(60)], **dest).json["added"]
    with ThreadPoolExecutor(5) as pool:
        assert sorted(pool.map(lambda _: save(), range(5))) == [0, 0, 0, 0, 60]
    path = Path(manga_api.MANGA_FAV_FILE if favorite else shelves._path())
    original = path.read_bytes()
    def fail(*args):
        raise OSError("no space")
    monkeypatch.setattr(app_utils, "atomic_write", fail)
    c = library.test_client()
    assert batch(c, [comic("src", "another")], **dest).status_code == 500
    assert path.read_bytes() == original


def test_corrupt_subscription_and_membership_keep_their_original_bytes(library):
    c = library.test_client()
    path = Path(manga_api.MANGA_FAV_FILE)
    path.write_bytes(b'{"src:1":null}')
    assert batch(c, [comic("src", "2")], favorite=True).status_code == 409
    assert path.read_bytes() == b'{"src:1":null}'
    row = novel("press")
    assert batch(c, [row], id="later").json["added"] == 1
    path = Path(shelves._path())
    store = json.loads(path.read_text())
    next(iter(store["groups"]["later"]["entries"].values()))["added"] = None
    path.write_text(json.dumps(store))
    before = path.read_bytes()
    assert batch(c, [row, novel("new")], id="later").status_code == 409
    assert path.read_bytes() == before
