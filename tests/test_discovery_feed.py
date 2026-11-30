from concurrent.futures import ThreadPoolExecutor
from threading import Event
from urllib.parse import parse_qs, urlsplit

import pytest


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app
    from server import state
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    return app.app.test_client()


API = "/api/discovery-feed"
WL_EINK_CARD = "https://eink.wolnelektury.pl/katalog/lektura/tuwim-zosia-samosia-i-inne-wiersze/"
WL_EINK_EPUB = "https://eink.wolnelektury.pl/media/book/epub/tuwim-zosia-samosia-i-inne-wiersze.epub"


def save(client, query, name):
    return client.post("/api/saved-searches", json=dict(query=query, name=name)).json["item"]["id"]


def follow(client, key, flag=True):
    return client.post(f"{API}/{key}/subscription", json={"follow": flag})


def refresh(client, key, force=True):
    return client.post(f"{API}/{key}/refresh", json={"force": force})


@pytest.mark.parametrize("uid,key,count", [
    ("zh.wikisource.org", "catalog:water-margin", 3),
    ("zh.wikisource.org", "catalog:sanyan-erpa", 5),
    ("www.aozora.gr.jp", "catalog:translation", 30),
    ("www.aozora.gr.jp", "catalog:kana", 30),
    ("www.aozora.gr.jp", "catalog:updated", 30),
])
def test_real_catalog_to_subscription(client, monkeypatch, uid, key, count):
    import json
    from pathlib import Path
    from engine import source_mgr, explore
    src = json.loads((Path("sources") / (uid + ".json")).read_text())
    monkeypatch.setattr(source_mgr, "get_by_uid", lambda value: src if value == uid else None)
    assert key in {row["url"] for row in explore.parse_explore(src)}
    args = {"source": uid, "url": key}
    books = client.get("/api/explore", query_string=args).json["books"]
    assert len(books) == count
    query = dict(kind="novel_category", source=uid, category=key)
    identity = save(client, query, "书目")
    assert follow(client, identity).json["item"]["subscribed"]
    section = refresh(client, identity).json["item"]
    assert not section["error"] and section["success"]
    assert [r["key"] for r in section["rows"]] == [r["book_url"] for r in books[:20]]
    q = parse_qs(urlsplit(section["rows"][0]["href"]).query)
    assert q["source_uid"] == [uid] and q["book_url"] == [books[0]["book_url"]]
    assert not set(q).intersection({"key", "index"})
    page2 = client.get("/api/explore", query_string=dict(args, page=2)).json["books"]
    assert not {r['book_url'] for r in books}.intersection(r['book_url'] for r in page2)
    if uid == "www.aozora.gr.jp":
        assert page2 and (key != "catalog:translation" or all(r["intro"].startswith("译者") for r in page2))
    assert follow(client, identity, False).json["item"]["subscribed"] is False
    assert client.get(API).json["items"] == []
    assert client.get("/api/saved-searches").json["items"][0]["id"] == identity
    bad = save(client, dict(query, category="https://example.org/arbitrary"), "失效地址")
    follow(client, bad)
    assert "不可用" in refresh(client, bad).json["item"]["error"]


def test_same_edition_cache_failure_timeout_and_empty(client, monkeypatch):
    from server import discovery_feed
    query = dict(kind="manga", q="海", source="")
    identity = save(client, query, "海")
    follow(client, identity)
    calls = []
    def payload(editions, **flags):
        return dict(results=[dict(title="同名两作", sources=[dict(id=id, source=src)])
                             for src, id in editions], **flags)
    response = payload([("a", "1"), ("a", "1"), ("b", "1")])
    def lookup(q):
        calls.append(q)
        return response
    monkeypatch.setattr(discovery_feed, "_lookup", lookup)
    first = refresh(client, identity, False).json["item"]
    assert len(first["rows"]) == 2
    assert refresh(client, identity, False).json["item"]["rows"] == first["rows"] and len(calls) == 1
    response = payload([("a", "2")], errors={"b": "超时"})
    partial = refresh(client, identity).json["item"]
    assert [r["source"] for r in partial["rows"]] == ["a", "b"] and partial["error"]
    response = payload([], network_down=True)
    failed = refresh(client, identity).json["item"]
    assert failed["rows"] == partial["rows"] and failed["success"] == partial["success"] and failed["error"]
    response = payload([])
    assert refresh(client, identity).json["item"]["rows"] == []
    assert not {"rows", "epoch", "subscription"}.intersection(client.get("/api/saved-searches").json["items"][0])


