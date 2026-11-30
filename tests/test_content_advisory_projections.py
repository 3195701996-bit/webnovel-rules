"""Exercise the production projections which carry topic evidence to the two clients."""
from types import SimpleNamespace

from engine.manga import mangadex
from server import manga_api, state


def test_manga_search_and_category_preserve_same_title_edition_evidence(monkeypatch):
    from app import app

    payload = {"data": [
        {"id": "survey-bw", "attributes": {"title": {"en": "Survey"}, "tags": [
            {"attributes": {"name": {"en": "Historical"}, "group": "genre"}}]}},
        {"id": "survey-color", "attributes": {"title": {"en": "Survey"}, "tags": []}}], "total": 2}
    monkeypatch.setattr(mangadex, "_get", lambda *_args, **_kwargs: payload)
    adapter = mangadex.MangaDex()
    source, rows, error = manga_api._manga_search_one(adapter, "Survey", 1, "")
    groups = manga_api._manga_rows_to_groups(rows)
    assert not error and source == "mangadex"
    assert [g["sources"][0]["id"] for g in groups] == ["survey-bw", "survey-color"]
    expected = [[{"origin": "community", "topic": "Historical"}], []]
    assert [g["sources"][0]["content_topics"] for g in groups] == expected
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _: adapter)
    with app.test_request_context():
        response = manga_api._browse_manga_response(source, adapter.categories()[0]["key"], 1, {})
    assert [r["content_topics"] for r in response.json["results"]] == expected


def test_novel_merge_keeps_topics_on_editions_and_fast_detail_exposes_classifications(monkeypatch):
    from app import app
    from server import novel_api

    topics = [{"origin": "source", "topic": "海洋调查"}]
    url = "https://archive.example/report"
    rows = [{"name": "勘测日志", "author": "记录员", "source_uid": "first", "book_url": url, "content_topics": topics},
            {"name": "勘测日志", "author": "记录员", "source_uid": "second", "book_url": url, "content_topics": []}]
    groups = state._build_groups(rows, "勘测日志", "all", "")
    assert len(groups) == 1 and "content_topics" not in groups[0]
    assert {r["source_uid"]: r["content_topics"] for r in groups[0]["sources"]} == {"first": topics, "second": []}
    monkeypatch.setattr(novel_api, "get_by_uid", lambda _: {"uid":"first"})
    source_book = SimpleNamespace(name="勘测日志", author="记录员", cover="", intro="", last_chapter="",
                                  word_count="", update_time="", content_topics=topics)
    monkeypatch.setattr(novel_api, "SourceCrawler", lambda _: SimpleNamespace(get_book=lambda *_a, **_kw: source_book))
    res = app.test_client().post("/api/search-detail", json={"source_uid":"first", "book_url":url})
    assert res.status_code == 200 and res.json["content_topics"] == topics


def test_explore_uses_classification_inside_each_result_not_page_heading(monkeypatch):
    from engine import explore

    html = """<h1>工程</h1><div class="record"><a href="/a">记录甲</a>
        <span class="category">测绘</span><span class="category">桥梁</span></div>
        <div class="record"><a href="/b">测绘</a></div>"""
    monkeypatch.setattr("engine.source_mgr._search_one", lambda *_a, **_kw: (html, ""))
    src = {"uid":"records", "bookSourceUrl":"https://archive.example", "ruleExplore": {
        "bookList":"div.record", "bookUrl":"a@href", "name":"a@text", "kind":".category@text"}}
    rows = explore.explore(src, "/index")
    assert [row["content_topics"] for row in rows] == [
        [{"origin":"source","topic":"测绘"}, {"origin":"source","topic":"桥梁"}], []]


def test_legacy_download_recovers_verified_edition_identity(tmp_path, monkeypatch):
    import json
    from app import app
    from engine.app_utils import book_key_of
    from server import novel_api

    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path))
    client = app.test_client()
    url = "https://archive.example/reports/11"
    source = "regional_survey"
    for key, expected in [(book_key_of(source, url), source), ("unrelated_folder", "")]:
        folder = tmp_path / key
        folder.mkdir()
        (folder / "_state.json").write_text(json.dumps({"book": {"name": "月报", "book_url": url},
                                                       "chapters": []}))
        detail = client.get("/api/books/" + key)
        assert detail.status_code == 200
        assert (detail.json["source_uid"], detail.json["book_url"]) == (expected, url)
