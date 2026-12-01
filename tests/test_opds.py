from contextlib import contextmanager
from io import BytesIO
import json

import pytest

from engine import opds
from test_cbz_import import archive, png
from test_epub_import import illustrated_epub


ROOT = "https://books.example/catalog/"
GROUP = ROOT + "classics"


@pytest.fixture
def catalog(isolated_comic_library, monkeypatch):
    from server import novel_api
    client, directory = isolated_comic_library
    books = directory / "books"
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(books))
    files = [
        {"href": "novel", "length": 1572864, "rel": opds.ACQUIRE + "/open-access", "type": "application/epub+zip"},
        {"href": "sample", "rel": opds.ACQUIRE + "/sample", "type": "text/plain"},
        {"href": "paid", "rel": opds.ACQUIRE + "/buy", "type": "application/epub+zip"},
    ]
    group = {"metadata": {"title": "古典选读"},
             "links": [{"rel": "search", "href": "find{?query,title,author}", "templated": True},
                       {"rel": "next", "href": "page2"}],
             "facets": [{"metadata": {"title": "排序"}, "links": [
                 {"rel": "self", "title": "原顺序", "href": "classics"},
                 {"title": "按题名", "href": "sorted"}]}],
             "publications": [{"metadata": {"title": "作品甲", "author": [{"name": "作者甲"}],
                             "language": ["zh", "ja"], "description": "<p>故事开篇</p><p>另有插图。</p>"}, "links": files},
                              {"metadata": {"title": "作品乙"}, "links": [
                                  {"href": "comic", "rel": opds.ACQUIRE, "type": "application/vnd.comicbook+zip"}]}]}
    atom = '<feed xmlns="http://www.w3.org/2005/Atom" xml:base="../catalog/"><title>书目</title>' \
           '<entry><title>选读</title><link rel="http://opds-spec.org/subsection" href="classics" ' \
           'type="application/atom+xml"/></entry></feed>'
    image = png("blue")
    resources = {ROOT: ("application/atom+xml", atom.encode()),
                 GROUP: ("application/opds+json", json.dumps(group).encode()),
                 ROOT + "sorted": ("application/opds+json", json.dumps(group).encode()),
                 ROOT + "novel": ("application/epub+zip", illustrated_epub()),
                 ROOT + "comic": ("application/vnd.comicbook+zip", archive([("1.png", image)])),
                 ROOT + "sample": ("text/plain", "试读正文".encode()),
                 ROOT + "bad": ("application/octet-stream", b"<!DOCTYPE html><html>Login</html>")}
    calls = []

    @contextmanager
    def fetch(url, limit, seconds):
        calls.append(url)
        if url not in resources:
            raise opds.CatalogUnavailable("上游书目暂时不可用")
        ct, data = resources[url]
        yield url, ct, BytesIO(data)

    monkeypatch.setattr(opds, "CATALOGS", [dict(title="测试书库", url=ROOT)])
    monkeypatch.setattr(opds, "resource", fetch)
    return client, calls, resources, image


