"""Publication layout uses the retained EPUB even for books imported by older apps."""
import json
import os
from io import BytesIO

import pytest
from lxml import html
from test_epub_import import ASSET, PNG, illustrated_epub

from engine import epub_import
from engine.local_books import import_local_novel
from server import novel_api


@pytest.fixture
def publication(tmp_path, monkeypatch):
    from app import app

    books = tmp_path / "books"
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(books))
    opf = """<package><metadata><title>航海原注</title></metadata><manifest>
        <item id="main" href="t.xhtml" media-type="application/xhtml+xml"/>
        <item id="appendix" href="end.xhtml" media-type="application/xhtml+xml"/>
        <item id="notes" href="notes.xhtml" media-type="application/xhtml+xml"/>
        <item id="nav" href="toc" media-type="application/xhtml+xml" properties="nav"/>
        <item id="pic" href="notes.png" media-type="image/png"/>
        <item id="style" href="book.css" media-type="text/css"/>
        </manifest><spine><itemref idref="main"/><itemref idref="appendix"/></spine></package>"""
    raw = illustrated_epub(extra={
        "Book/book.opf": opf, "Book/notes.png": PNG,
        "Book/book.css": "body {line-height:1.5} #two {text-align:center} .verse {text-indent:2em}",
        "Book/t.xhtml": """<html><head><link rel="stylesheet" href="book.css"/></head>
            <body><p>序言。</p><h2 id="one">同题</h2><p>初测。</p>
            <h2 id="two">同题</h2><p class="verse" id="second">
            复核 <ruby>潮<rt>cháo</rt></ruby><a role="doc-noteref" href="notes.xhtml#n">注一</a></p>
            <a href="notes.xhtml#dupe">重名注</a><a href="notes.xhtml#lost">失落注</a>
            <a href="https://outside.example/">书商</a></body></html>""",
        "Book/notes.xhtml": """<html><body><aside id="n">两次测量的说明。
            <img src="notes.png" alt="潮位图"/><a role="doc-backlink" href="t.xhtml#second">返回</a></aside>
            <p id="dupe">初稿</p><p id="dupe">校订</p></body></html>""",
    })
    key = import_local_novel(books, "航海原注.epub", BytesIO(raw))["key"]
    data = json.loads((books / key / "_state.json").read_text())
    client = app.test_client()

    def get(**query):
        return client.get(f"/api/books/{key}/publisher-layout", query_string=query)

    return get, client, books / key, data["chapters"]


def target(el):
    return {"document": el.get("data-document"), "anchor": el.get("data-anchor")}


def test_split_chapters_keep_exact_edition_note_and_backlink(publication, monkeypatch):
    get, client, directory, chapters = publication
    read = []
    real = epub_import._spine_sections

    def record(archive, entry, *args):
        read.append(entry[0])
        return real(archive, entry, *args)

    monkeypatch.setattr(epub_import, "_spine_sections", record)
    before = (directory / "_state.json").read_bytes()
    page = get(chapter_url=chapters[2]["url"]).json
    assert read == ["Book/t.xhtml"], "首次打开不能预读后续文档"
    doc = html.fromstring(page["html"])
    assert doc.get_element_by_id(page["anchor"]).text == "同题"
    assert get(chapter_url=chapters[1]["url"]).json["anchor"] != page["anchor"]
    assert doc.xpath("string(//ruby/rt)") == "cháo"
    assert "#" + page["anchor"] + "{text-align:center}" in page["css"]
    assert not doc.xpath('//a[text()="书商"]/@href')
    assert not (directory / "assets").exists() or not any((directory / "assets").iterdir())
    link = doc.xpath('//a[@data-kind="note"]')[0]
    note = get(**target(link)).json
    assert note["document"] != page["document"] and note["chapter_url"] == ""
    rendered = html.fromstring(note["html"]).get_element_by_id(note["anchor"])
    assert "两次测量" in rendered.text
    assert client.get(rendered.xpath(".//img/@src")[0]).data == PNG
    back = get(**target(rendered.xpath('.//a[@data-kind="backlink"]')[0])).json
    assert back["chapter_url"] == chapters[2]["url"]
    assert html.fromstring(back["html"]).get_element_by_id(back["anchor"]).text.strip() == "复核"
    assert read == ["Book/t.xhtml"]
    assert (directory / "_state.json").read_bytes() == before
    for caption in ("重名注", "失落注"):
        assert get(**target(doc.xpath(f'//a[text()="{caption}"]')[0])).status_code == 409


def test_missing_or_replaced_original_never_reuses_cached_publication(publication):
    get, _, directory, chapters = publication
    chapter = chapters[0]["url"]
    assert get(chapter_url=chapter).status_code == 200
    assert get(chapter_url=chapter, document="other").status_code == 400
    assert get(chapter_url="urn:webnovel:local:another:1").status_code == 409
    path = directory / "original.epub"
    stat = path.stat()
    buf = bytearray(path.read_bytes())
    buf[0] ^= 1
    path.write_bytes(buf)
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert get(chapter_url=chapter).status_code == 409
    path.unlink()
    assert get(chapter_url=chapter).status_code == 404


def test_legacy_illustration_language_and_optional_damaged_note_art(tmp_path, monkeypatch):
    from app import app

    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path))
    raw = illustrated_epub(extra={
        "Book/t.xhtml": """<html xml:lang="ja"><head><style>
            html > body {line-height:1.75}
            @media (min-width: 40em) { .verse {margin-left:2em} }
            </style></head><body><p id="one">本文</p><img src="图.png" alt="灯台"/>
            <p><a role="doc-noteref" href="end.xhtml#n">注</a></p></body></html>""",
        "Book/end.xhtml": """<html xmlns:epub="http://www.idpf.org/2007/ops"><body><p>あとがき</p>
            <aside id="n" epub:type="footnote" hidden="hidden">補足
            <img src="missing.png" alt="付図"/><a href="../../../outside">参照</a></aside></body></html>""",
    })
    key = import_local_novel(tmp_path, "灯台.epub", BytesIO(raw))["key"]
    directory = tmp_path / key
    state = json.loads((directory / "_state.json").read_text())
    client = app.test_client()
    endpoint = f"/api/books/{key}/publisher-layout"
    page = client.get(endpoint, query_string={"chapter_url": state["chapters"][0]["url"]}).json
    root = html.fromstring(page["html"])
    assert root.get("lang") == "ja"
    assert ".epub-body{line-height:1.75}" in page["css"]
    assert "@media (min-width: 40em){.verse{margin-left:2em}}" in page["css"]
    assert root.xpath("//img/@src") == [f"/api/books/{key}/assets/{ASSET}"]
    assert client.get(root.xpath("//img/@src")[0]).data == PNG
    note = client.get(endpoint, query_string=target(root.xpath('//a[@role="doc-noteref"]')[0])).json
    aside = html.fromstring(note["html"]).get_element_by_id(note["anchor"])
    assert aside.get("role") == "doc-footnote" and "補足" in aside.text
    assert aside.xpath(".//img/@alt") == ["付図"] and not aside.xpath(".//img/@src|.//a/@href")
