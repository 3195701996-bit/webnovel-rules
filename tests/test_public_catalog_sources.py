import json
from urllib.parse import parse_qs, urlsplit

import pytest

from engine.adapters.wikisource import _url
from engine.crawler import SourceCrawler
from engine.manga.base import MangaError
from engine.manga.manager import get_adapter
from engine.manga.xkcd import Xkcd
from engine.source_mgr import get_by_uid
from engine.urlsec import SSRFBlocked
from server.state import _load_manga_adapters


def test_wikisource_normal_entry_points(monkeypatch):
    root = "三國演義"
    chapter = root + "/第001回"
    toc = '<a href="/wiki/X" title="三國演義/第001回">第一回</a>' * 2
    toc += '<a href="/w/index.php" title="三國演義/紅字" class="new">不存在</a>'
    toc += '<a href="/wiki/X" title="紅樓夢/第001回">別冊</a>'
    content = '<table><tr><td>其他章节</td></tr></table><p>話說<style>.css{}</style>天下</p><dl><dd>詞曰</dd></dl>'
    content += '<div class="licenseContainer licenseBanner"><p>Public domainfalsefalse</p></div>'
    def get(url, **kwargs):
        assert urlsplit(url).hostname == "zh.wikisource.org"
        page = parse_qs(urlsplit(url).query)["page"][0]
        return json.dumps({"parse": {"title": page, "text": "<div>" + {root: toc, chapter: content}[page] + "</div>"}})
    crawler = SourceCrawler(get_by_uid("zh.wikisource.org"))
    monkeypatch.setattr(crawler.fetcher, "get", get)
    hits = {row["name"]: row for row in crawler.search("罗贯中")}
    assert "水滸傳 (100回本)" in hits
    hit = hits[root]
    assert crawler.search("三國演義", page=2) == []
    book = crawler.get_book(hit["book_url"])
    assert book.name == root
    ch, = crawler.get_toc(book)
    assert ch == {"name": "第一回", "url": _url(chapter)}
    assert crawler.get_content(ch["url"]).split() == ["話說天下", "詞曰"]
    with pytest.raises(ValueError):
        crawler.get_content("https://example.org/wiki/三國演義/第001回")


def test_xkcd_archive_paging_and_single_strip(monkeypatch):
    _load_manga_adapters()
    adapter = get_adapter("xkcd")
    monkeypatch.setattr(Xkcd, "_expires", 0)
    monkeypatch.setattr(Xkcd, "_archive", ())
    calls = []
    def get(path):
        calls.append(path)
        if path == "/archive/":
            links = "".join(f'<a href="/{i}/">Python {i}</a>' for i in range(31, 0, -1))
            return f'<div id="middleContainer">{links}<a href="//other.test">ad</a></div>'
        return json.dumps(dict(num=31, title="Python 31", year="2020", month="2", day="3",
                               img="https://imgs.xkcd.com/comics/test.png"))
    monkeypatch.setattr(adapter, "_get", get)
    assert [entry.id for entry in adapter.search("PYTHON", 2)] == ["1"]
    page = adapter.browse("oldest")
    assert page[0].id == "1" and page.total == 31
    assert calls == ["/archive/"]
    detail = adapter.comic_info("31")
    assert (detail.upload_time, detail.chapters[0].id) == ("2020-02-03", "31")
    assert adapter.images("31", "31") == [detail.cover]
    with pytest.raises(MangaError):
        adapter.images("31", "30")
    with pytest.raises(MangaError):
        adapter.comic_info("32")


def test_failed_adapter_search_preserves_cause(monkeypatch):
    crawler = SourceCrawler(get_by_uid("zh.wikisource.org"))
    def blocked(*args, **kwargs):
        raise SSRFBlocked("非公网地址")
    monkeypatch.setattr(crawler.adapter, "search", blocked)
    with pytest.raises(SSRFBlocked):
        crawler.search("三国演义")


