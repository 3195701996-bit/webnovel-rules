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


def test_peppercarrot_translations_keep_distinct_pages_and_ids(monkeypatch):
    from engine.manga.peppercarrot import PepperCarrot
    _load_manga_adapters()
    src = get_adapter("peppercarrot")
    monkeypatch.setattr(PepperCarrot, "_expires", 0)
    monkeypatch.setattr(PepperCarrot, "_catalog", {})
    index = [
        {"name": "ep11_Magic", "total_pages": 2, "translated_languages": ["fr"]},
        {"name": "ep02_Rain", "total_pages": 2, "translated_languages": ["cn", "en"]},
    ]
    urls = [f"{src.base}/0_sources/ep02_Rain/low-res/cn_Pepper-and-Carrot_by-David-Revoy_E02P{i:02}.{ext}"
            for i, ext in enumerate(["jpg", "gif", "jpg"])]
    pages = [urls[2], urls[0], urls[1], urls[0].replace("/cn_", "/en_")]
    def get(path):
        if path.endswith("episodes.json"):
            return json.dumps(index)
        if path.endswith("index.html"):
            return '<a href="/cn/webcomic/ep02_Rain.html">第2集：雨</a>'
        assert path == "/cn/webcomic/ep02_Rain.html"
        return "<main>" + "".join(f'<img src="{u}">' for u in pages) + "</main>"
    monkeypatch.setattr(src, "_get", get)
    assert [row.id for row in src.search("小辣椒")] == ["cn"]
    assert not src.search("小辣椒", page=2)
    assert src.browse("en")[0].id == "en"
    assert not src.browse("en", page=2)
    detail = src.comic_info("cn")
    assert [(c.id, c.name) for c in detail.chapters] == [("2", "第2集：雨")]
    assert src.images("cn", "2") == urls
    with pytest.raises(MangaError, match="译本"):
        src.images("cn", "11")
    pages.remove(urls[1])
    with pytest.raises(MangaError, match="页数不符"):
        src.images("cn", "2")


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
    assert len(all_editions.json["groups"]) == 21


def test_web_discovery_can_select_adapter_without_rule_url(reader_browser):
    from playwright.sync_api import expect
    base, page = reader_browser
    page.goto(base + "/")
    selector = page.locator("#search-source")
    selector.select_option("zh.wikisource.org", timeout=10000)
    page.locator("#search-q").fill("水浒传")
    page.locator("#btn-search").click()
    expect(page.locator("#search-results")).to_contain_text("120回本")
    expect(page.locator("#search-results")).to_contain_text("70回本")


def test_wukong_categories_keep_book_and_page_identity(monkeypatch, reader_browser):
    from playwright.sync_api import expect
    from engine.manga.wukong import WukongFriends
    _load_manga_adapters()
    ad = get_adapter("wukong_friends")
    monkeypatch.setattr(WukongFriends, "_expires", 0)
    monkeypatch.setattr(WukongFriends, "_catalog", {})
    homepage = """<article data-book data-theme="math" data-age="60" data-friend="sandy" data-search="桃子 peaches">
        <a class="cover"><img src="../covers/tens.jpg"></a><p class="tag">2 页 · 绘本</p>
        <h3><a href="books/tens/index.html">十个装一袋</a></h3><p>分桃子</p></article>"""
    images = ["https://phg1024.github.io/wukong-and-friends-releases/reader/" + name for name in ("b.webp", "a.webp")]
    responses = {ad.home: homepage}
    link = ad.home + "books/tens/index.html"
    def set_pages(urls):
        responses[link] = f'<link rel="canonical" href="{link}"><script id="reader-data" type="application/json">' + json.dumps(
            dict(pages=[dict(src=u) for u in urls])) + '</script>'
    set_pages(images)
    monkeypatch.setattr(ad.fetcher, "get", lambda url, **kwargs: responses[url])
    for query in ("Peaches", "十个", "沙僧"):
        assert ad.search(query)[0].id == "tens"
    for category in ("theme-math", "friend-sandy", "age-60"):
        page = ad.browse(category)
        assert page.total == 1 and page[0].title == "十个装一袋" and not ad.browse(category, 2)
    assert not ad.browse("theme-sports")
    detail = ad.comic_info("tens")
    assert detail.url == link and detail.author == "Peihong Guo" and "CC BY-NC-ND" in detail.sub_title
    assert detail.chapters[0].id == "tens" and ad.images("tens", "tens") == images
    with pytest.raises(MangaError):
        ad.images("tens", "other")
    responses[link] = responses[link].replace("/books/tens/", "/books/other/")
    with pytest.raises(MangaError, match="另一本"):
        ad.images("tens", "tens")
    for bad in (images[:1], [images[0], "https://other.example/cover.jpg"]):
        set_pages(bad)
        with pytest.raises(MangaError):
            ad.images("tens", "tens")

    base, page = reader_browser
    page.set_viewport_size({"width": 390, "height": 820})
    page.goto(base + "/manga")
    page.get_by_role("button", name="分类", exact=True).click()
    page.get_by_role("button", name=ad.name).click()
    page.get_by_role("button", name="学数学", exact=True).click()
    expect(page.locator("#browse-results")).to_contain_text("十个装一袋")
    expect(page.get_by_role("button", name="4岁", exact=True)).to_be_hidden()
    page.get_by_role("button", name="返回分类").click()
    page.get_by_role("button", name="体育运动").click()
    expect(page.locator("#browse-status")).to_have_text("该分类暂无漫画")
    expect(page.locator("#browse-results")).not_to_contain_text("十个装一袋")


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
