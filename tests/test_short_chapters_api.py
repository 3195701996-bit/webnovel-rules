"""113/114 acceptance through Flask HTTP, using real catalogs and UTF-8 caches."""

import json
import os

import pytest
from test_epub_import import illustrated_epub

from engine.app_utils import cache_key_of

LIST = "/api/reading/short-chapters"
QUERY = {"minutes": 5, "cjk_cpm": 300, "wpm": 200, "page": 1, "limit": 30}
URL = "https://survey.example.org/records?edition=coastal&station="
FIELDS = ("book_key", "book_title", "chapter_index", "chapter_title", "chapter_id", "seconds")
# Fixed cross-client examples; expected values are independent of the counter.
UNIT_VECTORS = [
    ("curly-apostrophe", "海岸 surveyor’s log 2026", 2, 3),
    ("han-extension", "𠮷野 港", 3, 0),
    ("kana-long-vowel", "スーパー・コーヒー", 8, 0),
    ("combining-marks", "\u0301 re\u0301vision co\u0302te か\u3099き", 2, 2),
    ("straight-apostrophe", "pilot's log 2026", 0, 3),
    ("hangul-han", "해류・潮流", 4, 0),
]


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app import app
    from server import novel_api, state

    for module in (novel_api, state):
        monkeypatch.setattr(module, "DATA_DIR", str(tmp_path))
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
    return app.test_client()


def save_catalog(path, catalog, *, timestamps_ns=None):
    staging = path.with_suffix(".new")
    staging.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    if timestamps_ns is not None:
        os.utime(staging, ns=timestamps_ns)
    staging.replace(path)


def seed(root, key, title, entries):
    directory = root / "books" / key
    directory.mkdir(parents=True)
    chapters = []
    for slug, name, body in entries:
        url = URL + slug + "#log"
        chapters.append({"url": url, "name": name})
        path = directory / (cache_key_of(url) + ".cache")
        if isinstance(body, str):
            path.write_text(body, encoding="utf-8")
        elif body is not None:
            path.write_bytes(body)
    catalog = {
        "book": {"name": title, "source_uid": key, "book_url": URL + key},
        "chapters": chapters, "completed": [c["url"] for c in chapters], "failed": {},
    }
    save_catalog(directory / "_state.json", catalog)
    return chapters


def get_json(client, path, **kwargs):
    response = client.get(path, **kwargs)
    assert response.status_code == 200, (path, response.status_code, response.get_json(silent=True))
    return response.get_json()


def listing(client, **params):
    return get_json(client, LIST, query_string=dict(QUERY, **params))


def chapter(client, key, index, **kwargs):
    return get_json(client, f"/api/books/{key}/chapter/{index}", **kwargs)


def guard_query(url, *, minutes=2, cjk_cpm=300, wpm=200):
    return {"chapter_url": url, "time_budget": minutes, "cjk_cpm": cjk_cpm, "wpm": wpm}


def check_page(payload, expected, *, total=None, page=1, limit=30):
    assert (payload["total"], payload["page"], payload["limit"]) == (
        len(expected) if total is None else total, page, limit)
    rows = [tuple(item[field] for field in FIELDS) for item in payload["items"]]
    assert rows == expected
    assert all(type(row[2]) is int and type(row[5]) is int for row in rows)


def row(key, title, chapters, index, seconds):
    item = chapters[index - 1]
    return (key, title, index, item["name"], item["url"], seconds)


def test_short_chapters_book_key_keeps_its_detail_route(client, tmp_path):
    key = "short-chapters"
    toc = seed(tmp_path, key, key, [("quay", "码头断面", "泊位"), ("tide", "整季潮位", "潮" * 1501)])
    detail = get_json(client, "/api/books/short-chapters")
    assert [(item["name"], item["url"]) for item in detail["chapters"]] == [
        (item["name"], item["url"]) for item in toc
    ]
    result = listing(client)
    check_page(result, [row(key, key, toc, 1, 1)])
    item, = result["items"]
    opened = chapter(client, item["book_key"], item["chapter_index"],
                     query_string=guard_query(item["chapter_id"], minutes=5))
    assert (opened["url"], opened["content"]) == (toc[0]["url"], "泊位")