def test_books_are_downloaded_only_after_selection(catalog):
    client, calls, resources, image = catalog
    def browse(**payload):
        return client.post("/api/opds/browse", json=payload)
    def acquire(book, file):
        return client.post("/api/opds/import", json={**file, "title": book["title"]})
    nav = browse(url=ROOT).json["sections"][0]["navigation"]
    assert nav == [dict(title="选读", url=GROUP)]
    feed = browse(url=nav[0]["url"]).json
    a, b = feed["sections"][0]["books"]
    assert a["author"] == "作者甲" and [f["sample"] for f in a["files"]] == [False, True]
    assert a["files"][0]["bytes"] == 1572864 and a["files"][0]["size_label"] == "1.5 MiB"
    assert "size_label" not in a["files"][1]
    assert calls == [ROOT, GROUP]
    find = opds.search_url(feed["search"], "甲 & 乙")
    resources[find] = resources[GROUP]
    assert browse(url=feed["search"], query="甲 & 乙").status_code == 200
    assert calls[-1] == find and "%26" in find
    assert feed["pages"] == [dict(title="下一页", url=ROOT + "page2")]
    assert browse(url=feed["pages"][0]["url"]).status_code == 502
    novel = acquire(a, a["files"][0])
    assert novel.status_code == 201 and acquire(a, a["files"][0]).status_code == 200
    n = "/api/books/" + novel.json["key"]
    assert "图后文字" in client.get(n + "/chapter/1").json["content"]
    assert "故事结束" in client.get(n + "/chapter/3").json["content"]
    comic = acquire(b, b["files"][0])
    assert comic.status_code == 201 and acquire(b, b["files"][0]).json["created"] is False
    c = "/api/manga/local_cbz/" + comic.json["key"]
    ch = client.get(c).json["chapters"][0]["id"]
    pages = client.get(c + "/chapter/" + ch + "/urls?catalog=local").json
    assert client.get(pages["images"][0]["url"]).data == image
    assert client.post("/api/opds/import", json=dict(url=ROOT+"bad", format="txt")).status_code == 400
    assert client.get(n + "/original").data == resources[ROOT + "novel"][1]


def test_public_feed_handles_invalid_links_and_xml():
    assert opds.address("", "http://127.0.0.1/feed") == ""
    assert opds.address("", "https://name:pass@books.example/feed") == ""
    assert opds.address("https://wolnelektury.pl/opds/", "http://wolnelektury.pl/file") == "https://wolnelektury.pl/file"
    assert opds.address(ROOT, "http://other.example/file") == "http://other.example/file"
    assert not opds.search_url(ROOT + "?q={searchTerms}&action={unknown}", "book")
    for body in (b"<!DOCTYPE feed><feed xmlns='http://www.w3.org/2005/Atom'/>", b"<html/>", b'{}'):
        with pytest.raises(ValueError):
            opds.read_feed(body, ROOT)
    assert opds.search_url(ROOT + "find/{searchTerms}", "a/b") == ROOT + "find/a%2Fb"


def test_online_comic_uses_publisher_rating_before_staging_pages(catalog, monkeypatch):
    from pathlib import Path
    from server import manga_api
    client, _, resources, image = catalog
    url = ROOT + "survey"
    def submit(declaration):
        xml = ('<ComicInfo xmlns:x="urn:local:notes"><Title>港口测绘图</Title>'
               '<Genre>Early Childhood</Genre>' + declaration + '</ComicInfo>')
        raw = archive([("测绘资料/COMICINFO.XML", xml), ("测绘资料/01.png", image)])
        resources[url] = ("application/vnd.comicbook+zip", raw)
        return client.post("/api/opds/import", json=dict(url=url, format="cbz", title="航道测绘资料"))

    with monkeypatch.context() as denied:
        denied.setattr(manga_api, "import_cbz_stream", lambda *args: pytest.fail("began staging a withdrawn edition"))
        result = submit("<AgeRating>Early Childhood</AgeRating>")
        assert result.status_code == 400 and "低龄" in result.json["error"]
    assert not Path(manga_api.MANGA_LIBRARY_FILE).exists()
    assert not Path(manga_api.MANGA_FAV_FILE).exists()
    for marker in ("", "<x:AgeRating>Early Childhood</x:AgeRating>", "<AgeRating>Teen</AgeRating>",
                   "<AgeRating>Kids to Adults</AgeRating>", "<AgeRating>Everyone</AgeRating>"):
        result = submit(marker)
        assert result.status_code == 201, result.json
        detail = client.get("/api/manga/local_cbz/" + result.json["key"]).json
        assert detail["title"] == "港口测绘图" and len(detail["chapters"]) == 1


