"""Exercise reader-owned catalog inputs at their on-disk and API boundaries."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from engine.app_utils import InvalidProgressStore, book_key_of, cache_key_of
from server import manga_api, novel_api, reading_status, shelf_catalog, shelves, state


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app

    paths = {
        "DATA_DIR": tmp_path,
        "BOOKS_DIR": tmp_path / "books",
        "BOOK_PROGRESS_FILE": tmp_path / "book_progress.json",
        "MANGA_LIBRARY_FILE": tmp_path / "manga/_library.json",
        "MANGA_HISTORY_FILE": tmp_path / "manga/_history.json",
        "MANGA_FAV_FILE": tmp_path / "manga/_favorites.json",
        "MANGA_CACHE_DIR": tmp_path / "manga/_cache",
        "MANGA_DOWNLOADS_DIR": tmp_path / "manga/downloads",
    }
    for module in (state, novel_api, manga_api):
        for name, path in paths.items():
            if hasattr(module, name):
                monkeypatch.setattr(module, name, str(path))
    return app.app.test_client()


def identity(ref):
    return shelves._entry(ref)[0]


def group(*items, **flags):
    entries = {identity(item): dict(item, added=i + 1) for i, item in enumerate(items)}
    return dict(name="自选", revision=len(entries), entries=entries, **flags)


def test_manual_hidden_and_derived_groups(client):
    later = {
        "kind": "novel",
        "source": "journal",
        "url": "https://example.org/vol/1",
        "title": "港务纪事",
        "author": "林知",
        "tags": ["航运", "口述史"],
    }
    another = dict(later, source="archive")
    private = {"kind": "manga", "source": "other", "key": "7", "title": "未公开的标题"}
    personal = dict(later, source="private")
    groups = {
        "later": group(later),
        "visible": group(another),
        "hidden": group(private, personal, hidden=True),
        "computed": group(rule={"kind": "novel", "status": "", "q": ""}),
    }
    # Even when independently owned, a hidden membership contributes no private metadata.
    write(manga_api.MANGA_FAV_FILE, {"other:7": {"title": "独立收藏", "ts": 3}})
    result = shelf_catalog.catalog_entries(groups)
    assert set(result) == {identity(later), identity(another), identity(private)}
    assert result[identity(later)] == dict(
        later, key=book_key_of(later["source"], later["url"]), cached=False, status="unstarted", content_topics=[]
    )
    assert result[identity(private)]["title"] == "独立收藏"
    assert all(ident == identity(row) for ident, row in result.items())
    groups["later"]["hidden"] = True
    assert identity(later) not in shelf_catalog.catalog_entries(groups)


def test_manga_library_favorites_downloads_history_and_detail_caches(client):
    def ref(source, key):
        return {"kind": "manga", "source": source, "key": key}

    copy = ref("copymanga", "port")
    remote = ref("copymanga_web", "remote")
    other = ref("other", "port")
    cbz = ref("local_cbz", "local-edition")
    history_only = ref("journal", "old")
    write(
        manga_api.MANGA_LIBRARY_FILE,
        [
            {
                "source": "copymanga_web",
                "comic_id": "port",
                "title": "港志",
                "chapters": 1,
                "images": 4,
                "status": "done",
            },
            {"source": "other", "comic_id": "empty", "status": "stopped", "chapters": 0, "images": 0},
            {"source": "jm", "comic_id": 817, "title": "船运图", "chapters": 2, "images": 6},
        ],
    )
    write(
        manga_api.MANGA_FAV_FILE,
        {
            "copymanga:port": {"title": "港志", "transport_source": "copymanga"},
            "other:port": {"title": "港志", "ts": 12},
            "copymanga:remote": {"title": "外港", "transport_source": "copymanga_web"},
            "jm:JM817": {"title": "船运图"},
        },
    )
    write(
        manga_api.MANGA_HISTORY_FILE,
        {
            "copymanga_web:port": {"idx": 0, "chapter_id": "c1", "read_chapter_ids": ["c1"], "ts": 8},
            "journal:old": {"idx": 0, "pos": "1/10", "title": "航路", "ts": 1},
        },
    )
    write(
        reading_status.path(),
        {identity(copy): dict(copy, title="港志", status="paused", revision=1, updated=15)},
    )
    cache = Path(manga_api.MANGA_CACHE_DIR)
    write(
        cache / "copymanga/port/_info_full.json",
        {"ts": 3, "data": {"author": "林知", "tags": ["地理", "航运"], "recommend": [{"id": "suggested"}]}},
    )
    write(cache / "copymanga/remote/_info.json", {"author": "胡舟", "tags": "海运、历史"})
    write(cache / "other/cache-only/_info_full.json", {"data": {"title": "搜索缓存"}})
    write(
        Path(manga_api.MANGA_DOWNLOADS_DIR) / "local_cbz/local-edition/_info.json",
        {
            "title": "海图",
            "author": "高原",
            "tags": ["航运"],
            "chapters": [{"id": "c", "download_page_count": 3}],
        },
    )
    result = shelf_catalog.catalog_entries({})
    assert set(result) == {identity(r) for r in (copy, remote, other, cbz, history_only, ref("jm", "817"))}
    assert result[identity(copy)] == {
        "kind": "manga",
        "source": "copymanga_web",
        "key": "port",
        "local": True,
        "status": "paused",
        "title": "港志",
        "author": "林知",
        "tags": ["地理", "航运"],
        "content_topics": [],
    }
    assert result[identity(remote)] == dict(
        remote, local=False, title="外港", author="胡舟", tags=["海运", "历史"], status="unstarted", content_topics=[]
    )
    assert result[identity(other)]["status"] == "unstarted" and not result[identity(other)]["local"]
    assert result[identity(history_only)]["status"] == "reading"
    assert result[identity(cbz)] == dict(
        cbz, local=True, title="海图", author="高原", tags=["航运"], status="unstarted", content_topics=[]
    )
    assert all(ident == identity(row) for ident, row in result.items())


def test_novel_routes_old_import_progress_and_metadata_refresh(client):
    books = Path(state.BOOKS_DIR)
    remote = {"kind": "novel", "source": "journal", "url": "https://example.org/book"}
    key = book_key_of(remote["source"], remote["url"])
    toc = write(
        books / key / "_state.json",
        {
            "book": {
                "name": "初版",
                "author": "林知",
                "kind": "随笔、历史",
                "source_uid": remote["source"],
                "book_url": remote["url"],
            },
            "chapters": [{"name": "启航", "url": "https://example.org/ch/1"}],
        },
    )
    later = {"later": group(dict(remote, title="初版"))}
    imported = client.post(
        "/api/books/import?filename=旧港.txt", data="第一章 抵港\n船到港了。".encode()
    ).json["key"]
    # Old local books without a remote book URL, including index-only chapters,
    # still have an ordinary local detail page and can open by chapter ordinal.
    old_path = books / imported / "_state.json"
    old = json.loads(old_path.read_bytes())
    old["book"].pop("book_url")
    chapter_url = old["chapters"][0].pop("url")
    (old_path.parent / (cache_key_of(chapter_url) + ".cache")).rename(old_path.parent / ".cache")
    write(old_path, old)
    write(
        novel_api.BOOK_PROGRESS_FILE,
        {
            key: {"idx": "1", "name": "启航", "pct": 15},
            "gone": {"idx": 4, "name": "章节标题", "ts": 10},
            "zero": {"idx": 0},
            "bool": {"idx": True},
        },
    )
    result = shelf_catalog.catalog_entries(later)
    assert len(result) == 3
    work = result[identity(remote)]
    assert work == dict(
        remote, key=key, title="初版", author="林知", tags=["随笔", "历史"], cached=True, status="reading", content_topics=[]
    )
    local = result[identity({"kind": "novel", "key": imported})]
    assert local["cached"] and "url" not in local and local["title"] == "旧港"
    assert client.get(f"/api/books/{imported}").json["chapters"][0]["url"] == ""
    chapter = client.get(f"/api/books/{imported}/chapter/1").json
    assert chapter["downloaded"] and "船到港了" in chapter["content"]
    assert result[identity({"kind": "novel", "key": "gone"})] == {
        "kind": "novel",
        "key": "gone",
        "cached": False,
        "title": "gone",
        "author": "",
        "tags": [],
        "content_topics": [],
        "status": "reading",
    }
    write(
        toc.with_name("_metadata.json"),
        {"version": 1, "book_url": remote["url"], "metadata": {"name": "修订版", "author": "林舟"}},
    )
    assert shelf_catalog.catalog_entries(later)[identity(remote)]["title"] == "修订版"
    toc.write_bytes(b"truncated")
    fallback = shelf_catalog.catalog_entries(later)[identity(remote)]
    assert fallback["url"] == remote["url"] and not fallback["cached"] and fallback["title"] == "初版"
    assert toc.read_bytes() == b"truncated"


def test_api_saved_metadata_and_damaged_local_novel_use_online_fallback(client):
    work = {
        "kind": "novel",
        "source": "journal",
        "url": "https://example.org/depot",
        "title": "海港 调查",
        "author": "叶安",
        "tags": ["其他", "工业"],
    }
    add = client.post("/api/shelves", json={"op": "add", "id": "later", "item": work})
    assert add.json["ok"]
    key = book_key_of(work["source"], work["url"])
    write(Path(state.BOOKS_DIR) / key / "_state.json", {"book": {}, "chapters": 4})
    response = client.get(
        "/api/shelves/search",
        query_string={"q": '"海港 调查" author:叶安 tag:其他 -增刊', "kind": "novel", "status": "unstarted"},
    )
    assert response.status_code == 200
    assert response.json == {
        "entries": [dict(work, key=key, cached=False, status="unstarted", content_topics=[])],
        "total": 1,
        "offset": 0,
        "page": 1,
        "pages": 1,
    }


def test_web_search_opens_legacy_local_or_saved_online_route_and_labels_missing_book(client, reader_browser):
    books = Path(state.BOOKS_DIR)
    write(books / "old" / "_state.json", {"book": {"name": "河运志"}, "chapters": [{"name": "序"}]})
    write(novel_api.BOOK_PROGRESS_FILE, {"gone": {"idx": 2, "name": "旧章节名", "ts": 1}})
    work = {"kind": "novel", "title": "旧港志", "source": "journal", "url": "https://example.org/port"}
    assert client.post("/api/shelves", json={"op": "add", "id": "later", "item": work}).json["ok"]
    key = book_key_of(work["source"], work["url"])
    write(books / key / "_state.json", ["broken"])
    base, page = reader_browser
    page.goto(base + "/shelves?view=search")
    local = page.get_by_role("link", name="河运志", exact=True)
    online = page.get_by_role("link", name="旧港志", exact=True)
    assert parse_qs(urlsplit(local.get_attribute("href")).query)["key"] == ["old"]
    query = parse_qs(urlsplit(online.get_attribute("href")).query)
    assert (query["source_uid"], query["book_url"]) == (["journal"], [work["url"]])
    assert "key" not in query
    page.get_by_text("gone（本地文件已移除）", exact=True).wait_for()
    assert page.get_by_role("link", name="gone").count() == 0


def test_bad_local_catalogs_do_not_hide_other_works(client, tmp_path):
    books = Path(state.BOOKS_DIR)
    for key, contents in {
        "broken": ["wrong root"],
        "chapter": {"book": {}, "chapters": [None]},
        "empty": {"book": {"name": "下载中断"}, "chapters": []},
    }.items():
        write(books / key / "_state.json", contents)
    (books / "file").write_bytes(b"not a directory")
    external = write(
        tmp_path / "external/_state.json", {"book": {"name": "旁本"}, "chapters": [{"name": "序"}]}
    )
    (books / "linked").symlink_to(external.parent, target_is_directory=True)
    write(Path(manga_api.MANGA_DOWNLOADS_DIR) / "other/broken/_info.json", None)
    cache = Path(manga_api.MANGA_CACHE_DIR) / "other/known"
    cache.parent.mkdir(parents=True)
    cache.write_bytes(b"was a directory")
    write(manga_api.MANGA_FAV_FILE, {"other:known": {"title": "港口记录"}})
    work = {"kind": "novel", "key": "chapter", "title": "保留的进度"}
    write(reading_status.path(), {identity(work): dict(work, revision=1, updated=7, status="dropped")})
    rows = shelf_catalog.catalog_entries({})
    assert len(rows) == 2
    assert rows[identity(work)] == dict(work, author="", tags=[], status="dropped", cached=False, content_topics=[])
    assert rows[identity({"kind": "manga", "source": "other", "key": "known"})]["title"] == "港口记录"


@pytest.mark.parametrize(
    "filename,error", [("_library.json", shelves.ShelfError), ("_favorites.json", InvalidProgressStore)]
)
def test_unreadable_membership_store_is_reported_and_preserved(client, tmp_path, filename, error):
    path = write(tmp_path / "manga" / filename, {})
    path.write_bytes(b"[")
    with pytest.raises(error):
        shelf_catalog.catalog_entries({})
    assert path.read_bytes() == b"["


def test_large_history_and_local_tocs_are_projected_once_until_changed(client, monkeypatch):
    calls = []
    original = state.load_book_state

    def count(path):
        calls.append(path)
        return original(path)

    monkeypatch.setattr(state, "load_book_state", count)
    indexes = []
    make_index = manga_api._manga_identity_index

    def index(mapping):
        indexes.append(len(mapping))
        return make_index(mapping)

    monkeypatch.setattr(manga_api, "_manga_identity_index", index)
    history = {
        f"journal:{i}": {"idx": 0, "title": f"记录 {i}", "read_chapter_ids": ["c"] * 30} for i in range(1000)
    }
    write(manga_api.MANGA_HISTORY_FILE, history)
    for i in range(48):  # Exceeds the full novel-state cache.
        write(
            Path(state.BOOKS_DIR) / str(i) / "_state.json",
            {"book": {"name": f"航记 {i}"}, "chapters": [{"name": "序", "url": "ch1"}]},
        )
    first = shelf_catalog.catalog_entries({})
    assert len(first) == 1048
    assert shelf_catalog.catalog_entries({}) == first
    assert len(calls) == 48 and indexes == [1000]
    del history["journal:0"]
    write(manga_api.MANGA_HISTORY_FILE, history)
    assert len(shelf_catalog.catalog_entries({})) == 1047
    assert indexes == [1000, 999]


def test_reclassified_local_edition_leaves_rule_even_with_old_saved_tags(client):
    source, url = "journal", "https://example.org/harbour"
    key = book_key_of(source, url)
    old = {"kind": "novel", "title": "航运志", "source": source, "url": url, "tags": ["地理"]}
    assert client.post("/api/shelves", json=dict(op="add", id="later", item=old)).json["ok"]
    result = client.post("/api/shelves", json=dict(op="create", name="地理", rule={"q": "tag:地理"}))
    path = "/api/shelves/" + result.json["id"]
    assert client.get(path).json["total"] == 1
    state_path = Path(state.BOOKS_DIR) / key / "_state.json"
    metadata = {"book": {"name": "航运志", "source_uid": source, "book_url": url, "tags": ["经济"]},
                "chapters": [{"url": "chapter-1"}]}
    write(state_path, metadata)
    assert client.get(path).json["total"] == 0
    row, = client.get("/api/shelves/search?q=tag:经济").json["entries"]
    assert row["tags"] == ["经济"]
    metadata["book"]["tags"] = []
    write(state_path, metadata)
    assert client.get(path).json["total"] == 0
    assert client.get("/api/shelves/search?q=tag:经济").json["total"] == 0


def test_shelf_search_projects_only_persisted_subjects_of_each_import(client, monkeypatch):
    from test_content_evidence_imports import edition

    from engine import epub_import

    keys = []
    for topic in ("港务调度", "工程会计", "轮班考核"):
        result = client.post("/api/books/import?filename=工程交接.epub", data=edition(f"<d:subject>{topic}</d:subject>"))
        assert result.status_code == 201
        keys.append(result.json["key"])
    legacy = Path(state.BOOKS_DIR, keys[2], "_state.json")
    old = json.loads(legacy.read_bytes())
    del old["book"]["content_topics"]
    old["book"]["tags"] = ["部门私人标签"]
    write(legacy, old)
    # A copied manifest lives under the wrong import identity.
    copied_key = "local_" + "0" * 64
    write(legacy.parent.parent / copied_key / "_state.json", json.loads(
        (legacy.parent.parent / keys[0] / "_state.json").read_bytes()))

    def forbid_archive(*args, **kwargs):
        pytest.fail("shelf search attempted to open or hash a legacy EPUB")

    with monkeypatch.context() as checks:
        checks.setattr(epub_import, "_verified_archive", forbid_archive)
        for _ in range(2):
            result = client.get("/api/shelves/search", query_string={"q": "港口注册工程师"})
            assert result.status_code == 200
            rows = {row["key"]: row for row in result.json["entries"]}
            assert set(rows) == {*keys, copied_key}
            assert rows[keys[0]]["content_topics"] == [{"origin": "publisher", "topic": "港务调度"}]
            assert rows[keys[1]]["content_topics"] == [{"origin": "publisher", "topic": "工程会计"}]
            assert rows[keys[2]]["content_topics"] == rows[copied_key]["content_topics"] == []
            assert rows[keys[2]]["tags"] == ["部门私人标签"]
    # Opening the selected legacy detail can still recover the subject from its verified original.
    assert client.get("/api/books/" + keys[2]).json["content_topics"] == [{"origin": "publisher", "topic": "轮班考核"}]


def test_shelf_search_preserves_online_novel_edition_and_ignores_saved_display_tags(client):
    url = "https://archive.example/survey"
    source_topic = [{"origin": "source", "topic": "水文测量"}]
    for source, topics in (("survey", source_topic), ("register", [])):
        key = book_key_of(source, url)
        book = {"source_uid": source, "book_url": url, "name": "潮位交接簿", "tags": ["班组待办"],
                "content_topics": topics}
        write(Path(state.BOOKS_DIR, key, "_state.json"), {"book": book, "chapters": [{"url": "shift-1"}]})
    manual = {"kind": "novel", "source": "private", "url": url, "title": "潮位交接簿", "tags": ["班组待办"],
              "content_topics": [{"origin": "publisher", "topic": "伪造的书架分类"}]}
    write(shelves._path(), {"version": 1, "groups": {"later": group(manual)}})
    rows = client.get("/api/shelves/search", query_string={"q": "tag:班组待办"}).json["entries"]
    assert {r["source"]: r["content_topics"] for r in rows} == {
        "survey": source_topic, "register": [], "private": []}
    assert {r["url"] for r in rows} == {url}


def test_manga_manifest_evidence_survives_personal_tag_edits_and_respects_edition(client):
    origin = [{"origin": "community", "topic": "职场纪实"}]
    personal = {"origin": "personal", "topic": "我的记录"}
    library = [{"source": "mangadex", "comic_id": key, "title": "港务测绘图志", "tags": ["待编目"],
                "chapters": 1, "content_topics": [{"origin": "publisher", "topic": "书架录入"}]}
               for key in ("first", "second", "third")]
    write(manga_api.MANGA_LIBRARY_FILE, library)
    cache = Path(manga_api.MANGA_CACHE_DIR, "mangadex")
    for key in ("first", "second", "third"):
        write(cache / key / "_info_full.json", {"data": {"source": "mangadex", "id": key,
              "title": "港务测绘图志", "content_topics": [*origin, personal]}})
    # Even a same-title cache file with a conflicting embedded source/id cannot describe this edition.
    write(cache / "third" / "_info_full.json", {"data": {"source": "mangadex", "id": "first",
          "title": "港务测绘图志", "content_topics": origin}})
    local = Path(manga_api.MANGA_DOWNLOADS_DIR, "mangadex/second/_info.json")
    write(local, {"title": "港务测绘图志", "chapters": [{"id": "shift"}], "content_topics": []})
    for tag in ("待编目", "部门私人标签"):
        for item in library:
            item["tags"] = [tag]
        write(manga_api.MANGA_LIBRARY_FILE, library)
        result = client.get("/api/shelves/search", query_string={"q": "tag:" + tag})
        assert result.status_code == 200
        rows = result.json["entries"]
        assert {r["key"]: r["content_topics"] for r in rows} == {"first": origin, "second": [], "third": []}
        assert all(r["tags"] == [tag] for r in rows)
    first = identity({"kind": "manga", "source": "mangadex", "key": "first"})
    shelf_catalog.catalog_entries({})[first]["content_topics"][0]["topic"] = "客户端展示标签"
    assert shelf_catalog.catalog_entries({})[first]["content_topics"] == origin


def test_shelf_search_cbz_keeps_archive_source_and_requires_membership(client):
    from io import BytesIO

    from test_cbz_import import archive, png

    from engine.manga.local_cbz import prepare_archive, publish_archive

    raw = archive([("ComicInfo.xml", "<ComicInfo><Title>港区测绘师日志</Title><Genre>测绘</Genre></ComicInfo>"),
                   ("page.png", png("gray"))])
    with prepare_archive(manga_api.MANGA_DOWNLOADS_DIR, "测绘师.cbz", BytesIO(raw)) as (stage, dest, info):
        publish_archive(stage, dest)
    topic = {"origin": "source", "topic": "测绘"}
    write(Path(manga_api.MANGA_DOWNLOADS_DIR, "archive/only-metadata/_info.json"), {"content_topics": [topic]})
    write(Path(manga_api.MANGA_CACHE_DIR, "archive/only-cache/_info_full.json"),
          {"data": {"title": "港区测绘师日志", "content_topics": [topic]}})
    rows = client.get("/api/shelves/search", query_string={"kind": "manga"}).json["entries"]
    row, = rows
    assert (row["source"], row["key"], row["content_topics"]) == ("local_cbz", info["comic_id"], [topic])
    assert client.put("/api/content-advisories/preferences", json={"topics": ["测绘"]}).status_code == 200
    work = {"kind": row["kind"], "source": row["source"], "id": row["key"], "evidence": row["content_topics"]}
    result, = client.post("/api/content-advisories/evaluate", json={"works": [work]}).json["results"]
    assert result["status"] == "matched" and result["matches"] == [{"origins": ["source"], "topic": "测绘"}]