def test_two_five_twenty_minutes_and_one_character_over(client, tmp_path):
    key, title = "hydrography", "航道测绘"
    toc = seed(tmp_path, key, title, [
        ("survey", "全线复测", "测" * 6000), ("channel", "航道记录", "流" * 1500),
        ("pier", "码头记录", "港" * 600), ("amendment", "校订稿", "流" * 1501),
    ])
    expected = [row(key, title, toc, i, secs) for i, secs in [(3, 120), (2, 300), (4, 301), (1, 1200)]]
    for minutes, count in [(5, 2), (20, 4), (2, 1), (5, 2)]:
        check_page(listing(client, minutes=minutes), expected[:count])


def test_ceil_after_adding_languages_changes_membership(client, tmp_path):
    # At 300 CPM and 200 WPM these take exactly 59.9 and 60.1 seconds.
    key, title = "tides", "潮汐记录"
    toc = seed(tmp_path, key, title, [
        ("east", "东侧", "潮" + " drift" * 199), ("west", "西侧", "潮汐" + " drift" * 199),
    ])
    expected = [row(key, title, toc, 1, 60), row(key, title, toc, 2, 61)]
    check_page(listing(client, minutes=1), expected[:1])
    check_page(listing(client, minutes=2), expected)


@pytest.mark.parametrize("surface", ["chapter", "list"])
def test_unicode_reading_unit_vectors(client, tmp_path, surface):
    key, title = "lexicon", "海洋观测术语"
    toc = seed(tmp_path, key, title, [(slug, slug, body) for slug, body, _, _ in UNIT_VECTORS])
    if surface == "chapter":
        for index, (slug, _, chars, words) in enumerate(UNIT_VECTORS, 1):
            data = chapter(client, key, index)
            assert data["reading_units"] == {"cjk_chars": chars, "words": words}, slug
    else:
        # At either rate one unit takes exactly one second.
        expected = [row(key, title, toc, i, chars + words)
                    for i, (_, _, chars, words) in enumerate(UNIT_VECTORS, 1)]
        check_page(listing(client, cjk_cpm=60, wpm=60), sorted(expected, key=lambda r: (r[5], r[2])))


@pytest.mark.parametrize("first", ["chapter", "list"])
def test_imported_illustration_title_and_visible_text(client, first):
    raw = illustrated_epub(extra={
        "Book/t.xhtml": (
            '<html><body><h1 id="one">黎明</h1><p>测flow，水🙂bay log。</p>'
            '<p>〔插图〕</p><img src="图.png" alt="海岸测绘平面图"/>'
            '<p>黎明</p><h2 id="two">黄昏</h2><p>沿岸记录。</p></body></html>'
        ),
    })
    response = client.post("/api/books/import", query_string={"filename": "沿岸观测.epub"}, data=raw)
    assert response.status_code == 201, response.get_json()
    key = response.get_json()["key"]
    # First title and actual figure are omitted. The literal marker and later 黎明 are prose.
    def check_units():
        data = chapter(client, key, 1)
        assert data["downloaded"] and data["images"] and data["skip_title"]
        assert data["reading_units"] == {"cjk_chars": 6, "words": 3}

    def check_seconds():
        items = listing(client, cjk_cpm=60, wpm=120)["items"]
        match, = [item for item in items if (item["book_key"], item["chapter_index"]) == (key, 1)]
        assert match["seconds"] == 8  # ceil(6 + 1.5)

    if first == "chapter":
        check_units()
        check_seconds()
    else:
        check_seconds()
        check_units()


def test_repeated_leading_titles_and_unavailable_images_at_two_minutes(client, tmp_path):
    key, title, heading = "water-levels", "水文测量", "航道水位复核"
    long_marker = "〔外部插图未收录：水位〕"  # 9 CJK characters
    short_marker = "〔外部插图未收录：水。〕"  # 8 CJK characters, same UTF-8 size
    body = "\n".join([heading, heading, heading, "潮" * 293, heading,
                      long_marker, short_marker, "流" * 293])
    toc = seed(tmp_path, key, title, [("gauge", heading, body)])
    path = tmp_path / "books" / key / "_state.json"
    catalog = json.loads(path.read_bytes())
    catalog["chapters"][0]["unavailable_images"] = [long_marker]
    save_catalog(path, catalog)

    # 293 + 6 (the middle heading) + 8 (the visible marker) + 293 = 600.
    result = listing(client, minutes=2)
    check_page(result, [row(key, title, toc, 1, 120)])
    read_url = f"/api/books/{key}/chapter/1"
    first = client.get(read_url)
    assert first.status_code == 200
    assert first.get_json()["reading_units"] == {"cjk_chars": 600, "words": 0}
    identity = result["items"][0]["chapter_id"]
    query = guard_query(identity, minutes=2)
    opened = get_json(client, read_url, query_string=query)
    assert (opened["url"], opened["reading_units"]) == (identity, {"cjk_chars": 600, "words": 0})

    # Only the marker assignment changes. The 9-character line becomes visible.
    catalog["chapters"][0]["unavailable_images"] = [short_marker]
    save_catalog(path, catalog)
    check_page(listing(client, minutes=2), [])
    check_page(listing(client, minutes=3), [row(key, title, toc, 1, 121)])
    headers = {"If-None-Match": first.headers["ETag"]}
    revised = get_json(client, read_url, headers=headers)
    assert revised["reading_units"] == {"cjk_chars": 601, "words": 0}
    assert client.get(read_url, query_string=query, headers=headers).status_code == 409
    reopened = get_json(client, read_url, query_string=guard_query(identity, minutes=3))
    assert (reopened["url"], reopened["reading_units"]) == (identity, revised["reading_units"])


