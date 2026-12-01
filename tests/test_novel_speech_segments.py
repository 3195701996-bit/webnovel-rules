import json
from io import BytesIO

from test_epub_import import illustrated_epub
from test_short_chapters_web import write_book

from engine.app_utils import cache_key_of
from engine.local_books import import_local_novel
from server import novel_api


def speech_epub():
    return illustrated_epub(extra={
        "Book/book.opf": """<package><metadata><title>潮位校勘</title></metadata><manifest>
            <item id="t" href="t.xhtml" media-type="application/xhtml+xml"/>
            <item id="end" href="end.xhtml" media-type="application/xhtml+xml"/>
            <item id="notes" href="notes.xhtml" media-type="application/xhtml+xml"/>
            </manifest><spine><itemref idref="end"/><itemref idref="t"/></spine></package>""",
        "Book/t.xhtml": """<html xmlns:epub="http://www.idpf.org/2007/ops"><body>
            <h2>潮汐</h2><p>岸线<span epub:type="pagebreak" title="第 32 页">32</span>在此。</p>
            <p>落潮<a role="doc-noteref" href="notes.xhtml#fn">①</a>后测量。</p>
            <img src="图.png" alt="标尺上的水线"/><img src="图.png" alt=""/>
            <aside epub:type="footnote"><p>编者原注<a role="doc-backlink" href="#">↩</a></p></aside>
            <p>最后一段。<span role="doc-pagebreak" aria-label="第 33 页"/></p></body></html>""",
        "Book/notes.xhtml": """<html><body><aside role="doc-footnote" hidden="hidden">
            <span id="fn"/>潮差即水位差。<a role="doc-backlink" href="t.xhtml">返回</a>
            </aside></body></html>""",
    })


def test_legacy_import_has_selectable_roles_without_changing_reader_coordinates(tmp_path, monkeypatch):
    from app import app

    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path))
    key = import_local_novel(tmp_path, "潮位校勘.epub", BytesIO(speech_epub()))["key"]
    underlying = tmp_path / key / "_state.json"
    before = underlying.read_bytes()
    client = app.test_client()
    base = "/api/books/" + key
    chapter = client.get(base + "/chapter/2").json
    params = {"chapter_url": chapter["url"], "revision": chapter["revision"]}
    endpoint = base + "/speech-segments"
    response = client.get(endpoint, query_string=params)
    assert response.status_code == 200, response.json
    model = response.json
    assert model["source"] == "publication"
    assert model["chapter_url"] == chapter["url"] and model["revision"] == chapter["revision"]
    paragraphs = model["paragraphs"]
    assert len(paragraphs) == 6
    assert paragraphs[0] == [{"role": "text", "text": "岸线"}, {"role": "page", "text": "第 32 页"},
                             {"role": "text", "text": "在此。"}]
    assert paragraphs[1] == [{"role": "text", "text": "落潮"}, {"role": "note", "text": "潮差即水位差。"},
                             {"role": "text", "text": "后测量。"}]
    assert paragraphs[2:5] == [[{"role": "image", "text": "标尺上的水线"}], [],
                               [{"role": "note", "text": "编者原注"}]]
    assert paragraphs[5][-1] == {"role": "page", "text": "第 33 页"}
    assert underlying.read_bytes() == before
    cache = underlying.parent / (cache_key_of(chapter["url"]) + ".cache")
    cache.write_text("潮汐\n校订后的新段落。", encoding="utf-8")
    assert client.get(endpoint, query_string=params).status_code == 409
    params["revision"] = client.get(base + "/chapter/2").json["revision"]
    revised = client.get(endpoint, query_string=params).json
    assert revised["source"] == "cached-text" and revised["paragraphs"] == [[{"role": "text", "text": "校订后的新段落。"}]]
    assert json.loads(before)["chapters"][1]["url"] == params["chapter_url"]


def test_normal_download_read_and_stale_url_and_missing_book(tmp_path, monkeypatch):
    from app import app

    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path))
    write_book(tmp_path, "survey", "复查笔记", [("第一章", "23\n〔插图 12〕\n记录潮位。")])
    client = app.test_client()
    data = client.get("/api/books/survey/chapter/1").json
    endpoint = "/api/books/survey/speech-segments"
    query = {"chapter_url": data["url"], "revision": data["revision"]}
    assert client.get(endpoint, query_string=query).json["paragraphs"] == [
        [{"role": "text", "text": "23"}], [{"role": "image", "text": "测线示意图"}],
        [{"role": "text", "text": "记录潮位。"}]]
    assert client.get(endpoint, query_string={**query, "chapter_url": "older-url"}).status_code == 409
    assert client.get(endpoint, query_string={"chapter_url": data["url"]}).status_code == 400
    assert client.get("/api/books/missing/speech-segments", query_string=query).status_code == 404