def test_wikisource_preserves_editions_and_repairs_mislinked_chapter(monkeypatch):
    crawler = SourceCrawler(get_by_uid("zh.wikisource.org"))
    hits = crawler.search("水浒传")
    assert len({row["book_url"] for row in hits}) == 3
    assert [crawler.get_book(row["book_url"]).name for row in hits] == [
        "水滸傳 (70回本)", "水滸傳 (100回本)", "水滸傳 (120回本)"]
    assert crawler.get_book("https://zh.wikisource.org/wiki/水滸傳_(70回本)").name == "水滸傳 (70回本)"
    page = ('<div><div id="headerContainer"><a href="/wiki/author-note" title="官場現形記/59">选读五十九</a></div>'
            '<ul><li><a title="官場現形記/57" href="/wiki/57">第五十七回</a></li>'
            '<li><a title="官場現形記/57" href="/wiki/57">第五十八回</a></li>'
            '<li><a title="官場現形記/59" href="/wiki/59">第五十九回</a></li></ul></div>')
    monkeypatch.setattr(crawler.fetcher, "get", lambda *a, **kw: json.dumps(
        {"parse": {"title": "官場現形記", "text": page}}))
    chapters = crawler.get_toc(crawler.get_book(_url("官場現形記")))
    assert [c["url"] for c in chapters] == [_url("官場現形記/" + str(n)) for n in (57, 58, 59)]
    assert [c["name"] for c in chapters] == ["第五十七回", "第五十八回", "第五十九回"]


def test_public_catalogs_through_app_search_and_stream(monkeypatch):
    import app
    from server import novel_api
    client = app.app.test_client()
    sources = {s["uid"]: s for s in client.get("/api/sources").json["sources"]}
    assert all(sources[uid]["supports_search"] for uid in ("zh.wikisource.org", "www.aozora.gr.jp"))
    monkeypatch.setattr(novel_api, "_search_cache", {})
    for title, source, expected in [
            ("水浒传", "zh.wikisource.org", {"水滸傳 (70回本)", "水滸傳 (100回本)", "水滸傳 (120回本)"}),
            ("封神榜", "zh.wikisource.org", {"封神演義"}),
            ("吾輩は猫である", "www.aozora.gr.jp", {"吾輩は猫である"}),
            ("はしれめろす", "www.aozora.gr.jp", {"走れメロス"})]:
        query = {"q": title, "source": source}
        response = client.get("/api/search", query_string=query)
        assert expected <= {g["name"] for g in response.json["groups"]}
        novel_api._search_cache.clear()
        stream = client.get("/api/search/stream", query_string=query)
        events = [json.loads(line[6:]) for line in stream.get_data(as_text=True).splitlines() if line.startswith("data: ")]
        assert expected <= {g["name"] for event in events for g in event.get("groups", [])}
    all_editions = client.get("/api/search", query_string={"q": "古典小说", "source": "zh.wikisource.org"})
    from engine.adapters.wikisource import EDITIONS
    assert {g["name"] for g in all_editions.json["groups"]} == set(EDITIONS)


def test_aozora_retired_category_and_search_results():
    import app

    client = app.app.test_client()
    uid = "www.aozora.gr.jp"
    source, = (s for s in client.get("/api/explore/sources").json["sources"] if s["uid"] == uid)
    assert {c["url"] for c in source["categories"]} == {
        "catalog:updated", "catalog:kana", "catalog:translation"}
    retired = client.get("/api/explore", query_string={"source": uid, "url": "catalog:children"})
    assert retired.status_code == 502 and "分类" in retired.json["error"]
    for title in ("ごん狐", "ごんぎつね", "『少年科学探偵』序", "ポランの広場"):
        args = {"source": uid, "q": title}
        response = client.get("/api/search", query_string=args)
        assert response.status_code == 200 and response.json["groups"] == []
        stream = client.get("/api/search/stream", query_string=args)
        events = [json.loads(line[6:]) for line in stream.get_data(as_text=True).splitlines()
                  if line.startswith("data: ")]
        assert events[-1]["finished"] and not any(event.get("groups") for event in events)