def test_unavailable_caches_do_not_turn_into_short_chapters(client, tmp_path):
    key, title = "archive", "资料勘误"
    toc = seed(tmp_path, key, title, [
        ("absent", "遗失", None), ("empty", "空卷", b""), ("clean", "勘误", "勘误已毕。"),
        ("spaces", "空白", "　\n \t"), ("broken", "损坏", "完好前缀".encode() + b"\xff"),
        ("tail", "尾段损坏", "潮".encode() + b" " * 70000 + b"\xff"),
        ("directory", "移走", None),
    ])
    directory = tmp_path / "books" / key
    (directory / (cache_key_of(toc[-1]["url"]) + ".cache")).mkdir()
    (directory / (cache_key_of(URL + "orphan") + ".cache")).write_text("孤立正文")
    check_page(listing(client), [row(key, title, toc, 3, 1)])


def test_equal_durations_tie_break_across_pages_and_open_correct_book(client, tmp_path):
    # Two sources store different text even for the same chapter URL.
    z = seed(tmp_path, "z", "海图", [("shared", "校记", "码头"), ("fast", "摘要", "港")])
    a = seed(tmp_path, "a", "海图", [("shared", "校记", "航线"), ("next", "校记", "洋流")])
    b = seed(tmp_path, "b", "港志", [("harbor", "校记", "泊位")])
    expected = [row("z", "海图", z, 2, 1), row("a", "海图", a, 1, 2), row("a", "海图", a, 2, 2),
                row("z", "海图", z, 1, 2), row("b", "港志", b, 1, 2)]
    for page in (2, 1, 3, 4, 2):
        result = listing(client, cjk_cpm=60, limit=2, page=page)
        check_page(result, expected[(page - 1)*2:page*2], total=5, page=page, limit=2)
        for item in result["items"]:
            data = chapter(client, item["book_key"], item["chapter_index"],
                           query_string={"chapter_url": item["chapter_id"]})
            assert data["url"] == item["chapter_id"]
            assert data["content"] == {"a": ["航线", "洋流"], "b": ["泊位"], "z": ["码头", "港"]}[
                item["book_key"]][item["chapter_index"] - 1]


def test_saved_short_chapter_opens_after_move_and_refuses_replacement(client, tmp_path):
    key, title = "ports", "港务考察"
    toc = seed(tmp_path, key, title, [("estuary", "复测", "河口"), ("basin", "复测", "船坞")])
    saved = listing(client)["items"][0]
    assert saved["chapter_id"] == toc[0]["url"]
    path = tmp_path / "books" / key / "_state.json"
    catalog = json.loads(path.read_bytes())
    catalog["chapters"].reverse()
    save_catalog(path, catalog)
    query = {"chapter_url": saved["chapter_id"]}
    opened = chapter(client, saved["book_key"], saved["chapter_index"], query_string=query)
    assert (opened["index"], opened["url"], opened["content"]) == (2, toc[0]["url"], "河口")
    check_page(listing(client), [row(key, title, catalog["chapters"], i, 1) for i in (1, 2)])
    catalog["chapters"].pop()
    save_catalog(path, catalog)
    assert client.get(f"/api/books/{key}/chapter/1", query_string=query).status_code == 409


