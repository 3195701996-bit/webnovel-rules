"""Wikisource directory layouts and excerpts from the three added editions."""
import json
import os
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

import pytest

from engine.crawler import SourceCrawler
from engine.source_mgr import get_by_uid

UID = "zh.wikisource.org"
BOOKS = [
    ("三俠五義", "三侠五义", "石玉昆"),
    ("綠野仙蹤", "绿野仙踪", "李百川"),
    ("好逑傳", "好逑传", "名教中人"),
]
# Official subpage, chapter number, caption and a passage unique to this sample.
SAMPLES = {
    "三俠五義": [
        ("第001回", "第一回", "設陰謀臨產換太子　奮俠義替死救皇娘", "話說宋朝自陳橋兵變"),
        ("第060回", "第六十回", "紫髯伯有意除馬剛　丁兆蘭無心遇莽漢", "且說包興在湯圓鋪內問張老兒"),
        ("第120回", "第一百二十回", "安定軍山同歸大道　功成湖北別有收緣", "且說鍾雄聽智化之言"),
    ],
    "綠野仙蹤": [
        ("01", "第一回", "陸都管輔孤忠幼主　冷于冰下第產麟兒", "且說明朝嘉靖年間"),
        ("50", "第五十回", "傳情書幫閑學說客　入欲網癡子聽神龜", "話說金鐘兒、苗禿等吃罷早飯"),
        ("100", "第一百回", "八景宮師徒參教主　鳴鶴洞歌舞宴群仙", "話說火龍真人領了于冰"),
    ],
    "好逑傳": [
        ("第一回", "第一回", "省鳳城俠憐鴛侶苦", "話說前朝北直隸大名府"),
        ("第九回", "第九回", "虛捏鬼哄佳人徒使佳人噴飯", "話說鐵公子被李太公胡廝賴纏住了"),
        ("第十八回", "第十八回", "驗明完璧始成名教終好逑", "話說鐵英父子、水居一父女"),
    ],
}


def wiki_url(page):
    return "https://zh.wikisource.org/wiki/" + quote(page.replace(" ", "_"))


@pytest.fixture
def crawler():
    return SourceCrawler(get_by_uid(UID))


@pytest.mark.parametrize("title,alias,author", BOOKS)
def test_search_and_book_identity(crawler, title, alias, author):
    for query, field in [(title, "name"), (alias, "name"), (author, "author")]:
        hit, = crawler.search(query)
        assert (hit["name"], hit["source_uid"], hit["book_url"]) == (title, UID, wiki_url(title))
        assert hit["catalog_match"] == field
    book = crawler.get_book(hit["book_url"])
    assert (book.name, book.author, book.toc_url) == (title, author, wiki_url(title))
    assert hit["book_url"] in {row["book_url"] for row in crawler.adapter.browse_catalog("catalog:all", 1)}
    assert crawler.search(alias, page=2) == []


def test_water_margin_search_keeps_edition_groups():
    from app import app

    result = app.test_client().get("/api/search", query_string={"q": "水浒传", "source": UID})
    assert result.status_code == 200
    groups = result.get_json()["groups"]
    expected = [f"水滸傳 ({count}回本)" for count in (70, 100, 120)]
    assert sorted(group["name"] for group in groups) == sorted(expected)
    for group in groups:
        assert {s["book_url"] for s in group["sources"]} == {wiki_url(group["name"])}


def requested_page(url):
    parts = urlsplit(url)
    assert (parts.scheme, parts.netloc, parts.path) == ("https", UID, "/w/api.php")
    return parse_qs(parts.query)["page"][0]


@pytest.mark.parametrize("title", SAMPLES)
def test_directory_layout_and_content_cleanup(crawler, monkeypatch, title):
    pages = {}
    rows = []
    for child, number, caption, passage in SAMPLES[title]:
        page = f"{title}/{child}"
        link = f'<a title="{page}" href="{urlsplit(wiki_url(page)).path}">'
        if title == "三俠五義":
            rows.append(f"<tr><td>{link}{number}</a></td><td>{link}{caption}</a></td></tr>")
        elif title == "好逑傳":
            rows.append(f"<li>{link}{number}</a>　{caption}</li>")
        else:
            rows.append(f"<li>{link}{number}　{caption}</a></li>")
        pages[page] = (f'<div id="headerContainer"><p>上一回</p></div><p>{passage}</p>'
                       '<div class="ws-noexport"><p>廣告</p></div>'
                       '<div class="licenseContainer"><p>Public domain</p></div>')
    tag = "table" if title == "三俠五義" else "ul"
    pages[title] = f"<{tag}>{''.join(rows)}</{tag}>"

    def read(url, **kwargs):
        page = requested_page(url)
        return json.dumps({"parse": {"title": page, "text": f"<div>{pages[page]}</div>"}})

    monkeypatch.setattr(crawler.fetcher, "get", read)
    toc = crawler.get_toc(crawler.get_book(wiki_url(title)))
    for row, (child, number, caption, passage) in zip(toc, SAMPLES[title], strict=True):
        assert row == {"name": number + "　" + caption, "url": wiki_url(f"{title}/{child}")}
        assert crawler.get_content(row["url"]) == passage


@pytest.mark.skipif(not os.getenv("WIKISOURCE_SNAPSHOTS"), reason="需要官方 parse JSON 响应目录")
@pytest.mark.parametrize("title,children", [
    ("三俠五義", [f"第{i:03}回" for i in range(1, 121)]),
    ("綠野仙蹤", [f"{i:02}" for i in range(1, 101)]),
    ("好逑傳", [f"第{n}回" for n in (
        "一", "二", "三", "四", "五", "六", "七", "八", "九", "十",
        "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八",
    )]),
])
def test_recorded_official_directory_and_sample_bodies(crawler, monkeypatch, title, children):
    snapshots = Path(os.environ["WIKISOURCE_SNAPSHOTS"])

    def read(url, **kwargs):
        page = requested_page(url)
        return (snapshots / (page.replace("/", "--") + ".json")).read_text(encoding="utf-8")

    monkeypatch.setattr(crawler.fetcher, "get", read)
    hit, = crawler.search(title)
    toc = crawler.get_toc(crawler.get_book(hit["book_url"]))
    assert [row["url"] for row in toc] == [wiki_url(f"{title}/{child}") for child in children]
    for index, (_, number, caption, passage) in zip((0, len(toc) // 2 - 1, -1), SAMPLES[title], strict=True):
        row = toc[index]
        assert row["name"].split() == [number, *caption.split()]
        body = crawler.get_content(row["url"])
        assert passage in body and len(body.strip()) > 1000
        assert all(noise not in body for noise in ("Public domain", "上一回", "下一回", "廣告", "点击下载"))