def test_mobile_web_catalog_to_offline_reader(catalog, reader_browser):
    from playwright.sync_api import expect
    _, calls, _, _ = catalog
    base, page = reader_browser
    page.set_viewport_size({"width": 390, "height": 720})
    page.goto(base + "/library")
    page.get_by_role("link", name="在线书目").click()
    page.get_by_role("link", name="测试书库").click()
    page.get_by_role("link", name="选读").click()
    expect(page.get_by_text("作品甲")).to_be_visible()
    expect(page.get_by_text("作者甲 · 中文、日语")).to_be_visible()
    expect(page.get_by_text("故事开篇", exact=False)).to_be_hidden()
    page.get_by_text("作品简介", exact=True).click()
    expect(page.get_by_text("故事开篇", exact=False)).to_be_visible()
    page.get_by_text("作品简介", exact=True).click()
    expect(page.get_by_text("故事开篇", exact=False)).to_be_hidden()
    assert calls == [ROOT, GROUP]
    expect(page.get_by_role("link", name="按题名")).to_be_hidden()
    page.get_by_text("筛选与排序").click()
    assert page.get_by_role("link", name="原顺序").get_attribute("aria-current") == "true"
    page.get_by_role("link", name="按题名").click()
    expect(page.get_by_text("作品甲")).to_be_visible()
    page.get_by_role("button", name="加入书架 · EPUB · 1.5 MiB", exact=True).click()
    page.get_by_role("link", name="打开作品").click()
    page.locator("#read-btn").click()
    expect(page.locator("#paper")).to_contain_text("图后文字")
    assert calls == [ROOT, GROUP, ROOT + "sorted", ROOT + "novel"]


def test_atom_opensearch_fetches_descriptor_only_on_search(catalog):
    client, calls, resources, _ = catalog
    kind, original = resources[ROOT]
    search = b'<link rel="search" type="application/opensearchdescription+xml" href="opensearch.xml"/>'
    resources[ROOT] = kind, original.replace(b"</feed>", search + b"</feed>")
    descriptor = ROOT + "opensearch.xml"
    resources[descriptor] = ("application/xml", b'<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">'
                             b'<Url type="text/html" template="https://site.example/{searchTerms}"/>'
                             b'<Url type="application/atom+xml" template="buscar?q={searchTerms}&amp;author={atom:author}&amp;translator={atom:contributor}&amp;title={atom:title}&amp;lang={language?}"/>'
                             b'</OpenSearchDescription>')
    query = ROOT + "buscar?q=a%2Fb"
    resources[query] = resources[GROUP]
    feed = client.post("/api/opds/browse", json={"url": ROOT}).json
    assert calls == [ROOT] and feed["search"] == descriptor
    result = client.post("/api/opds/browse", json={"url": descriptor, "query": "a/b"})
    assert result.status_code == 200 and calls == [ROOT, descriptor, query]


@pytest.mark.parametrize(("kind", "markup", "expected"), [
    ("text", "字面 &lt;tag&gt; 与 2 &lt; 3", "字面 <tag> 与 2 < 3"),
    ("html", "&lt;p&gt;上卷&lt;/p&gt;&lt;script&gt;隐藏&lt;/script&gt;&lt;p&gt;下卷&lt;/p&gt;", "上卷\n下卷"),
    ("xhtml", '<h:div><h:p>上卷</h:p><h:script>隐藏</h:script><h:p>下卷</h:p></h:div>', "上卷\n下卷"),
])
def test_atom_publication_languages_and_synopsis(kind, markup, expected):
    feed = f"""<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="en"
        xmlns:d="http://purl.org/dc/terms/" xmlns:h="http://www.w3.org/1999/xhtml"><entry>
        <title>作品</title><d:language>zh-Hant</d:language><d:language>ja</d:language>
        <summary type="{kind}">{markup}</summary></entry><entry><title>未知语种</title>
        <content src="https://example.org/article"/></entry></feed>"""
    a, b = opds.read_feed(feed.encode(), ROOT)["sections"][0]["books"]
    assert a["description"] == expected
    assert a["languages"] == ["zh-Hant", "ja"]
    assert "description" not in b and "languages" not in b