def test_unchanged_chapter_url_still_opens_with_malformed_neighbor(client, tmp_path):
    key, title = "channels", "航道复测"
    toc = seed(tmp_path, key, title, [("outer", "外港", "外港记录"), ("inner", "内港", "内港记录")])
    saved = listing(client)["items"][1]
    assert (saved["chapter_index"], saved["chapter_id"]) == (2, toc[1]["url"])
    path = tmp_path / "books" / key / "_state.json"
    catalog = json.loads(path.read_bytes())
    catalog["chapters"][0] = None
    save_catalog(path, catalog)

    check_page(listing(client), [row(key, title, toc, 2, 1)])
    for query in ({"chapter_url": saved["chapter_id"]}, guard_query(saved["chapter_id"])):
        opened = chapter(client, saved["book_key"], saved["chapter_index"], query_string=query)
        assert (opened["index"], opened["url"], opened["name"], opened["content"]) == (
            2, toc[1]["url"], "内港", "内港记录")


@pytest.mark.parametrize("change", ["moved", "removed", "duplicate"])
def test_guarded_get_checks_saved_url_before_conditional_response(client, tmp_path, change):
    key = "harbors"
    toc = seed(tmp_path, key, "航测", [("north", "水位", "北港"), ("south", "水位", "南港")])
    read_url = f"/api/books/{key}/chapter/1"
    saved_url = get_json(client, read_url)["url"]
    assert saved_url == toc[0]["url"]
    path = tmp_path / "books" / key / "_state.json"
    catalog = json.loads(path.read_bytes())
    catalog["chapters"] = {
        "moved": [toc[1], toc[0]],
        "removed": [toc[1]],
        "duplicate": [toc[1], toc[0], toc[0]],
    }[change]
    save_catalog(path, catalog)

    occupant = client.get(read_url)
    assert occupant.status_code == 200
    assert occupant.get_json()["content"] == "南港"
    response = client.get(read_url, query_string=guard_query(saved_url),
                          headers={"If-None-Match": occupant.headers["ETag"]})
    if change == "moved":
        assert response.status_code == 200
        data = response.get_json()
        assert (data["index"], data["url"], data["content"]) == (2, saved_url, "北港")
    else:
        assert response.status_code == 409


@pytest.mark.parametrize("change", ["one-more-character", "slower-cjk", "slower-words", "lost", "corrupt"])
def test_guarded_get_rechecks_current_cache_and_pace(client, tmp_path, change):
    key = "current-survey"
    # 300 CJK characters and 200 words take exactly two minutes at the original pace.
    body = "潮" * 300 + " drift" * 200
    toc = seed(tmp_path, key, "潮流观测", [("transect", "断面", body)])
    url = toc[0]["url"]
    read_url = f"/api/books/{key}/chapter/1"
    normal = client.get(read_url)
    assert normal.status_code == 200 and normal.get_json()["content"] == body
    query = guard_query(url)
    exact = client.get(read_url, query_string=query)
    assert exact.status_code == 200
    assert exact.get_json()["url"] == url
    path = tmp_path / "books" / key / (cache_key_of(url) + ".cache")
    if change == "one-more-character":
        path.write_text(body + "潮", encoding="utf-8")  # 120.2s rounds up to 121.
    elif change == "slower-cjk":
        query["cjk_cpm"] = 299
    elif change == "slower-words":
        query["wpm"] = 199
    elif change == "lost":
        path.unlink()
    else:
        path.write_bytes(body.encode() + b"\xff")
    response = client.get(read_url, query_string=query, headers={"If-None-Match": normal.headers["ETag"]})
    assert response.status_code in (404, 409), (change, response.status_code)
    assert not (response.get_json() or {}).get("content")
    if change in ("one-more-character", "slower-cjk", "slower-words"):
        ordinary = get_json(client, read_url, query_string={"chapter_url": url})
        assert ordinary["content"] == (body + "潮" if change == "one-more-character" else body)


def test_guarded_get_and_shortlist_refuse_colliding_cache_filenames(client, tmp_path):
    key, title = "stations", "观测站"
    toc = seed(tmp_path, key, title, [("E+N", "东站", "东站实测"), ("west", "西站", "西站实测")])
    target = toc[0]["url"]
    read_url = f"/api/books/{key}/chapter/1"
    query = guard_query(target)
    initial = client.get(read_url, query_string=query)
    assert initial.status_code == 200
    alias = target.replace("E+N", "E!N")
    assert alias != target and cache_key_of(alias) == cache_key_of(target)
    path = tmp_path / "books" / key / "_state.json"
    catalog = json.loads(path.read_bytes())
    catalog["chapters"].append({"url": alias, "name": "东站复测"})
    catalog["completed"].append(alias)
    save_catalog(path, catalog)
    (path.parent / (cache_key_of(alias) + ".cache")).write_text("复测站的正文", encoding="utf-8")
    for index, identity in [(1, target), (3, alias)]:
        response = client.get(f"/api/books/{key}/chapter/{index}", query_string=guard_query(identity))
        assert response.status_code == 409, (identity, response.status_code, response.get_json())
    check_page(listing(client), [row(key, title, toc, 2, 1)])


