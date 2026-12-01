import json
from pathlib import Path

import pytest
import test_novel_recap as recorded

from engine import novel_recap, read_text_search
from engine.app_utils import cache_key_of
from server import novel_api

library = recorded.library


def search(client, query, cursor=""):
    return client.get(
        "/api/shelves/read-text", query_string={"q": query, "cursor": cursor}
    )


def open_hit(client, hit, **changes):
    return client.post(
        f"/api/books/{hit['key']}/locations/resolve",
        json={"anchor": dict(hit["anchor"], **changes), "read": True},
    )


def displayed(client, key, n, spans):
    assert recorded.notice(client, n, spans, key).status_code == 200


def test_only_recorded_characters_from_the_current_edition_are_returned(
    library, monkeypatch
):
    app, _ = library
    client = app.test_client()
    assert (
        client.post("/api/books/b/progress", json={"idx": 4, "pct": 100}).status_code
        == 200
    )
    snapshot = Path(novel_api.BOOK_PROGRESS_FILE).read_bytes()
    gap = recorded.GAP
    left = len(recorded.PUBLIC)
    displayed(client, "a", 1, [(3, left), (left + len(gap), len(recorded.TEXT[0]))])
    displayed(client, "a", 3, [(0, len(recorded.TEXT[2]))])
    displayed(client, "b", 3, [(0, 4)])
    visited = []
    load_page = novel_recap._chapter

    def trace(folder, chapters, index, urls, ambiguous):
        visited.append((folder.name, index))
        return load_page(folder, chapters, index, urls, ambiguous)

    monkeypatch.setattr(novel_recap, "_chapter", trace)
    for unseen in [
        gap,
        recorded.TEXT[1],
        recorded.PUBLIC[-1] + gap[0],
        "林舟",
        recorded.TEXT[2][3:6],
    ]:
        data = search(client, unseen).json
        expected = ["a"] if unseen == recorded.TEXT[2][3:6] else []
        assert [h["key"] for h in data["items"]] == expected
    res = search(client, "船票")
    assert res.status_code == 200 and res.cache_control.no_store
    assert set(visited) == {("a", 1), ("a", 3), ("b", 3)}
    (hit,) = res.json["items"]
    anchor = hit["anchor"]
    assert (
        anchor["start"] == recorded.TEXT[0].index("船票")
        and anchor["end"] == anchor["start"] + 2
    )
    assert hit["excerpt"] == recorded.PUBLIC[3:] and gap not in str(res.json)
    assert hit["book_title"] == "渡口" and hit["source"] == "a"
    assert search(client, "小船").json["items"][0]["key"] == "a"
    result = open_hit(client, hit)
    assert result.status_code == 200 and result.json["items"] == [anchor]
    assert result.json["chapter"]["index"] == 1
    assert open_hit(client, hit, start=left, quote=gap).status_code == 409
    assert Path(novel_api.BOOK_PROGRESS_FILE).read_bytes() == snapshot


def test_duplicate_titles_current_edition_and_exact_locator_on_click(library):
    app, root = library
    c = app.test_client()
    for k in ["a", "b"]:
        displayed(c, k, 1, [(0, len(recorded.PUBLIC))])
    a, b = search(c, "船票").json["items"]
    assert a["key"] != b["key"] and a["book_title"] == b["book_title"]
    assert open_hit(c, dict(a, key="b")).status_code == 409
    path = root / "a/_state.json"
    catalog = json.loads(path.read_text())
    catalog["chapters"].reverse()
    path.write_text(json.dumps(catalog))
    assert open_hit(c, a).json["chapter"]["index"] == 4
    assert search(c, "船票").json["items"][0]["anchor"]["index"] == 4
    body = root / "a" / (cache_key_of("urn:c:0") + ".cache")
    body.write_text(body.read_text() + " 同一句仍在原首段。")
    assert open_hit(c, a).status_code == 409
    assert [h["key"] for h in search(c, "船票").json["items"]] == ["b"]
    catalog["book"]["source_uid"] = "different-version"
    path.write_text(json.dumps(catalog))
    assert open_hit(c, a).status_code == 409


def test_codepoint_offsets_resume_without_duplicates_and_cursor_protects_scope(
    library, monkeypatch
):
    app, root = library
    c = app.test_client()
    text = "🚢Aa旧航线 Aa在港 AA靠岸"
    for k in ["a", "b"]:
        (root / k / (cache_key_of("urn:c:0") + ".cache")).write_text(text)
        displayed(c, k, 1, [(0, len(text))])
    monkeypatch.setattr(read_text_search, "PAGE_HITS", 2)
    hits = []
    cursor = ""
    while True:
        result = search(c, "aa", cursor)
        assert result.status_code == 200
        hits.extend(result.json["items"])
        cursor = result.json["next"]
        if not cursor:
            break
        assert search(c, "港", cursor).status_code == 409
        assert len(hits) <= 6
    assert [(h["key"], h["anchor"]["start"]) for h in hits] == [
        (k, pos) for k in ["a", "b"] for pos in (1, 7, 12)
    ]
    cursor = search(c, "aa").json["next"]
    (root / "a" / (cache_key_of("urn:c:0") + ".cache")).write_text(text + "尾")
    assert search(c, "aa", cursor).status_code == 409


def test_large_shelf_empty_pages_and_damaged_book_do_not_hide_good_matches(
    library, monkeypatch
):
    app, root = library
    c = app.test_client()
    for k in ("a", "b"):
        for n in (1, 2, 3):
            displayed(c, k, n, [(0, len(recorded.TEXT[n - 1]))])
    # The first edition is damaged. A second local edition is available.
    (root / "a" / novel_recap.STORE).write_bytes(b"unreadable data")
    monkeypatch.setattr(read_text_search, "PAGE_BOOKS", 1)
    monkeypatch.setattr(read_text_search, "PAGE_CHAPTERS", 1)
    result = search(c, "小船").json
    assert result["skipped"] == 1 and not result["items"] and result["next"]
    seen = set()
    hits = []
    while result["next"]:
        assert result["next"] not in seen
        seen.add(result["next"])
        result = search(c, "小船", result["next"]).json
        hits += result["items"]
    assert [(h["key"], h["anchor"]["index"]) for h in hits] == [("b", 3)]


@pytest.mark.parametrize(
    "q,cursor", [("", ""), ("a" * 121, ""), ("好", "?bad"), ("原文", "WzBd")]
)
def test_bad_search_is_actionable(library, q, cursor):
    app, _ = library
    assert search(app.test_client(), q, cursor).status_code == 400


def test_sparse_thousand_chapter_catalog_only_opens_the_read_chapter(library, monkeypatch):
    app, root = library
    client = app.test_client()
    state_file = root / "a/_state.json"
    metadata = json.loads(state_file.read_text())
    extra = [{"url": f"urn:long:{i}", "name": f"附录 {i}"} for i in range(1200)]
    metadata["chapters"] = extra + metadata["chapters"]
    state_file.write_text(json.dumps(metadata))
    displayed(client, "a", 1203, [(0, len(recorded.TEXT[2]))])
    opened = []
    load = novel_recap._chapter

    def probe(directory, chapters, index, urls, ambiguous):
        opened.append((directory.name, index))
        return load(directory, chapters, index, urls, ambiguous)

    monkeypatch.setattr(novel_recap, "_chapter", probe)
    result = search(client, "小船").json
    assert result["next"] is None and result["items"][0]["anchor"]["index"] == 1203
    assert opened == [("a", 1203)]
