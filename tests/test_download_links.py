"""Exercise bulk-link preview through confirmation, local catalog and actual media."""

import json
from time import monotonic, sleep
from urllib.parse import urlencode

from test_book_transfer import libraries as libraries  # noqa: PLC0414
from test_manga_reading_priority import IDS, SOURCE, Survey
from test_manga_reading_priority import plates as plates  # noqa: PLC0414
from test_manga_reading_priority import replay as replay  # noqa: PLC0414

from engine import source_mgr
from engine.app_utils import book_key_of
from engine.manga import manager
from server import state

API = "/api/download-links/preview"
BASE = "https://library.example.org"
URL = BASE + "/book/tide/"


def preview(client, links):
    res = client.post(API, json={"links": links})
    assert res.status_code == 200, res.data
    return res.json["items"]


def detail(**fields):
    return "/novel_detail?" + urlencode(fields)


def rule(uid, base=BASE):
    return {
        "uid": uid,
        "bookSourceUrl": base,
        "bookSourceName": uid,
        "searchUrl": "/search?q={{key}}",
        "ruleBookInfo": {"name": "h1@text"},
        "ruleContent": {"content": "article@text"},
        "ruleToc": {
            "chapterList": ".toc a",
            "chapterName": "text",
            "chapterUrl": "href",
        },
    }


def test_previews_mirror_urls_one_per_work_supports_old_local_books_and_ambiguous_sources(
    libraries, monkeypatch
):
    client, use = libraries
    root = use("links")
    rules = [rule("one"), rule("two"), rule("collections", BASE + "/collections")]
    monkeypatch.setattr(source_mgr, "load_enabled", lambda: rules)
    key = book_key_of("two", URL)
    path = root / "books" / key / "_state.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"book": {"name": "潮线图", "book_url": URL}}))
    rows = preview(
        client,
        [
            URL,
            detail(key=key),
            detail(source_uid="two", book_url=URL, name="第二版本"),
            "https://copy4000.com/comic/night",
            "https://2026copy.com/comic/night",
            "https://baozimh.com/comic/night.html",
            "/manga_detail?source=baozi&id=night&title=手稿",
            "https://xkcd.com/378/",
            "https://xkcd.tw/378",
        ],
    )
    assert [op["source"] for op in rows[0]["options"]] == ["one", "two"]
    assert rows[0]["endpoint"] == "" and not rows[0]["error"]
    assert (rows[1]["title"], rows[1]["source"], rows[1]["body"]) == (
        "潮线图",
        "two",
        {"source_uid": "two", "book_url": URL},
    )
    assert "第 2 行" in rows[2]["error"]
    assert rows[3]["endpoint"] == "/api/manga/copymanga/night/download"
    assert "第 4 行" in rows[4]["error"]
    assert rows[5]["endpoint"] == "/api/manga/baozi/night/download"
    assert "第 6 行" in rows[6]["error"]
    assert [r["source"] for r in rows[-2:]] == ["xkcd", "xkcd_tw"]
    assert not any(row["endpoint"] for row in rows if row["error"])


def test_bounded_input_wrong_origin_or_port_and_non_work_pages(libraries, monkeypatch):
    client, use = libraries
    use("invalid")
    monkeypatch.setattr(source_mgr, "load_enabled", lambda: [rule("one")])
    bad = [
        None,
        "/api/tasks",
        "//foreign.example.org/manga_detail?source=baozi&id=1",
        "https://foreign.example.org" + detail(source_uid="one", book_url=URL),
        "https://example.org",
        BASE + "/search?q=one",
        BASE + "/",
        BASE.replace(".org", ".org:8080") + "/book/1",
        detail(source_uid="disabled", book_url=URL),
        detail(key="no-such-local-book"),
        "https://user@xkcd.com/15",
        "https://xkcd.com:abc/12",
        "https://xkcd.com/12/page",
        "https://mangadex.org/title/not-a-uuid",
        "https://www.baozimh.com/comic/%00",
        "https://www.baozimh.com/comic/mankexingqitian-zhiyinmanke",
        "/manga_detail?source=xkcd&id=4&id=8",
        URL + "\nmore",
    ]
    values = preview(client, bad + ["http://localhost/manga_detail?source=xkcd&id=123"])
    assert all(
        r["error"] and not r["endpoint"] and not r["options"] for r in values[:-1]
    ), values
    assert values[-1]["key"] == "123"
    for payload in ([], "bad", {}, {"links": []}, {"links": ["x"] * 101}):
        assert client.post(API, json=payload).status_code == 400