@pytest.mark.parametrize("index", [1, 2, 3])
def test_verified_chapter_get_rejects_duplicate_url_even_at_requested_index(client, tmp_path, index):
    key = "soundings"
    toc = seed(tmp_path, key, "航道水深", [
        ("lead", "初测", "测深"), ("other", "参照", "测潮"), ("lead", "复核", "测深"),
    ])
    response = client.get(f"/api/books/{key}/chapter/{index}", query_string={"chapter_url": toc[0]["url"]})
    assert response.status_code == 409, (response.status_code, response.get_json())


def test_ambiguous_ids_are_not_offered_as_readable_results(client, tmp_path):
    key, title = "reprints", "调查汇编"
    toc = seed(tmp_path, key, title, [
        ("shared", "前编", "测深"), ("separate", "独立记录", "测潮"),
    ])
    before = listing(client)
    check_page(before, [row(key, title, toc, i, 1) for i in (1, 2)])
    saved = before["items"][0]
    path = tmp_path / "books" / key / "_state.json"
    catalog = json.loads(path.read_bytes())
    catalog["chapters"].append({"url": saved["chapter_id"], "name": "后编"})
    save_catalog(path, catalog)
    check_page(listing(client), [row(key, title, toc, 2, 1)])
    response = client.get(f"/api/books/{key}/chapter/{saved['chapter_index']}",
                          query_string={"chapter_url": saved["chapter_id"]})
    assert response.status_code == 409


@pytest.mark.parametrize("surface", ["chapter", "list"])
def test_same_size_cache_revision_crosses_threshold_both_ways(client, tmp_path, surface):
    key, title = "revisions", "修订记录"
    toc = seed(tmp_path, key, title, [("record", "调查表", "测" * 600)])
    path = tmp_path / "books" / key / (cache_key_of(toc[0]["url"]) + ".cache")
    second = path.stat().st_mtime_ns // 10**9 * 10**9
    headers = {}
    for tick, (text, chars, words) in enumerate([("测" * 600, 600, 0), ("go " * 600, 0, 600),
                                                  ("流" * 600, 600, 0)], start=1):
        path.write_text(text, encoding="utf-8")
        os.utime(path, ns=(second, second + tick * 100_000_000))
        assert path.stat().st_size == 1800
        if surface == "chapter":
            res = client.get(f"/api/books/{key}/chapter/1", headers=headers)
            assert res.status_code == 200
            data = res.get_json()
            assert data["content"].strip() == text.strip()
            assert data["reading_units"] == {"cjk_chars": chars, "words": words}
            headers = {"If-None-Match": res.headers["ETag"]}
        else:
            check_page(listing(client, minutes=2), [row(key, title, toc, 1, 120)] if chars else [])
            check_page(listing(client, minutes=3), [row(key, title, toc, 1, 120 if chars else 180)])


def test_catalog_title_revision_alone_changes_visible_units(client, tmp_path):
    key, title = "relabel", "测绘手册"
    toc = seed(tmp_path, key, title, [("section", "水深", "水深\n\n" + "潮" * 1500)])
    check_page(listing(client), [row(key, title, toc, 1, 300)])
    read_url = f"/api/books/{key}/chapter/1"
    first = client.get(read_url)
    assert first.status_code == 200
    assert first.get_json()["reading_units"] == {"cjk_chars": 1500, "words": 0}
    # Only the catalog changes. The first line now belongs to the readable body.
    path = tmp_path / "books" / key / "_state.json"
    catalog = json.loads(path.read_bytes())
    before = path.stat()
    catalog["chapters"][0]["name"] = "海况"
    save_catalog(path, catalog, timestamps_ns=(before.st_atime_ns, before.st_mtime_ns))
    after = path.stat()
    assert (after.st_size, after.st_mtime_ns) == (before.st_size, before.st_mtime_ns)
    assert after.st_ino != before.st_ino
    check_page(listing(client), [])
    check_page(listing(client, minutes=6), [row(key, title, catalog["chapters"], 1, 301)])
    revised = get_json(client, read_url, headers={"If-None-Match": first.headers["ETag"]})
    assert (revised["name"], revised["url"]) == ("海况", toc[0]["url"])
    assert revised["reading_units"] == {"cjk_chars": 1502, "words": 0}


