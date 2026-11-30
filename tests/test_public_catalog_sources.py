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
    def get(url, **kwargs):
        assert urlsplit(url).hostname == "zh.wikisource.org"
        page = parse_qs(urlsplit(url).query)["page"][0]
        return json.dumps({"parse": {"title": page, "text": "<div>" + {root: toc, chapter: content}[page] + "</div>"}})
    crawler = SourceCrawler(get_by_uid("zh.wikisource.org"))
    monkeypatch.setattr(crawler.fetcher, "get", get)
    hit, = crawler.search("罗贯中")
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
