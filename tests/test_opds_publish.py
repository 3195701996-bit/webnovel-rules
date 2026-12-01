"""#085: independent owner and reader sessions over in-process WSGI, with local synthetic books."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from urllib.parse import urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from test_cbz_import import archive, png
from werkzeug.test import Client

from engine import opds
from engine.app_utils import book_key_of, cache_key_of
from engine.epub_export import EpubWriter
from server import novel_api, state

API = "/api/opds/publish"
FEED = "/opds/library"
ATOM = "{http://www.w3.org/2005/Atom}"


@pytest.fixture
def library(isolated_comic_library, monkeypatch):
    owner, root = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(root))
    for mod in (state, novel_api):
        monkeypatch.setattr(mod, "BOOKS_DIR", str(root / "books"))
    return owner, root


def status(owner, **query):
    response = owner.get(API, query_string=query)
    assert response.status_code == 200 and response.cache_control.no_store
    value = response.json
    assert value["ok"] and "password" not in value
    assert (value["username"], value["feed_url"]) == ("reader", FEED)
    return value


def save(owner, selected, enabled=True, **kwargs):
    before = status(owner)
    response = owner.post(API, json=dict(revision=before["revision"], selected=selected, enabled=enabled, **kwargs))
    assert response.status_code == 200 and response.cache_control.no_store, response.json
    after = status(owner)
    assert before["revision"] != response.json["revision"] == after["revision"]
    assert after["selected"] == selected and after["enabled"] is enabled
    return response.json


def links(reader, password):
    response = reader.get(FEED, auth=("reader", password))
    assert response.status_code == 200 and response.cache_control.no_store
    assert response.content_type == "application/atom+xml;profile=opds-catalog;kind=acquisition"
    root = ET.fromstring(response.data)
    assert root.tag == ATOM + "feed"
    assert {n.get("rel") for n in root.findall(ATOM + "link")} >= {"self", "start"}
    result = {}
    for entry in root.findall(ATOM + "entry"):
        assert all(entry.findtext(ATOM + n) for n in ("title", "id", "updated", "content"))
        link, = entry.findall(ATOM + "link")
        assert link.get("rel") == "http://opds-spec.org/acquisition"
        href = link.get("href")
        assert re.fullmatch(r"/opds/library/[0-9a-f]{64}\.(epub|txt|cbz)", href)
        result[href.split("/")[-1].split(".")[0]] = href
    # Let the existing OPDS consumer independently discover each directly downloadable file.
    parsed = opds.read_feed(response.data, "https://publisher.example/opds/library")
    files = [urlsplit(f["url"]).path for section in parsed["sections"] for book in section["books"] for f in book["files"]]
    assert sorted(files) == sorted(result.values())
    return result


def test_real_acquisitions_are_scoped_to_exact_edition_and_local_content(library):
    from app import app
    owner, root = library
    reader = app.test_client(use_cookies=False)
    assert not status(owner)["enabled"] and reader.get(FEED).status_code == 404
    txt = "海图的旧版记录。".encode("gb18030")
    other = "海图的新版记录。".encode()
    document = BytesIO()
    with ZipFile(document, "w") as container:
        writer = EpubWriter(container, language="zh")
        writer.chapter("岸线复测", "两次潮位测量记录。", {})
        writer.finish("survey-log", "图文测绘", "甲", "")
    epub = document.getvalue()
    cbz = archive([("plates/1.png", png("blue")), ("plates/2.png", png("red"))])
    for name, data in [("测绘.txt", txt), ("测绘.txt", other), ("图文.epub", epub)]:
        r = owner.post("/api/books/import", query_string={"filename": name}, data=data)
        assert r.status_code == 201, r.json
    assert owner.post("/api/manga/import?filename=合订.cbz", data=cbz).status_code == 201

    book = root / "books" / "download-volume"
    book.mkdir()
    chapters = [{"name": "实测", "url": "chapter:one"}, {"name": "未缓存", "url": "chapter:two"}]
    (book / "_state.json").write_text(json.dumps({"book": {"name": "本地章节", "author": "乙"}, "chapters": chapters}))
    (book / (cache_key_of("chapter:one") + ".cache")).write_text("实测\n\n仅此版本的岸线。")
    (book / "unlisted.cache").write_text("无关的附录")
    comic = root / "downloads" / "survey" / "atlas"
    for name in ("complete", "partial"):
        (comic / name).mkdir(parents=True)
    (comic / "_info.json").write_text(json.dumps({"title": "港图", "chapters": [
        {"id": "complete", "name": "本地完整话", "download_page_count": 1},
        {"id": "partial", "name": "未完成话", "download_page_count": 3}]}))
    (comic / "complete" / "0000.png").write_bytes(png("green"))
    (comic / "partial" / "0000.png").write_bytes(png("black"))
    preview = root / "cache/survey/atlas/unlisted"
    preview.mkdir(parents=True)
    (preview / "0000.png").write_bytes(png("yellow"))
    assert owner.post("/api/manga/favorites", json={"source": "survey", "comic_id": "future", "title": "仅收藏"}).status_code == 200

    rows = status(owner)["items"]
    assert len(rows) == 7 and len({r["id"] for r in rows}) == 7
    assert all(set(r) == {"id", "title", "author", "kind", "format", "available"} for r in rows)
    assert [r["title"] for r in rows if not r["available"]] == ["仅收藏"]
    twins = [r["id"] for r in rows if r["title"] == "测绘"]
    assert len(twins) == 2
    chosen = [r["id"] for r in rows if r["id"] != twins[1]]
    password = save(owner, chosen)["password"]
    auth = ("reader", password)
    mapping = links(reader, password)
    assert set(mapping) == {r["id"] for r in rows if r["available"]} - {twins[1]}
    assert reader.get(f"{FEED}/{twins[1]}.txt", auth=auth).status_code == 404
    for row in rows:
        ident = row["id"]
        if ident not in mapping:
            continue
        response = reader.get(mapping[ident], auth=auth)
        assert response.status_code == 200 and response.cache_control.no_store
        assert response.content_length == len(response.data)
        if row["format"] == "epub":
            assert response.data == epub
            with ZipFile(BytesIO(response.data)) as bookfile:
                assert bookfile.read("mimetype") == b"application/epub+zip"
                assert "两次潮位测量记录" in bookfile.read("EPUB/chapter-1.xhtml").decode()
        elif row["title"] == "本地章节":
            body = response.data.decode()
            assert "仅此版本的岸线" in body and "无关的附录" not in body and "未缓存" not in body
        elif row["title"] == "港图":
            with ZipFile(BytesIO(response.data)) as bookfile:
                images = [bookfile.read(name) for name in bookfile.namelist() if name != "ComicInfo.xml"]
                assert images == [png("green")]
        elif row["kind"] == "manga":
            assert response.data == cbz
            with ZipFile(BytesIO(response.data)) as bookfile:
                assert bookfile.read("plates/2.png") == png("red")
        else:
            assert response.data in (txt, other)
            assert response.data.decode(response.mimetype_params["charset"]) in ("海图的旧版记录。", "海图的新版记录。")
            first = response.data

    assert "password" not in save(owner, [twins[1]])
    assert reader.get(mapping[twins[0]], auth=auth).status_code == 404
    remaining = links(reader, password)
    second = reader.get(remaining[twins[1]], auth=auth).data
    assert {first, second} == {txt, other}


def test_owner_paging_missing_and_one_time_credentials(library):
    from app import app
    owner, root = library
    reader = app.test_client(use_cookies=False)
    # No on-disk state or publication by simply visiting management.
    initial = status(owner)
    assert initial["revision"] == "0" and not (root / "opds_publish.sqlite3").exists()
    favorites = {f"survey:{i}": {"title": f"收藏{i:02}", "author": "甲"} for i in range(43)}
    favorite_file = root / "favorites.json"
    favorite_file.write_text(json.dumps(favorites))
    first, second = status(owner, page=1), status(owner, page=2)
    assert first["total"] == second["total"] == 43 and first["pages"] == second["pages"] == 2
    assert {r["id"] for r in first["items"]}.isdisjoint(r["id"] for r in second["items"])
    items = [first["items"][0], second["items"][-1]]
    chosen = [r["id"] for r in items]
    pw = save(owner, chosen)["password"]
    for page in (1, 2):
        snapshot = status(owner, page=page)
        assert snapshot["selected"] == chosen and snapshot["missing_selected"] == []
    current = status(owner, q="收藏42")
    assert (current["selected"], current["missing_selected"], current["total"]) == (chosen, [], 1)
    assert not current["items"][0]["available"] and links(reader, pw) == {}
    assert status(owner, q="不存在")["missing_selected"] == []
    assert owner.post(API, json={"revision": initial["revision"], "enabled": False, "selected": []}).status_code == 409
    favorites.pop("survey:0")
    favorite_file.write_text(json.dumps(favorites))
    assert status(owner, q="不存在")["missing_selected"] == chosen[:1]
    assert "password" not in save(owner, chosen[1:])
    assert status(owner)["missing_selected"] == []
    rotated = save(owner, chosen[1:], rotate=True)["password"]
    assert rotated != pw and reader.get(FEED, auth=("reader", pw)).status_code == 401
    assert links(reader, rotated) == {}
    assert "password" not in save(owner, chosen[1:], enabled=False)
    assert reader.get(FEED, auth=("reader", rotated)).status_code == 404
    fresh = save(owner, chosen[1:])["password"]
    assert fresh not in (pw, rotated)
    assert reader.get(FEED, auth=("reader", rotated)).status_code == 401
    assert links(reader, fresh) == {}
    assert all(secret.encode() not in (root / "opds_publish.sqlite3").read_bytes() for secret in (pw, rotated, fresh))


def test_concurrent_owner_updates_return_only_the_committed_revision(library):
    from app import app
    owner, _ = library
    revision = status(owner)["revision"]
    def enable(_):
        response = app.test_client().post(API, json={"revision": revision, "enabled": True, "selected": []})
        return response.status_code, response.json
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = dict(pool.map(enable, range(2)))
    assert set(results) == {200, 409} and "password" not in results[409]
    assert results[200]["revision"] == status(owner)["revision"]


def test_reader_and_owner_are_separate_on_desktop_and_embedded_wsgi(library, monkeypatch):
    import app
    from server.mobile_entry import STATE_READY, MobileRuntime
    owner, _ = library
    password = save(owner, [])["password"]
    reader = app.app.test_client(use_cookies=False)
    monkeypatch.setattr(app, "_auth_enabled", True)
    monkeypatch.setattr(app, "_auth_token", "owner-cookie")
    owner.set_cookie("wr_auth", "owner-cookie")
    assert status(owner)["enabled"]
    assert owner.get(FEED).status_code == 401
    assert "Basic" in reader.get(FEED).headers["WWW-Authenticate"]
    auth = ("reader", password)
    assert reader.get(API, auth=auth).status_code == 401
    assert reader.post(API, auth=auth, json={}).status_code == 401
    assert reader.get(FEED, auth=auth).status_code == 200
    assert reader.get(FEED, auth=auth, headers={"Host": "unlisted.example"}).status_code == 403
    assert owner.post(API, json={}, headers={"Origin": "https://elsewhere.example"}).status_code == 403
    mobile = MobileRuntime()
    assert mobile.host == "127.0.0.1"
    mobile.state, mobile.token = STATE_READY, "test-mobile-owner"
    client = Client(mobile._auth_middleware(app.app), use_cookies=False)
    assert client.get(FEED, auth=auth).status_code == 200
    assert client.get(FEED).status_code == client.get(API, auth=auth).status_code == 401
    assert client.get("/__mobile/status", auth=auth).status_code == 401
    assert client.get(FEED, auth=auth, headers={"Host": "unlisted.example"}).status_code == 403


def test_mobile_acquisition_rechecks_scope_and_password_without_a_host_session(library):
    from app import app
    from server.mobile_entry import STATE_READY, MobileRuntime

    owner, _ = library
    raw = "随身读的测绘记录".encode()
    assert owner.post("/api/books/import?filename=travel.txt", data=raw).status_code == 201
    selected = [status(owner)["items"][0]["id"]]
    first = save(owner, selected)["password"]
    mobile = MobileRuntime()
    mobile.state, mobile.token = STATE_READY, "test-token"
    client = Client(mobile._auth_middleware(app), use_cookies=False)
    url = links(client, first)[selected[0]]
    assert client.get(url, auth=("reader", first)).data == raw
    assert client.head(url, auth=("reader", first)).content_length == len(raw)
    next_password = save(owner, selected, rotate=True)["password"]
    assert client.get(url, auth=("reader", first)).status_code == 401
    assert client.get(url, auth=("reader", next_password)).data == raw
    save(owner, [], enabled=True)
    assert client.get(url, auth=("reader", next_password)).status_code == 404
    save(owner, selected, enabled=False)
    assert client.get(url, auth=("reader", next_password)).status_code == 404


def test_manual_shelf_and_legacy_cache_require_their_own_local_chapters(library):
    owner, root = library
    assert owner.post("/api/shelves", json={"op": "add", "id": "later", "item": {
        "kind": "novel", "source": "survey", "url": "https://survey.example/report", "title": "已收藏的报告"}}).status_code == 200
    for key, filename in [("confirmed", "_info.json"), ("preview", "_info_full.json")]:
        directory = root / "cache/survey" / key
        (directory / "plate").mkdir(parents=True)
        payload = {"title": key, "chapters": [{"id": "plate", "name": "测图", "download_page_count": 1}]}
        (directory / filename).write_text(json.dumps(payload if key == "confirmed" else {"data": payload}))
        (directory / "plate/0000.png").write_bytes(png("blue"))
    rows = status(owner)["items"]
    assert {(r["title"], r["available"]) for r in rows} == {("confirmed", True), ("已收藏的报告", False)}
    chosen = [r["id"] for r in rows]
    password = save(owner, chosen)["password"]
    mapping = links(owner, password)
    (url,) = mapping.values()
    with ZipFile(BytesIO(owner.get(url, auth=("reader", password)).data)) as cbz:
        assert [cbz.read(n) for n in cbz.namelist() if n.endswith(".png")] == [png("blue")]
    (root / "cache/survey/confirmed/plate/0000.png").unlink()
    assert links(owner, password) == {}
    assert owner.get(url, auth=("reader", password)).status_code == 404

    novel_id = next(r["id"] for r in rows if r["kind"] == "novel")
    source, url = "survey", "https://survey.example/report"
    directory = root / "books" / book_key_of(source, url)
    directory.mkdir(parents=True)
    chapter = {"name": "测点", "url": url + "/one"}
    (directory / "_state.json").write_text(json.dumps({
        "book": {"name": "已收藏的报告", "source_uid": source, "book_url": url}, "chapters": [chapter]}))
    cache = directory / (cache_key_of(chapter["url"]) + ".cache")
    cache.write_text("测点\n\n")
    assert links(owner, password) == {}
    cache.write_text("测点\n\n已核对的正文。")
    files = links(owner, password)
    assert set(files) == {novel_id}
    assert "已核对的正文" in owner.get(files[novel_id], auth=("reader", password)).data.decode()
    cache.unlink()
    assert links(owner, password) == {}
    assert novel_id not in status(owner)["missing_selected"]