def test_inflight_refresh_does_not_resurrect_replaced_subscription(client, monkeypatch):
    from server import discovery_feed
    import app
    key = save(client, dict(kind="manga", source="a", q="x"), "A")
    follow(client, key)
    entered, finish = Event(), Event()
    def wait(_):
        entered.set()
        assert finish.wait(10)
        return {"results": [{"source": "a", "id": "old", "title": "old"}]}
    monkeypatch.setattr(discovery_feed, "_lookup", wait)
    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(refresh, app.app.test_client(), key)
        assert entered.wait(10)
        follow(client, key, False)
        follow(client, key)
        finish.set()
        assert task.result().status_code == 409
    assert client.get(API).json["items"][0]["checked"] == 0


def test_browser_follows_opens_correct_edition_and_keeps_results_on_failure(client, reader_browser, monkeypatch):
    from server import discovery_feed
    base, page = reader_browser
    key = save(client, dict(kind="manga_category", source="xkcd_tw", category="latest"), "漫画更新")
    other = save(client, dict(kind="novel", source="novels", q="秋天"), "小说秋天")
    fail = False
    def lookup(q):
        if q["kind"] == "novel":
            return {"groups": [{"name": "旧作" if not fail else "秋日新作", "sources": [
                {"source_uid":"novels", "book_url":"https://books.example/autumn"}]}]}
        if fail:
            raise ValueError("该漫画来源暂时离线")
        return {"results": [{"source":"xkcd_tw", "id":"353", "title":"中文版本"}]}
    monkeypatch.setattr(discovery_feed, "_lookup", lookup)
    page.goto(base + "/library")
    page.get_by_role("link", name="发现订阅").click()
    page.get_by_role("link", name="管理订阅").click()
    for name in ("漫画更新", "小说秋天"):
        page.get_by_role("button", name="订阅 " + name, exact=True).click()
        page.get_by_role("button", name="取消订阅 " + name).wait_for()
    page.get_by_role("link", name="发现订阅").click()
    page.get_by_role("link", name="旧作").wait_for()
    page.get_by_role("link", name="中文版本").wait_for()
    page.get_by_role("button", name="调整顺序").click()
    section = page.locator("section").filter(has=page.get_by_role("heading", name="小说秋天"))
    section.get_by_role("button", name="上移").click()
    page.wait_for_function("document.querySelector('#sections h2').textContent === '小说秋天'")
    assert not page.get_by_role("link", name="中文版本").is_visible()
    page.get_by_role("button", name="完成排序").click()
    page.reload()
    link = page.get_by_role("link", name="中文版本")
    link.wait_for()
    assert page.locator("#sections h2").first.inner_text() == "小说秋天"
    assert all(not b.is_visible() for b in page.get_by_role("button", name="上移").all())
    fail = True
    page.get_by_role("button", name="刷新全部").click()
    page.get_by_text("该漫画来源暂时离线", exact=False).wait_for()
    link = page.get_by_role("link", name="秋日新作")
    assert "source_uid=novels" in link.get_attribute("href")
    page.get_by_role("link", name="中文版本").click()
    assert parse_qs(urlsplit(page.url).query) == {"source":["xkcd_tw"],"id":["353"]}
    assert len(client.get(API).json["items"]) == 2
    client.delete("/api/saved-searches/" + other)
    assert [row["id"] for row in client.get(API).json["items"]] == [key]


def test_refreshes_share_the_same_request(client, monkeypatch):
    from server import discovery_feed
    key = save(client, dict(kind="manga", source="demo", q="x"), "X")
    follow(client, key)
    calls = []
    waiting, release = Event(), Event()
    original = discovery_feed.Future
    class ObservedFuture(original):
        def result(self, timeout=None):
            if not self.done():
                waiting.set()
            return super().result(timeout)
    def lookup(_):
        calls.append(1)
        assert release.wait(10)
        return {"results": [{"title":"X", "source":"demo", "id":"12"}]}
    monkeypatch.setattr(discovery_feed, "Future", ObservedFuture)
    monkeypatch.setattr(discovery_feed, "_lookup", lookup)
    import app
    with ThreadPoolExecutor(2) as pool:
        tasks = [pool.submit(refresh, app.app.test_client(), key) for _ in range(2)]
        assert waiting.wait(5)
        release.set()
        assert [t.result().json["item"]["rows"][0]["key"] for t in tasks] == ["12", "12"]
    assert len(calls) == 1


def test_empty_search_cannot_suppress_next_title_on_same_source(client):
    import json
    source = "zh.wikisource.org"
    missing = {"source": source, "q": "未收录的查询词Q93431"}
    miss = client.get("/api/search", query_string=missing).json
    assert miss["groups"] == [] and not miss.get("errors")
    key = save(client, dict(kind="novel", source=source, q="说岳全传"), "岳飞")
    follow(client, key)
    found = refresh(client, key).json["item"]
    assert [row["title"] for row in found["rows"]] == ["說岳全傳"]
    stream = client.get("/api/search/stream", query_string={"source": source, "q": "钱彩"})
    events = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")]
    assert any(group["name"] == "說岳全傳" for event in events for group in event.get("groups", []))


