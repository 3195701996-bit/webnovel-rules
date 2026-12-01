import io
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest

from engine import opds, source_mgr, source_versions
from engine.crawler import SourceCrawler
from engine.source_rule_editor import ROW_LIMIT

SITE = "https://read.example"
URL = SITE + "/catalog/chapters"
UID = "field-notes"
API = "/api/sources/" + UID
TEXT = "退潮后，勘测队重新测量了石桥下的水深。" * 8


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app

    directory = tmp_path / "sources"
    directory.mkdir()
    rule = {
        "bookSourceName": "河口资料",
        "bookSourceUrl": SITE,
        "uid": UID,
        "enabled": False,
        "searchUrl": "/search?q={{key}}",
        "ruleSearch": {"bookList": "li", "name": "a@text", "bookUrl": "a@href"},
        "ruleContent": {"content": "article@text", "replaceRegex": "记录尾注"},
        "valid": True,
        "valid_tested_at": "old",
    }
    path = directory / "preexisting-name.json"
    path.write_text(json.dumps(rule, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(source_mgr, "SOURCES_DIR", str(directory))
    return app, path


def exercise(app, stage, rules, sample):
    with app.test_client() as client:
        response = client.post(
            API + "/rule-preview",
            json={"stage": stage, "rules": rules, "url": URL, "sample": sample},
        )
    assert response.status_code == 200, response.get_json()
    result = response.json
    return result, {x["field"]: x for x in result["steps"]}


def test_edits_are_staged_and_persist_in_the_existing_source(library):
    app, path = library
    c = app.test_client()
    api = API + "/rule-editor"
    initial = c.get(api).json
    original = path.read_bytes()
    assert (
        initial["name"] == "河口资料"
        and not initial["adapter"]
        and initial["base_url"] == SITE
    )
    sample = '<ul><li>标题</li><li><a href="/b">河道</a></li><li><a href="c">水系</a></li></ul>'
    result, rows = exercise(app, "search", {"bookList": "li!0"}, sample)
    assert result["ok"] and rows["bookList"]["count"] == 2
    assert rows["name"]["values"] == ["河道", "水系"] and rows["bookUrl"]["values"] == [
        SITE + "/b",
        SITE + "/c",
    ]
    failed, rows = exercise(app, "content", {"content": ".absent@text"}, sample)
    assert not failed["ok"] and rows["content"]["error"]
    assert (
        path.read_bytes() == original and not (path.parent / ".rule-history").exists()
    )
    body = {
        "stage": "content",
        "rules": {"content": "section p@text"},
        "revision": initial["revision"],
    }
    saved = c.post(api, json=body)
    assert saved.status_code == 200
    assert c.post(api, json=body).status_code == 409
    installed = source_mgr.get_by_uid(UID)
    assert installed["ruleContent"] == {
        "content": "section p@text",
        "replaceRegex": "记录尾注",
    }
    assert not installed["enabled"] and "valid" not in installed
    assert installed["ruleSearch"] == json.loads(original)["ruleSearch"] and list(
        path.parent.glob("*.json")
    ) == [path]
    crawler = SourceCrawler(installed)
    crawler.fetcher.get = lambda *args, **kwargs: (
        "<header>旁栏</header><section><p>"
        + TEXT[:70]
        + "</p><p>"
        + TEXT[70:]
        + "</p></section>"
    )
    content = crawler.get_content(URL)
    assert content.replace("\n", "").replace(" ", "") == TEXT
    source_versions.rollback_uid(UID, source_versions.available(installed))
    assert (
        source_mgr.get_by_uid(UID)["ruleContent"] == json.loads(original)["ruleContent"]
    )


def test_jsonpath_matches_production_from_search_to_chapter(library):
    app, path = library
    fields = {
        "ruleSearch": {"bookList": "$.works[*]", "name": "$.title", "bookUrl": "$.url"},
        "ruleBookInfo": {"name": "$.title", "tocUrl": "$.catalog"},
        "ruleToc": {
            "chapterList": "$.chapters[*]",
            "chapterName": "$.title",
            "chapterUrl": "$.url",
        },
        "ruleContent": {"content": "$.paragraphs[*]"},
    }
    source = {**json.loads(path.read_bytes()), **fields}
    data = {
        "search": {"works": [{"title": "潮汐资料", "url": "/b"}]},
        "detail": {"title": "潮汐资料", "catalog": "/catalog/chapters"},
        "toc": {"chapters": [{"title": "第一章 桥下", "url": "/c"}]},
        "content": {"paragraphs": [TEXT[:70], TEXT[70:]]},
    }
    path.write_text(json.dumps(source), encoding="utf-8")
    samples = {
        stage: json.dumps(row, ensure_ascii=False) for stage, row in data.items()
    }
    for stage, text in samples.items():
        result, _ = exercise(app, stage, {}, text)
        assert result["ok"], result
    crawler = SourceCrawler(source)
    responses = {
        SITE + "/search?q=river": samples["search"],
        SITE + "/b": samples["detail"],
        URL: samples["toc"],
        SITE + "/c": samples["content"],
    }
    crawler.fetcher.get = lambda url, **kwargs: responses[url]
    found = crawler.search("river")[0]
    book = crawler.get_book(found["book_url"])
    assert found["name"] == book.name == "潮汐资料" and book.toc_url == URL
    chapters = crawler.get_toc(book)
    assert chapters == [{"name": "第一章 桥下", "url": SITE + "/c"}]
    assert crawler.get_content(chapters[0]["url"]).replace("\n", "").strip() == TEXT


def test_sample_fetch_decoding_optional_fields_and_bounded_evidence(
    library, monkeypatch
):
    app, _ = library
    made = []

    @contextmanager
    def resource(url, limit, seconds, *, include_charset):
        made.append(url)
        assert include_charset
        yield (
            url,
            "text/html; charset=gb18030",
            io.BytesIO(f"<article>{TEXT}</article>".encode("gb18030")),
        )

    monkeypatch.setattr(opds, "resource", resource)
    c = app.test_client()
    body = {"stage": "content", "rules": {"nextContentUrl": "a.next@href"}, "url": URL}
    result = c.post(API + "/rule-preview", json=body).json
    assert result["ok"] and result["steps"][0]["values"] == [TEXT]
    assert not result["steps"][1]["count"] and made == [URL]
    rows = (
        "<ul>"
        + "".join(f'<li><a href="/{n}">水位 {n}</a></li>' for n in range(82))
        + "</ul>"
    )
    result, steps = exercise(app, "search", {}, rows)
    assert result["inspected"] == ROW_LIMIT and steps["bookList"]["count"] == 82
    assert len(steps["name"]["values"]) == 4
    assert c.post(
        API + "/rule-preview", json={**body, "url": "http://127.0.0.1/test"}
    ).status_code == 400 and made == [URL]
    assert (
        c.post(
            API + "/rule-preview", json={**body, "sample": "x" * (1024 * 1024 + 1)}
        ).status_code
        == 413
    )


def test_counts_and_reports_the_stage_that_blocked_a_result(library):
    app, _ = library
    result, steps = exercise(
        app, "content", {"content": "p@text"}, "<main><p>入潮</p><p>退潮</p></main>"
    )
    assert result["ok"] and steps["content"]["count"] == 2
    assert steps["content"]["values"] == ["入潮\n退潮"]
    result, steps = exercise(
        app,
        "search",
        {"name": ".title@text"},
        '<ul><li><b class="title">潮位</b></li><li><a href="/other"></a></li></ul>',
    )
    assert steps["name"]["count"] == steps["bookUrl"]["count"] == 1
    assert not result["ok"] and result["matched_rows"] == 0


@pytest.mark.parametrize(
    ("reason", "display"),
    [
        ("域名解析到非公网地址", "DNS"),
        ("书目服务返回 HTTP 404", "HTTP 404"),
    ],
)
def test_failed_fetch_never_changes_source(library, monkeypatch, reason, display):
    app, path = library
    before = path.read_bytes()

    def unavailable(*args, **kwargs):
        raise opds.CatalogUnavailable(reason)

    monkeypatch.setattr(opds, "resource", unavailable)
    response = app.test_client().post(
        API + "/rule-preview", json={"url": URL, "stage": "detail", "rules": {}}
    )
    assert response.status_code == 502 and display in response.json["error"]
    assert path.read_bytes() == before


def test_conflicting_writers_newer_rule_and_adapter_owned_source(library):
    app, path = library
    c = app.test_client()
    route = API + "/rule-editor"
    revision = c.get(route).json["revision"]

    def write(rule):
        with app.test_client() as client:
            return client.post(
                route,
                json={
                    "stage": "content",
                    "rules": {"content": rule},
                    "revision": revision,
                },
            ).status_code

    with ThreadPoolExecutor(2) as workers:
        assert sorted(workers.map(write, ["main@text", "section@text"])) == [200, 409]
    current = json.loads(path.read_bytes())
    path.write_text(
        json.dumps({**current, "bookSourceUrl": "https://www.aozora.gr.jp"})
    )
    adapter = c.get(route).json
    assert adapter["adapter"]
    assert (
        c.post(
            route,
            json={
                "stage": "content",
                "rules": {"content": "a"},
                "revision": adapter["revision"],
            },
        ).status_code
        == 422
    )
    (path.parent / "other.json").write_bytes(path.read_bytes())
    assert c.get(route).status_code == 409


@pytest.mark.parametrize(
    ("rule", "sample", "reason"),
    [
        ("@css:p[", "<p>水位</p>", "CSS"),
        ("@json:$.rows[", '{"rows":[]}', "JSONPath"),
        ("@XPath://p[", "<p>水位</p>", "XPath"),
        ("@regex:(", "<p>水位</p>", "正则"),
    ],
)
def test_field_reports_invalid_selector_type(library, rule, sample, reason):
    app, _ = library
    result, steps = exercise(app, "detail", {"name": rule}, sample)
    assert not result["ok"] and reason in steps["name"]["error"]
    _, steps = exercise(
        app, "detail", {"name": "@XPath:string(//h1)"}, "<main><h1>云图</h1></main>"
    )
    assert steps["name"]["values"] == ["云图"]


def test_storage_error_does_not_publish_partial_edit(library, monkeypatch):
    app, path = library
    c = app.test_client()
    before = path.read_bytes()
    real_write = source_mgr._atomic_write

    def fail_at_install(target, value):
        if str(target) == str(path):
            raise OSError("injected write failure")
        return real_write(target, value)

    monkeypatch.setattr(source_mgr, "_atomic_write", fail_at_install)
    api = API + "/rule-editor"
    reply = c.post(
        api,
        json={
            "stage": "content",
            "rules": {"content": "main@text"},
            "revision": c.get(api).json["revision"],
        },
    )
    assert reply.status_code == 503 and "存储" in reply.json["error"]
    assert path.read_bytes() == before
    assert not source_versions.available(source_mgr.get_by_uid(UID))


def test_saved_rules_win_even_if_an_old_catalog_finishes_last(library, monkeypatch):
    from threading import Event
    from types import SimpleNamespace
    from engine.search_service import enhance_group
    from server import novel_api, state

    app, path = library
    initial = json.loads(path.read_text())
    initial["ruleToc"] = {"chapterList": ".old"}
    path.write_text(json.dumps(initial))
    source_mgr.invalidate_sources_cache()
    entered, release = Event(), Event()
    visits = []

    class Catalog:
        def __init__(self, src):
            self.rule = src["ruleToc"]["chapterList"]

        def get_book(self, url, fast):
            return SimpleNamespace(name="河口资料", last_chapter="")

        def get_toc(self, book):
            visits.append(self.rule)
            if self.rule == ".old":
                entered.set()
                assert release.wait(8)
            names = ["旧目录"] if self.rule == ".old" else ["新一章", "新二章"]
            book.chapters = [{"name": name, "url": URL + "/" + name} for name in names]
            book.chapter_count = len(names)
            book.last_chapter = names[-1]

    monkeypatch.setattr(novel_api, "_safe_target_url", lambda url: url)
    monkeypatch.setattr(state, "SourceCrawler", Catalog)
    monkeypatch.setattr(state, "_toc_cache_save", lambda: None)
    cache = {}
    monkeypatch.setattr(state, "_toc_cache", cache)
    monkeypatch.setattr(novel_api, "_toc_cache", cache)

    def fetch(endpoint):
        with app.test_client() as client:
            response = client.post("/api/" + endpoint, json={"source_uid": UID, "book_url": URL})
            assert response.status_code == 200, response.json
            return response.json

    with ThreadPoolExecutor(1) as pool:
        old = pool.submit(fetch, "search-toc")
        try:
            assert entered.wait(3)
            with app.test_client() as client:
                version = client.get(API + "/rule-editor").json["revision"]
                saved = client.post(API + "/rule-editor", json={
                    "revision": version, "stage": "toc", "rules": {"chapterList": ".new"},
                })
                assert saved.status_code == 200, saved.json
            assert fetch("search-toc-count")["chapter_count"] == 2
        finally:
            release.set()
        assert old.result()["chapters"][0]["name"] == "旧目录"

    latest = fetch("search-toc")
    assert latest["cached"] and [r["name"] for r in latest["chapters"]] == ["新一章", "新二章"]
    edition = {"source_uid": UID, "book_url": URL}
    enhance_group({"sources": [edition]}, cache, 60, srcmap={UID: source_mgr.get_by_uid(UID)})
    assert edition["last_chapter"] == "新二章"
    assert visits == [".old", ".new"]


def test_count_and_full_catalog_share_fetch_after_two_timeouts(monkeypatch):
    from threading import Event
    from types import SimpleNamespace
    from engine.search_service import toc_cache_key
    from server import state

    started, release = Event(), Event()
    visits = []

    class Catalog:
        def __init__(self, source):
            visits.append(source["uid"])

        def get_book(self, url, fast):
            return SimpleNamespace(name="图集", last_chapter="附记")

        def get_toc(self, book):
            started.set()
            assert release.wait(5)
            book.chapters = [{"name": "附记", "url": URL + "/note"}]
            book.chapter_count = 1

    monkeypatch.setattr(state, "SourceCrawler", Catalog)
    monkeypatch.setattr(state, "_toc_fetching", {})
    monkeypatch.setattr(state, "_toc_cache_save", lambda: None)
    monkeypatch.setattr(state, "_toc_cache", {URL: {"name": "来自未知旧书源", "ts": 9999999999}})
    monkeypatch.setattr(state, "_TOC_FETCH_DEADLINE", 0.05)
    a = {"uid": "first", "bookSourceUrl": SITE}
    b = dict(a, uid="second")
    try:
        assert state._toc_fetch_bounded(a, URL) == (None, False)
        assert started.wait(2)
        assert state._toc_fetch_bounded(a, URL, count_only=True) == (None, False)
        future = state._toc_fetching[toc_cache_key(a, URL)]
    finally:
        release.set()
    assert future.result(3)["chapter_count"] == 1
    monkeypatch.setattr(state, "_TOC_FETCH_DEADLINE", 3)
    assert state._toc_fetch_bounded(a, URL)[1]
    assert state._toc_fetch_bounded(b, URL)[1] is False
    assert visits == ["first", "second"]