def test_work_paths_and_source_owned_content_mirror(libraries, monkeypatch):
    client, use = libraries
    use("sources")
    rules = [
        rule("quanben.io", "https://www.quanben.io"),
        rule("quanben5.com", "https://www.quanben5.com"),
        rule("reader", "https://ixdzs8.com"),
    ]
    monkeypatch.setattr(source_mgr, "load_enabled", lambda: rules)
    mirror = "https://www.quanben5.com/n/six/"
    dex = "01234567-89AB-4DEF-89AB-0123456789AB"
    rows = preview(
        client,
        [
            mirror,
            detail(source_uid="quanben.io", book_url=mirror),
            mirror + "1.html",
            "https://ixdzs8.com/read/123/",
            "https://ixdzs8.com/read/123/p100.html",
            "https://mangadex.org/title/" + dex + "/some-title",
        ],
    )
    assert [r["source"] for r in rows[:2]] == ["quanben5.com", "quanben.io"]
    assert rows[1]["body"]["book_url"] == mirror
    assert rows[2]["error"] and rows[4]["error"]
    assert rows[3]["source"] == "reader"
    assert rows[5]["key"] == dex.lower()


def test_preview_then_confirm_writes_one_selected_novel_and_manga(
    libraries, replay, monkeypatch
):
    from engine.fetcher import Fetcher

    client, use = libraries
    root = use("confirmed")
    rules_dir = root / "sources"
    rules_dir.mkdir()
    (rules_dir / "field.json").write_text(json.dumps(rule("field")))
    monkeypatch.setattr(source_mgr, "SOURCES_DIR", str(rules_dir))
    monkeypatch.setattr(state, "TASKS_DIR", str(root / "tasks"))
    monkeypatch.setattr(state, "_tasks", {})
    monkeypatch.setitem(manager._REGISTRY, SOURCE, Survey)
    bodies = {
        URL: "<h1>潮线图</h1><div class='toc'><a href='/c/7'>第一章 海湾</a></div>",
        BASE + "/c/7": "<article><p>"
        + "潮水沿着停泊的考察船慢慢退去。" * 12
        + "</p></article>",
    }
    received = []

    def receive(self, url, **_kwargs):
        received.append(url)
        return bodies[url]

    monkeypatch.setattr(Fetcher, "get", receive)
    with replay("bulk-confirmation") as r:
        monkeypatch.setattr(state, "MANGA_DOWNLOADS_DIR", str(r.root))
        rows = preview(
            client,
            [
                URL,
                "/manga_detail?source=survey&id=harbor",
                BASE + "/book/leave-this-unselected",
                URL,
            ],
        )
        assert (
            not received
            and not r.requests
            and not state._tasks
            and not r.manager.all_tasks()
        )
        assert rows[3]["error"]
        novel, comic = (
            client.post(row["endpoint"], json=row["body"]) for row in rows[:2]
        )
        assert novel.status_code == 202 and comic.json["ok"]
        folder = root / "books" / book_key_of("field", URL)
        deadline = monotonic() + 15
        while not (folder / "book.txt").is_file() and monotonic() < deadline:
            sleep(0.025)
        assert (folder / "book.txt").is_file(), client.get(
            "/api/tasks/" + novel.json["id"]
        ).json
        assert "潮水沿着停泊的考察船" in (folder / "book.txt").read_text()
        assert set(received) == set(bodies)
        assert len(state._tasks) == 1
        r.wait()
        r.verify("survey:harbor", [IDS[n] for n in range(1, 4)])
        manifest = json.loads((r.root / SOURCE / "harbor" / "_info.json").read_text())
        assert (
            manifest["title"] == r.manager.status("survey:harbor")["title"] != "harbor"
        )
        assert (
            client.get("/api/manga/favorites").json["favorites"][0]["title"]
            == manifest["title"]
        )
        assert (
            preview(client, ["/manga_detail?source=survey&id=harbor"])[0]["title"]
            == manifest["title"]
        )
