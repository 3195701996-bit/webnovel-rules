import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from novel_detail_web_actions import open_novel_tools

from engine.app_utils import book_key_of

API = "/api/reading-status"


@pytest.fixture
def library(tmp_path, monkeypatch):
    import app
    from server import manga_api, novel_api, state

    paths = {
        "DATA_DIR": tmp_path,
        "BOOKS_DIR": tmp_path / "books",
        "BOOK_PROGRESS_FILE": tmp_path / "book_progress.json",
        "MANGA_HISTORY_FILE": tmp_path / "manga" / "_history.json",
        "MANGA_FAV_FILE": tmp_path / "manga" / "_favorites.json",
    }
    for module in (state, manga_api, novel_api):
        for key, value in paths.items():
            if hasattr(module, key):
                monkeypatch.setattr(module, key, str(value))
    return app.app.test_client()


def set_state(client, work, status, revision):
    return client.post(API, json={"item": work, "status": status, "revision": revision})


def test_pause_reread_and_resume_with_distinct_editions(library, tmp_path):
    comic = {
        "kind": "manga",
        "source": "copymanga",
        "key": "same",
        "title": "夜航",
        "local": True,
    }
    alias = dict(comic, source="copymanga_web")
    other = dict(comic, source="other")
    path = tmp_path / "manga"
    path.mkdir()
    history = path / "_history.json"
    hist = {
        s + ":same": {
            "idx": 3,
            "title": "夜航",
            "chapter_id": "c3",
            "read_chapter_ids": ["c1", "c3"],
            "ts": 3,
            "pos": "p2",
        }
        for s in ("copymanga", "other")
    }
    history.write_text(json.dumps(hist))
    before = history.read_bytes()
    fav = path / "_favorites.json"
    fav.write_text(json.dumps({"copymanga:same": {"title": "夜航", "unread": 6}}))
    cache = path / "downloads" / "copymanga" / "same" / "c3" / "001.jpg"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"offline page")
    snapshots = {p: p.read_bytes() for p in (fav, cache)}
    assert library.get(API).json["total"] == 2
    assert library.get(API, query_string=dict(alias, local="1")).json == {
        "status": "reading",
        "revision": 0,
    }
    assert set_state(library, comic, "paused", 0).json["revision"] == 1
    assert set_state(library, alias, "dropped", 0).status_code == 409
    assert history.read_bytes() == before
    assert library.get(API).json["entries"][0]["source"] == "other"
    assert library.get(API, query_string={"status": "paused", "q": "航"}).json[
        "entries"
    ][0]["local"]
    assert library.post(
        "/api/manga/history",
        json={
            "source": "copymanga_web",
            "comic_id": "same",
            "title": "夜航",
            "idx": 0,
            "chapter_id": "c1",
            "pos": "1/9",
        },
    ).json["ok"]
    after = history.read_bytes()
    actual = library.get(
        "/api/manga/history", query_string={"source": "copymanga", "comic_id": "same"}
    ).json["history"][0]
    assert actual["chapter_id"] == "c1" and set(actual["read_chapter_ids"]) == {
        "c1",
        "c3",
    }
    assert library.get(API, query_string=alias).json["status"] == "paused"
    assert set_state(library, alias, "dropped", 1).json["revision"] == 2
    assert library.get(API + "?status=paused").json["total"] == 0
    assert library.get(API + "?status=dropped").json["total"] == 1
    assert set_state(library, alias, "reading", 2).json["revision"] == 3
    assert library.get(API).json["total"] == 2
    assert library.get(API, query_string=other).json["revision"] == 0
    assert history.read_bytes() == after and all(
        p.read_bytes() == b for p, b in snapshots.items()
    )


def test_novel_identity_progress_and_offline_reference(library, tmp_path):
    work = {
        "kind": "novel",
        "source": "aaa",
        "url": "https://example.org/1",
        "title": "同名",
    }
    key = book_key_of(work["source"], work["url"])
    folder = tmp_path / "books" / key
    folder.mkdir(parents=True)
    state = folder / "_state.json"
    state.write_text(json.dumps({"book": {"name": "同名"}, "chapters": []}))
    progress = tmp_path / "book_progress.json"
    progress.write_text(json.dumps({key: {"idx": 12, "pct": 38, "ts": 1}}))
    before = progress.read_bytes()
    local = {"kind": "novel", "key": key, "title": "同名"}
    assert library.get(API, query_string={"q": "同名"}).json["entries"][0]["cached"]
    assert set_state(library, work, "paused", 0).json["revision"] == 1
    other = dict(work, source="bbb")
    assert library.get(API, query_string=other).json["status"] == "untracked"
    assert set_state(library, local, "dropped", 1).json["revision"] == 2
    state.unlink()
    row = library.get(API + "?status=dropped").json["entries"][0]
    assert row["url"] == work["url"] and not row["cached"]
    assert set_state(library, dict(work, key="other"), "reading", 2).status_code == 400
    assert progress.read_bytes() == before


