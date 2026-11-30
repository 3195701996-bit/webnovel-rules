from concurrent.futures import ThreadPoolExecutor
import json

import pytest

from engine.adapters import aozora
from engine.crawler import SourceCrawler
from engine.source_mgr import get_by_uid
from tools.build_aozora_catalog import catalog_rows


def row(number, codes, surname="著者", role="著者", *, publication="", title="同じ題"):
    return {"図書カードURL": f"{aozora.SITE}/cards/000001/card{number}.html",
            "XHTML/HTMLファイルURL": f"{aozora.SITE}/cards/000001/files/{number}_1.html",
            "分類番号": "NDC " + codes, "作品著作権フラグ": "なし", "作品名": title, "初出": publication,
            "副題": "", "作品名読み": "おなじだい", "役割フラグ": role, "姓": surname,
            "名": "", "XHTML/HTMLファイル最終更新日": "2020-01-01"}


def test_build_excludes_whole_cards_with_any_children_classification():
    records = [row(1, "913 923"), row(1, "913 923", "訳者", "翻訳者"),
               row(2, "K913"), row(3, "K913 K914"), row(4, "K912 K913"),
               row(5, "913 K914"), row(6, "913"), row(6, "K911", "訳者", "翻訳者")]
    for rows in (records, reversed(records)):
        kept, = catalog_rows(rows)
        assert kept["card"] == "/cards/000001/card1.html"
        assert kept["authors"] == ["著者"] and kept["translators"] == ["訳者"]
        assert "children" not in kept


def test_build_uses_first_publication_across_titles_and_contributors():
    kindergarten = "「幼稚園と家庭　毎日のお話」育英書院、1936（昭和11）年11月15日"
    records = [
        row(1, "913", title="赤い蝋燭", publication=kindergarten),
        row(2, "913", title="別の作品", publication=kindergarten),
        row(3, "913", title="赤い蝋燭", publication="「少女倶楽部」1927（昭和2）年4月～10月"),
        row(4, "913"), row(4, "913", "訳者", "翻訳者", publication="「一般誌」・「小学二年生　12巻13号」"),
        row(5, "913", title="幼稚園と家庭　毎日のお話"),
        row(6, "913", publication="「小学二年生の教育研究」"),
    ]
    for rows in (records, reversed(records)):
        assert {w["card"] for w in catalog_rows(rows)} == {
            f"/cards/000001/card{i}.html" for i in (3, 5, 6)}


@pytest.mark.parametrize("query,path,in_catalog", [
    ("赤い蝋燭", "/cards/000121/card627.html", False),
    ("木の祭り", "/cards/000121/card4724.html", False),
    ("お母さん達", "/cards/000121/card55156.html", False),
    ("南蛮秘話森右近丸", "/cards/000255/card43722.html", True),
])
def test_first_publication_in_packaged_catalog_and_normal_search(query, path, in_catalog):
    import app

    url = aozora.SITE + path
    assert aozora.is_catalog_card(url) is in_catalog
    response = app.app.test_client().get("/api/search", query_string={"q": query, "source": "www.aozora.gr.jp"})
    assert response.status_code == 200
    urls = {s["book_url"] for group in response.get_json()["groups"] for s in group["sources"]}
    assert (url in urls) is in_catalog


def test_packaged_catalog_and_browse_exclude_retired_editions():
    adapter = SourceCrawler(get_by_uid("www.aozora.gr.jp")).adapter
    retired = {aozora.SITE + path for path in (
        "/cards/000121/card628.html", "/cards/000262/card48074.html", "/cards/000081/card467.html")}
    cards, _ = aozora._catalog()
    assert retired.isdisjoint(cards)
    assert all("children" not in work for work in cards.values())
    assert adapter.browse_catalog("catalog:children", 1) == []
    for url in retired:
        with pytest.raises(ValueError):
            adapter.get_book(url)
    for key in adapter.catalog_categories:
        urls = []
        for page in range(1, len(cards) // aozora.PAGE_SIZE + 2):
            rows = adapter.browse_catalog(key, page)
            if not rows:
                break
            urls.extend(row["book_url"] for row in rows)
        allowed = {url for url, w in cards.items() if key != "catalog:translation" or w["translators"]}
        assert len(urls) == len(allowed) and set(urls) == allowed


def test_retired_card_offline_chapter_still_opens(tmp_path, monkeypatch):
    import app
    from engine.app_utils import book_key_of, cache_key_of
    from server import novel_api

    uid = "www.aozora.gr.jp"
    card = aozora.SITE + "/cards/000121/card628.html"
    chapter = aozora.SITE + "/cards/000121/files/628_14895.html#opening"
    key = book_key_of(uid, card)
    directory = tmp_path / key
    directory.mkdir()
    saved = {"book": {"name": "ごん狐", "source_uid": uid, "book_url": card},
             "chapters": [{"name": "ごん狐", "url": chapter}], "completed": [chapter]}
    state_file = directory / "_state.json"
    state_file.write_text(json.dumps(saved), encoding="utf-8")
    cache = directory / (cache_key_of(chapter) + ".cache")
    text = "ごん狐\n\n以前に保存した本文。"
    cache.write_text(text, encoding="utf-8")

    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path))
    monkeypatch.setattr(novel_api, "SourceCrawler", lambda *args: pytest.fail("离线阅读请求了书源"))
    client = app.app.test_client()
    assert client.get(f"/api/books/{key}").get_json()["done"] == 1
    opened = client.get(f"/api/books/{key}/chapter/1", query_string={"chapter_url": chapter}).get_json()
    assert opened["downloaded"] and (opened["url"], opened["content"]) == (chapter, text)
    assert json.loads(state_file.read_text()) == saved and cache.read_text() == text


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