def test_browser_reaches_public_catalog_from_discovery_and_opens_exact_novel(client, reader_browser):
    base, page = reader_browser
    page.goto(base + "/explore")
    page.get_by_role("button", name="中文维基文库", exact=False).click()
    page.get_by_role("button", name="水浒传各版本").click()
    page.get_by_role("heading", name="水滸傳 (120回本)").wait_for()
    with page.expect_response(lambda r: r.url.endswith("/api/saved-searches") and r.request.method == "POST"):
        page.get_by_role("button", name="保存此榜单").click()
    page.goto(base + "/library")
    page.get_by_role("link", name="已保存的搜索").click()
    page.get_by_role("button", name="订阅 水浒传各版本").click()
    page.get_by_role("button", name="取消订阅 水浒传各版本").wait_for()
    page.get_by_role("link", name="发现订阅").click()
    page.get_by_role("link", name="水滸傳 (120回本)").click()
    values = parse_qs(urlsplit(page.url).query)
    assert values["source_uid"] == ["zh.wikisource.org"] and values["name"] == ["水滸傳 (120回本)"]
    assert values["book_url"][0] != client.get(API).json["items"][0]["rows"][0]["key"]


@pytest.mark.parametrize(("kind", "works", "expected"), [
    ("manga", [("peppercarrot", "cn"), ("xkcd", "353"), ("wukong_friends", "old"),
               ("baozi", "mankexingqitian-zhiyinmanke"), ("other", "mankexingqitian-zhiyinmanke")],
     ["353", "mankexingqitian-zhiyinmanke"]),
    ("novel", [("legacy", WL_EINK_CARD), ("legacy", WL_EINK_EPUB),
               ("legacy", WL_EINK_CARD + "?edition=commentary"),
               ("custom", WL_EINK_CARD.replace("eink.wolnelektury.pl", "catalog.example"))],
     [WL_EINK_CARD + "?edition=commentary", WL_EINK_CARD.replace("eink.wolnelektury.pl", "catalog.example")]),
    ("novel", [("www.aozora.gr.jp", "https://www.aozora.gr.jp/cards/000121/card628.html"),
               ("www.aozora.gr.jp", "https://www.aozora.gr.jp/cards/000035/card1567.html"),
               ("legacy", "https://www.gutenberg.org/ebooks/14838"),
               ("legacy", "https://www.gutenberg.org/cache/epub/14838/pg14838-images-3.epub"),
               ("custom", "https://example.org/628")],
     ["https://www.aozora.gr.jp/cards/000035/card1567.html", "https://example.org/628"]),
])
def test_upgrade_hides_withdrawn_editions_in_prior_feed(client, kind, works, expected):
    from server import discovery_feed
    key = save(client, dict(kind=kind, q="旧条件"), "已保存")
    follow(client, key)
    prior = [dict(source=source, key=book, title="同名作品", author="", source_name=source)
             for source, book in works]
    discovery_feed._change(lambda store: store[key]["subscription"].update(rows=prior))
    item = client.get(API).json["items"][0]
    assert [row["key"] for row in item["rows"]] == expected
    assert item["id"] == key
    assert discovery_feed._load()[key]["subscription"]["rows"] == prior


@pytest.mark.parametrize("excluded", ["https://www.gutenberg.org/ebooks/14838", WL_EINK_CARD, WL_EINK_EPUB])
def test_refresh_excludes_withdrawn_editions_before_saving_or_truncating(client, monkeypatch, excluded):
    from server import discovery_feed
    key = save(client, dict(kind="novel", q="档案"), "文献检索")
    follow(client, key)
    allowed = [f"https://press.example/archive/{i}" for i in range(25)]

    def result(source, url):
        return {"name": "版本记录", "sources": [{"source_uid": source, "book_url": url}]}

    payload = {"groups": [result("old", excluded)] + [result("press", url) for url in allowed]}
    monkeypatch.setattr(discovery_feed, "_lookup", lambda query: payload)
    assert [r["key"] for r in refresh(client, key).json["item"]["rows"]] == allowed[:20]
    assert [r["key"] for r in discovery_feed._load()[key]["subscription"]["rows"]] == allowed[:20]

    prior = dict(source="old", key=excluded, title="旧版收藏", author="", source_name="old")
    discovery_feed._change(lambda store: store[key]["subscription"].update(rows=[prior]))
    payload.update(groups=[result("press", allowed[0])], errors={"old": "暂时无法访问"})
    assert refresh(client, key).json["item"]["error"]
    assert [r["key"] for r in discovery_feed._load()[key]["subscription"]["rows"]] == allowed[:1]
    payload.update(groups=[result("old", excluded)], errors={})
    item = refresh(client, key).json["item"]
    assert item["success"] and not item["rows"] and not item["error"]
    assert not discovery_feed._load()[key]["subscription"]["rows"]