def test_restoring_same_size_cache_with_preserved_timestamp_rechecks_body(client, tmp_path):
    key, title = "restored", "水文记录"
    toc = seed(tmp_path, key, title, [("sample", "采样", "潮" * 600)])
    path = tmp_path / "books" / key / (cache_key_of(toc[0]["url"]) + ".cache")
    old = path.stat()
    check_page(listing(client, minutes=2), [row(key, title, toc, 1, 120)])
    read_url = f"/api/books/{key}/chapter/1"
    first = client.get(read_url)
    assert first.status_code == 200
    assert first.get_json()["reading_units"] == {"cjk_chars": 600, "words": 0}
    # An archive restore can preserve size and mtime while replacing the file.
    replacement = path.with_suffix(".restored")
    replacement.write_text("go " * 600, encoding="utf-8")
    os.utime(replacement, ns=(old.st_atime_ns, old.st_mtime_ns))
    replacement.replace(path)
    new = path.stat()
    assert new.st_ino != old.st_ino
    assert (new.st_size, new.st_mtime_ns) == (old.st_size, old.st_mtime_ns)
    # Query before opening the restored chapter; opening it could warm the index.
    check_page(listing(client, minutes=2), [])
    check_page(listing(client, minutes=3), [row(key, title, toc, 1, 180)])
    restored = chapter(client, key, 1)
    assert restored["content"].strip() == ("go " * 600).strip()
    assert restored["reading_units"] == {"cjk_chars": 0, "words": 600}
    reread = client.get(read_url, headers={"If-None-Match": first.headers["ETag"]})
    assert reread.status_code == 200, "304 would keep the old Chinese body after restoring English text"
    assert reread.get_json()["content"] == restored["content"]
    assert reread.get_json()["reading_units"] == restored["reading_units"]


def test_maximum_minutes_includes_a_full_day_exactly(client, tmp_path):
    key, title = "annals", "全年观测"
    toc = seed(tmp_path, key, title, [
        ("full", "观测日志", "潮" * 72000), ("extra", "追加日志", "潮" * 72001),
    ])
    check_page(listing(client, minutes=1440, cjk_cpm=50), [row(key, title, toc, 1, 86400)])


def test_speed_and_pagination_endpoints_are_inclusive(client, tmp_path):
    key, title = "currents", "海流观测"
    toc = seed(tmp_path, key, title, [("crossing", "横断面", "潮" * 1500 + " flow" * 50)])
    for cpm, wpm, seconds, limit in [(1500, 50, 120, 1), (50, 1500, 1802, 100)]:
        check_page(listing(client, minutes=1440, cjk_cpm=cpm, wpm=wpm, limit=limit),
                   [row(key, title, toc, 1, seconds)], limit=limit)


@pytest.mark.parametrize(("field", "value"), [
    ("minutes", 0), ("minutes", 1441), ("cjk_cpm", 49), ("cjk_cpm", 1501),
    ("wpm", 49), ("wpm", 1501), ("limit", 0), ("limit", 101),
])
def test_out_of_range_never_exposes_out_of_range_results(client, tmp_path, field, value):
    # Rejection and normalization are both compatible with the published ranges.
    params = dict(QUERY, minutes=1440)
    params[field] = value
    if field == "minutes":
        entries = [("low", "简录", "潮" * 300), ("high", "全卷", "潮" * 432001)]
    elif field == "limit":
        entries = [(str(i), f"观测 {i}", "潮") for i in range(101)]
    else:
        unit = "潮" if field == "cjk_cpm" else " flow"
        entries = [("speed", "航速", unit * 39000)]
    toc = seed(tmp_path, "bounds", "测量日志", entries)
    response = client.get(LIST, query_string=params)
    if response.status_code in (400, 422):
        return
    assert response.status_code == 200
    result = response.get_json()
    if field == "minutes":
        assert [item["chapter_id"] for item in result["items"]] == [toc[0]["url"]]
    elif field == "limit":
        assert result["total"] == 101
        assert 1 <= result["limit"] <= 100 and len(result["items"]) == result["limit"]
    else:
        item, = result["items"]
        assert 1560 <= item["seconds"] <= 46800
