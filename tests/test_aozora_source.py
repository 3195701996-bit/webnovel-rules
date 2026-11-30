from concurrent.futures import ThreadPoolExecutor

import pytest

from engine.adapters import aozora
from engine.crawler import SourceCrawler
from engine.source_mgr import get_by_uid


def test_offline_catalog_search_and_pagination():
    adapter = SourceCrawler(get_by_uid("www.aozora.gr.jp")).adapter
    book, = adapter.search("走れメロス")
    assert book["author"] == "太宰 治"
    assert adapter.search("はしれめろす")[0] == book
    first = adapter.search("夏目漱石")
    second = adapter.search("夏目 漱石", page=2)
    assert len(first) == 30 and 0 < len(second) <= 30
    assert not set(b["book_url"] for b in first).intersection(b["book_url"] for b in second)
    with pytest.raises(ValueError):
        adapter.get_book("https://www.aozora.gr.jp/other")
    with pytest.raises(ValueError):
        adapter.get_content("https://example.org/story.html#opening")


def test_sourcecrawler_keeps_sections_and_reuses_one_document(monkeypatch):
    crawler = SourceCrawler(get_by_uid("www.aozora.gr.jp"))
    book = crawler.get_book(crawler.search("吾輩は猫である")[0]["book_url"])
    assert book.to_dict()["language"] == "ja"
    markup = """<div class="main_text">序言。<h3><a id="a">上</a></h3>
      <h4><a id="b">一</a></h4><ruby><rb>猫</rb><rp>（</rp><rt>ねこ</rt><rp>）</rp></ruby>です。
      <br/>第１行。<div><h4><a id="c">二</a></h4>続きです。</div></div>
      <div class="bibliographical_information">底本情報</div>"""
    calls = []
    def get(url, **kwargs):
        calls.append(url)
        return markup
    monkeypatch.setattr(crawler.fetcher, "get", get)
    monkeypatch.setattr(aozora, "_cache", aozora.OrderedDict())
    with ThreadPoolExecutor(2) as pool:
        first, second = pool.map(lambda _: crawler.get_toc(book), range(2))
    assert first == second and [c["name"] for c in first] == ["吾輩は猫である", "上 · 一", "上 · 二"]
    assert crawler.get_content(first[0]["url"]) == "序言。"
    assert crawler.get_content(first[1]["url"]).split() == ["猫です。", "第１行。"]
    assert crawler.get_content(first[2]["url"]) == "続きです。"
    with pytest.raises(ValueError):
        crawler.get_content(first[2]["url"].split("#")[0] + "#missing")
    assert len(calls) == 1
    # A reader may reuse the document, but a new source check must contact the site.
    fresh = SourceCrawler(get_by_uid("www.aozora.gr.jp"))
    def offline(*args, **kwargs):
        raise ConnectionError("断网")
    monkeypatch.setattr(fresh.fetcher, "get", offline)
    with pytest.raises(ConnectionError, match="断网"):
        fresh.get_toc(book)


def test_empty_body_rejected_and_ruby_excluded():
    with pytest.raises(ValueError):
        aozora._sections('<div class="main_text"><h4>一</h4></div>', "本")
    assert aozora._sections('<div class="main_text"><ruby>本<rt>ほん</rt></ruby>文</div>', "作品") == {
        "opening": ("作品", "本文")}


def test_gaiji_restores_readable_text_and_keeps_fallback():
    text = ('<div class="main_text">前<img class="gaiji" src="../1-84-77.png" alt="说明"/>'
            '<img class="gaiji" src="../2-88-74.png" alt="说明"/>'
            '<img class="gaiji" src="../other.png" alt="缺字说明"/>後</div>')
    assert aozora._sections(text, "作品")["opening"][1] == "前挘譃缺字说明後"