def test_concurrency_corruption_and_pagination(library, tmp_path):
    import app

    def save(i):
        with app.app.test_client() as client:
            return set_state(
                client,
                {"kind": "novel", "key": str(i), "title": f"书{i:02}"},
                "paused",
                0,
            ).status_code

    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(save, range(45))) == {200}

    def race(status):
        with app.app.test_client() as client:
            return set_state(
                client, {"kind": "novel", "key": "0", "title": "书00"}, status, 1
            ).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(race, ("reading", "dropped"))) == [200, 409]
    assert library.get(API + "?status=paused").json["total"] == 44
    assert len(library.get(API + "?status=paused&page=9").json["entries"]) == 4
    assert library.get(API + "?status=paused&q=书12").json["total"] == 1
    path = tmp_path / "reading_status.json"
    path.write_bytes(b"broken")
    assert library.get(API).status_code == 409
    assert (
        set_state(
            library, {"kind": "novel", "key": "1", "title": "甲"}, "paused", 0
        ).status_code
        == 409
    )
    assert path.read_bytes() == b"broken"


def test_chrome_pause_find_open_and_resume(library, reader_browser):
    from playwright.sync_api import expect

    base, page = reader_browser
    raw = "第一章 起\n河水向西。\n第二章 承\n鸟儿向东。".encode()
    key = library.post("/api/books/import?filename=航行.txt", data=raw).json["key"]
    assert library.post(f"/api/books/{key}/progress", json={"idx": 2, "pct": 62}).json[
        "ok"
    ]
    page.goto(base + "/library")
    page.get_by_role("link", name="阅读状态", exact=True).click()
    page.get_by_role("link", name="航行", exact=True).click()
    open_novel_tools(page)
    page.get_by_role("link", name="阅读状态", exact=True).click()
    expect(page.get_by_role("status")).to_have_text("当前状态 · 在读")
    page.get_by_role("button", name="暂停", exact=True).click()
    expect(page.get_by_role("status")).to_have_text("当前状态 · 暂停")
    page.goto(base + "/reading-status")
    expect(page.get_by_role("status")).to_have_text("没有符合条件的作品")
    page.get_by_role("button", name="暂停", exact=True).click()
    page.get_by_role("searchbox").fill("航")
    page.get_by_role("link", name="航行", exact=True).click()
    expect(page.locator("#title")).to_have_text("航行")
    page.go_back()
    page.get_by_role("button", name="更改《航行》的阅读状态").click()
    page.get_by_role("button", name="弃读", exact=True).click()
    expect(page.get_by_role("status")).to_have_text("当前状态 · 弃读")
    page.get_by_role("link", name="← 返回").click()
    expect(page.get_by_role("status")).to_have_text("没有符合条件的作品")
    page.get_by_role("button", name="弃读", exact=True).click()
    page.get_by_role("button", name="更改《航行》的阅读状态").click()
    page.get_by_role("button", name="在读", exact=True).click()
    expect(page.get_by_role("status")).to_have_text("当前状态 · 在读")
    page.goto(base + "/reading-status")
    expect(page.get_by_role("link", name="航行", exact=True)).to_be_visible()
    assert library.get(f"/api/books/{key}/progress").json["pct"] == 62
    assert library.get(f"/api/books/{key}/original").data == raw


def test_title_search_reuses_catalog_titles_and_picks_up_renames(
    library, tmp_path, monkeypatch
):
    from server import state

    calls = []
    original = state.load_book_state

    def counted(path):
        calls.append(path)
        return original(path)

    monkeypatch.setattr(state, "load_book_state", counted)
    progress = {}
    for i in range(60):
        key = f"edition{i}"
        folder = tmp_path / "books" / key
        folder.mkdir(parents=True)
        name = f"长篇{i}"
        (folder / "_state.json").write_text(
            json.dumps(
                {"book": {"name": name, "book_url": key}, "chapters": [{}] * 2000}
            )
        )
        progress[key] = {"idx": 1, "ts": i}
    (tmp_path / "book_progress.json").write_text(json.dumps(progress))
    assert library.get(API).json["total"] == len(calls) == 60
    assert library.get(API + "?q=长篇&page=2").json["page"] == 2 and len(calls) == 60
    (tmp_path / "books/edition21/_metadata.json").write_text(
        json.dumps(
            {"version": 1, "book_url": "edition21", "metadata": {"name": "新书名"}}
        )
    )
    assert library.get(API + "?q=新书名").json["entries"][0]["key"] == "edition21"
    assert len(calls) == 61
