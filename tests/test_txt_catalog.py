from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier

import pytest

from engine.app_utils import cache_key_of


DEFAULT = {"kind": "default"}
BY_LOG = {"kind": "custom", "pattern": r"(?:第一章 校准|记录 [A-Z])"}
RAW = "第一章 校准\r\n基准点复核。\r\n第二章 测量\r\n记录 A\r\n北侧读数。\r\n记录 B\r\n南侧读数。"


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    import app
    from server import novel_api, state
    books = tmp_path / "books"
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(books))
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(novel_api, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    monkeypatch.setattr(state, "BOOKS_DIR", str(books))
    monkeypatch.setattr(state, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    client = app.app.test_client()
    def add(raw=RAW):
        response = client.post("/api/books/import?filename=survey.txt", data=raw.encode("gb18030"))
        assert response.status_code == 201
        key = response.json["key"]
        return "/api/books/" + key, books / key
    return client, add


def preview(client, base, rule=BY_LOG):
    response = client.post(base + "/txt-chapters/preview", json={"rule": rule})
    assert response.status_code == 200, response.data
    return response.json


def apply(client, base, snapshot, rule=BY_LOG):
    return client.post(base + "/txt-chapters/apply", json={"rule": rule, "revision": snapshot["revision"]})


def test_apply_read_export_and_restore_legacy_identity(shelf):
    client, add = shelf
    base, directory = add()
    other, _ = add("独立的勘测记录。")
    first = client.get(base).json
    old, days = first["chapters"]
    cached = client.get(base + "/chapter/2")
    assert cached.cache_control.no_cache
    assert first["txt_chapter_rule"] == DEFAULT
    assert client.post(base + "/progress", json={"idx": 2, "chapter_url": days["url"], "pct": 65}).status_code == 200
    state = directory / "_state.json"
    before = state.read_bytes()
    view = preview(client, base)
    assert view["count"] == 3 and [c["line"] for c in view["chapters"]] == [1, 4, 6]
    assert view["chapters"][1]["excerpt"] == "北侧读数。"
    assert state.read_bytes() == before
    assert apply(client, other, view).status_code == 409
    assert apply(client, base, view, DEFAULT).status_code == 409
    assert apply(client, base, view).json == {"ok": True, "count": 3}
    committed = state.read_bytes()
    assert apply(client, base, view).status_code == 200 and state.read_bytes() == committed
    assert client.get(base).json["txt_chapter_rule"] == BY_LOG
    changed = client.get(base + "/chapter/2", headers={"If-None-Match": cached.headers["ETag"]})
    assert changed.status_code == 200 and changed.json["content"].strip() == "北侧读数。"
    assert client.get(base + "/progress").json["needs_selection"]
    assert client.get(base + "/chapter/2", query_string={"chapter_url": days["url"]}).status_code == 409
    export = client.get(base + "/txt")
    assert "记录 B" in export.data.decode("utf-8-sig")
    export.close()
    original = client.get(base + "/original")
    assert original.data == RAW.encode("gb18030")
    original.close()
    assert apply(client, base, preview(client, base, DEFAULT), DEFAULT).status_code == 200
    assert [r["url"] for r in client.get(base).json["chapters"]] == [old["url"], days["url"]]
    assert client.get(base + "/progress").json["pct"] == 65
    assert apply(client, base, view).status_code == 409


def test_cleaned_text_unchanged_boundaries_keeps_cache_and_progress(shelf):
    client, add = shelf
    base, directory = add(RAW.replace("第二章 测量", "记录 A").replace("记录 A\r\n北侧", "现场说明\r\n北侧"))
    old = client.get(base).json["chapters"][0]["url"]
    # Existing single default chapter will split. Keep the old text readable
    # even when someone edits it after preview and before committing.
    view = preview(client, base)
    saved = directory / (cache_key_of(old) + ".cache")
    saved.write_text("勘误后的实测数据。")
    assert apply(client, base, view).status_code == 409
    assert client.get(base + "/chapter/1").json["content"] == "勘误后的实测数据。"
    unchanged = preview(client, base, DEFAULT)
    assert apply(client, base, unchanged, DEFAULT).status_code == 200
    assert saved.read_text() == "勘误后的实测数据。"
    assert client.get(base).json["chapters"][0]["url"] == old


def test_roman_headings_and_ordinary_english_sentences(shelf):
    client, add = shelf
    base, _ = add("CHAPTER I\r\nChapter I discussed yesterday.\r\nChapter IIX\r\nChapter MIXED\r\n"
                  "chapter ii.\r\nSecond entry.\r\nCHAPTER XIV: Field Notes\r\nFinal entry.")
    original = client.get(base).json["chapters"]
    assert [row["name"] for row in original] == ["CHAPTER I", "chapter ii.", "CHAPTER XIV: Field Notes"]
    assert "Chapter MIXED" in client.get(base + "/chapter/1").json["content"]
    snapshot = preview(client, base, DEFAULT)
    assert [c["line"] for c in snapshot["chapters"]] == [1, 5, 7]
    assert apply(client, base, snapshot, DEFAULT).status_code == 200
    assert [r["url"] for r in client.get(base).json["chapters"]] == [r["url"] for r in original]


def test_pre_upgrade_txt_keeps_ordinal_until_explicit_resplit(shelf, monkeypatch):
    from engine import local_books
    client, add = shelf
    with monkeypatch.context() as old_import:
        old_import.setattr(local_books, "_default_heading", local_books._LEGACY_HEADING.fullmatch)
        base, directory = add("CHAPTER I\nA survey.\nCHAPTER II\nRevised map.\nChapter 3\nConclusions.")
    path = directory / "_state.json"
    state = json.loads(path.read_bytes())
    state["local_import"].pop("heading_version")
    path.write_text(json.dumps(state))
    old = client.get(base).json["chapters"]
    assert len(old) == 2 and old[0]["name"] == "正文"
    assert client.post(base + "/progress", json={"idx": 2, "pct": 76, "chapter_url": old[1]["url"]}).json["ok"]
    snapshot = preview(client, base, DEFAULT)
    assert snapshot["count"] == 3 and client.get(base).json["total"] == 2
    assert apply(client, base, snapshot, DEFAULT).status_code == 200
    current = client.get(base).json["chapters"]
    assert old[0]["url"] not in {row["url"] for row in current}
    assert current[2]["url"] == old[1]["url"]
    progress = client.get(base + "/progress").json
    assert (progress["idx"], progress["pct"], progress["needs_selection"]) == (3, 76, False)


def test_unchanged_final_section_moves_with_its_bookmark_and_progress(shelf):
    client, add = shelf
    base, _ = add("第一章 校准\n测站 A\n北岸。\n测站 B\n南岸。\n第二章 复核\n闭合误差合格。")
    url = client.get(base).json["chapters"][-1]["url"]
    anchor = client.get(base + "/text-search", query_string={"q": "闭合误差"}).json["items"][0]
    assert client.post(base + "/bookmarks", json={"anchor": anchor}).json["ok"]
    assert client.post(base + "/progress", json={"idx": 2, "pct": 42, "chapter_url": url}).json["ok"]
    rule = {"kind": "custom", "pattern": "(?:第[一二]章 .+|测站 [AB])"}
    assert apply(client, base, preview(client, base, rule), rule).status_code == 200
    assert client.get(base + "/progress").json["idx"] == 3
    assert client.get(base + "/progress").json["pct"] == 42
    mark, = client.get(base + "/bookmarks").json["items"]
    resolved = client.post(base + "/locations/resolve", json={"anchor": mark, "read": True})
    assert resolved.status_code == 200 and resolved.json["items"][0]["url"] == url


def test_transferred_crlf_caches_can_change_rules_and_resume_original(shelf):
    client, add = shelf
    base, directory = add()
    before = client.get(base).json["chapters"]
    for row in before:
        cache = directory / (cache_key_of(row["url"]) + ".cache")
        cache.write_bytes(cache.read_text(encoding="utf-8").replace("\n", "\r\n").encode())
    assert client.post(base + "/progress", json={"idx": 2, "pct": 81, "chapter_url": before[1]["url"]}).status_code == 200
    assert apply(client, base, preview(client, base)).status_code == 200
    assert apply(client, base, preview(client, base, DEFAULT), DEFAULT).status_code == 200
    assert client.get(base + "/progress").json["chapter_url"] == before[1]["url"]
    assert client.get(base + "/progress").json["pct"] == 81
    assert client.get(base + "/original").data == RAW.encode("gb18030")


def test_concurrent_requests_and_failed_publication_keep_complete_catalog(shelf, monkeypatch):
    import app
    from engine import txt_catalog
    client, add = shelf
    base, directory = add()
    stale = preview(client, base)
    files = {e.name for e in directory.iterdir()}
    with monkeypatch.context() as patch:
        def full(*_):
            raise OSError("full")
        patch.setattr(txt_catalog, "atomic_write", full)
        assert apply(client, base, stale).status_code == 503
    assert {e.name for e in directory.iterdir()} == files
    assert client.get(base).json["total"] == 2
    second_rule = {"kind": "custom", "pattern": "记录 B"}
    second = preview(client, base, second_rule)
    barrier = Barrier(2)
    def commit(args):
        with app.app.test_client() as local:
            barrier.wait()
            return apply(local, base, *args).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(commit, ((stale, BY_LOG), (second, second_rule))))
    assert sorted(statuses) == [200, 409]
    info = client.get(base).json
    for row in info["chapters"]:
        assert client.get(base + "/chapter/" + str(row["index"])).json["content"].strip()
    (directory / "original.txt").write_text("changed")
    assert client.post(base + "/txt-chapters/preview", json={"rule": DEFAULT}).status_code == 409


def test_preview_limit_and_legacy_ordinal(shelf):
    client, add = shelf
    base, directory = add("\n".join(f"记录 {n}\n测量值 {n}" for n in range(105)))
    rule = {"kind": "custom", "pattern": r"记录 \d+"}
    result = preview(client, base, rule)
    assert result["count"] == 105 and len(result["chapters"]) == 100 and result["truncated"]
    (directory.parent.parent / "progress.json").write_text(json.dumps({directory.name: {"idx": 1, "pct": 70}}))
    assert apply(client, base, result, rule).status_code == 200
    assert client.get(base + "/progress").json["needs_selection"]
    shelf_book, = client.get("/api/books").json["books"]
    assert shelf_book["read_idx"] == 0 and shelf_book["read_note"]
    progress = directory.parent.parent / "progress.json"
    old = progress.read_bytes()
    assert client.post(base + "/progress", json={"idx": 1, "pct": 75}).status_code == 409
    assert progress.read_bytes() == old
    assert client.get(base + "/chapter/105").json["content"].strip() == "测量值 104"


def test_large_single_line_custom_and_restore_default(shelf):
    import hashlib
    client, add = shelf
    body = "station " * (1024 * 1024 + 1)
    raw = f"记录 A\n{body}\n记录 B\n短测段。"
    base, directory = add(raw)
    old = client.get(base).json["chapters"][0]["url"]
    rule = {"kind": "custom", "pattern": "记录 [AB]"}
    view = preview(client, base, rule)
    assert view["count"] == 2 and len(view["chapters"][0]["excerpt"]) <= 100
    assert apply(client, base, view, rule).status_code == 200
    info = client.get(base).json
    cache = directory / (cache_key_of(info["chapters"][0]["url"]) + ".cache")
    with cache.open("rb") as source:
        assert hashlib.file_digest(source, "sha256").digest() == hashlib.sha256((body + "\n").encode()).digest()
    assert apply(client, base, preview(client, base, DEFAULT), DEFAULT).status_code == 200
    assert client.get(base).json["chapters"][0]["url"] == old