def test_web_discovery_can_select_adapter_without_rule_url(reader_browser):
    from playwright.sync_api import expect
    base, page = reader_browser
    # This case exercises edition search. Visible rows also request optional
    # chapter counts; keep those network jobs out of the offline browser run.
    page.route("**/api/search-toc-count", lambda route: route.fulfill(json={"ok": False}))
    page.goto(base + "/")
    selector = page.locator("#search-source")
    selector.select_option("zh.wikisource.org", timeout=10000)
    page.locator("#search-q").fill("水浒传")
    page.locator("#btn-search").click()
    expect(page.locator("#search-results")).to_contain_text("120回本")
    expect(page.locator("#search-results")).to_contain_text("70回本")


def test_traditional_xkcd_version_identity_pagination_and_complete_static_pages(monkeypatch):
    from engine.manga.xkcd_tw import XkcdTraditional
    _load_manga_adapters()
    adapter = get_adapter('xkcd_tw')
    catalog = {str(i): dict(id=i, title=f'小熊 {i}', img_url=f'/strip/{i}.png',
                            translate_time=f'2020-03-{1 + i % 28:02}') for i in range(1, 36)}
    catalog['1'].update(caption='圖說', comment='由<a href="/x">譯者</a>補充', link='/strip/1_large.png')
    catalog['31']['template'] = 'interactive.twig'
    catalog['32']['img_url'] = '/strip/32.gif'
    catalog['33']['img_url'] = '/strip/11.png'
    catalog['34']['img_url'] = 'https://other.example/image'
    catalog['35']['id'] = 2
    monkeypatch.setattr(XkcdTraditional, '_expires', 0)
    monkeypatch.setattr(XkcdTraditional, '_catalog', {})
    calls = []
    def fetch(url, **kwargs):
        calls.append(url)
        return json.dumps(catalog)
    monkeypatch.setattr(adapter.fetcher, 'get', fetch)
    assert [c.id for c in adapter.browse('oldest')] == [str(i) for i in range(1, 31)]
    assert adapter.browse('translated').total == 30
    assert adapter.search('小熊', 2) == []
    detail = adapter.comic_info(1)
    assert [c.id for c in detail.chapters] == ['1']
    assert detail.url == 'https://xkcd.tw/1'
    assert 'https://xkcd.com/1/' in detail.description and '由譯者補充' in detail.description
    assert adapter.images(1, 1) == ['https://xkcd.tw/strip/1_large.png']
    with pytest.raises(MangaError):
        adapter.images(1, 2)
    with pytest.raises(MangaError):
        adapter.comic_info(32)
    assert calls == ['https://xkcd.tw/api/strips.json']


@pytest.mark.parametrize("reason,attempts", [("UNEXPECTED_EOF_WHILE_READING", 2),
                                             ("CERTIFICATE_VERIFY_FAILED", 1)])
def test_wikisource_interrupted_tls_read(monkeypatch, reason, attempts):
    from requests.exceptions import SSLError
    crawler = SourceCrawler(get_by_uid("zh.wikisource.org"))
    calls = []
    def read(url, **kwargs):
        calls.append((url, kwargs))
        if len(calls) == 1:
            raise SSLError(reason)
        return json.dumps({"parse": {"title": "說岳全傳", "text": "<p>目录</p>"}})
    monkeypatch.setattr(crawler.fetcher, "get", read)
    if attempts == 1:
        with pytest.raises(SSLError):
            crawler.adapter._article("說岳全傳")
    else:
        assert crawler.adapter._article("說岳全傳").text == "目录"
        assert calls[0] == calls[1]
    assert len(calls) == attempts
