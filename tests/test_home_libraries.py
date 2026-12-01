"""Account-scoped connection and catalog behavior for an explicitly added Komga."""
import os
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest
from flask import Flask, abort, jsonify, request
from werkzeug.serving import make_server

from engine import komga_client as komga
from server import state


@pytest.fixture
def upstream():
    app = Flask(__name__)
    seen = []

    @app.before_request
    def authenticate():
        key = request.headers.get("X-API-Key")
        account = {"key-a": "A", "new-a": "A", "key-b": "B"}.get(key)
        if not account:
            abort(401)
        seen.append((account, request.path, request.args.to_dict()))

    @app.get("/api/v2/users/me")
    def identity():
        return jsonify(id=seen[-1][0], email="shared-name@example.invalid")

    @app.get("/api/v1/libraries")
    def libraries():
        return jsonify([{"id": "read", "name": "测站资料", "root": "/private/path"}])

    @app.get("/api/v1/series")
    def series():
        assert request.args["library_id"] == "read"
        page = int(request.args["page"])
        if request.args.get("search") == "无匹配":
            return jsonify(content=[], totalPages=0)
        return jsonify(content=[dict(id=f"series-{page}", libraryId="read", name=f"海岸图集 {page+1}",
                                     metadata={}, booksCount=4)], totalPages=2)

    @app.get("/api/v1/series/<series_id>/books")
    def books(series_id):
        assert request.args.getlist("read_status") == ["IN_PROGRESS", "READ"]
        book = dict(id="vol", name="藏品 P90 上册", media={"pagesCount":7},
                    seriesId=series_id, readProgress={"page":2,"completed":False})
        if series_id == "moved":
            book["seriesId"] = "other"
        if series_id == "outdated":
            book["readProgress"]["page"] = 8
        return jsonify(content=[book, {**book, "id":"last", "readProgress":{"completed":True}}],
                       totalPages=1)

    server = make_server("127.0.0.1", 0, app)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", seen
    finally:
        server.shutdown()
        thread.join(5)
        server.server_close()


@pytest.fixture
def private_state(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "MANGA_STATE_DIR", str(tmp_path))
    return tmp_path


def test_identity_rotation_forget_permissions_and_private_dto(upstream, private_state):
    from app import app
    base, _ = upstream
    c = app.test_client()
    endpoint = "/api/home-libraries/connections"

    def save(key, **extras):
        return c.post(endpoint, json=dict(name="同名服务器", base_url=base + "/", api_key=key), **extras)

    assert save("key-a", environ_overrides={"REMOTE_ADDR":"192.168.30.10"}).status_code == 403
    a = save("key-a").json["item"]
    assert set(a) == {"id", "name", "url", "account"}
    assert save("expired-key").status_code == 401
    assert save("new-a").json["item"] == a
    b = save("key-b").json["item"]
    assert b["id"] != a["id"]
    work = a["id"] + "~series-1"
    assert komga.split_work(work) == (a["id"], "series-1")
    assert len(c.get(endpoint).json["items"]) == 2
    libs = c.get("/api/home-libraries/" + a["id"] + "/libraries")
    assert libs.json == {"items":[{"id":"read", "title":"测站资料"}], "pending_progress":0}
    assert libs.cache_control.no_store
    page = c.get("/api/home-libraries/" + a["id"] + "/libraries/read/series?page=2")
    assert page.json["items"][0]["comic_id"] == work
    progress_url = "/api/home-libraries/" + a["id"] + "/series/"
    progress = c.get(progress_url + "series-1/progress").json
    assert [(x["book"], x["page"], x["completed"]) for x in progress["items"]] == [
        ("vol",2,False), ("last",7,True)]
    assert c.get(progress_url + "moved/progress").status_code == 409
    assert c.get(progress_url + "outdated/progress").status_code == 409
    assert c.delete(endpoint + "/" + a["id"]).status_code == 200
    assert c.get("/api/home-libraries/" + a["id"] + "/libraries").status_code == 404
    assert c.get(endpoint).json["items"] == [b]
    assert os.stat(private_state / "home-libraries" / "komga.sqlite3").st_mode & 0o077 == 0
    assert save("key-a").json["item"]["id"] == a["id"]


@pytest.mark.parametrize("bad", ["file:///tmp/library", "https://user:secret@example.org", "http://example.org",
                                 "http://169.254.169.254", "https://example.org/%2e%2e/x", "https://example.org/a%2fb",
                                 "https://example.org/path?q=token", "http://127.0.0.1:99999"])
def test_invalid_server_addresses(bad):
    with pytest.raises(komga.KomgaError):
        komga.server_url(bad)


def test_root_and_reverse_proxy_addresses():
    assert komga.server_url("https://Example.org:443/reader/komga/") == "https://example.org/reader/komga"
    assert komga.server_url("http://[::1]:25600/") == "http://[::1]:25600"
    assert komga.server_url("http://192.168.10.6:25600") == "http://192.168.10.6:25600"


def test_normal_browse_search_paging_and_return(reader_browser, private_state, upstream):
    expect = pytest.importorskip("playwright.sync_api").expect
    server, _ = upstream
    base, page = reader_browser
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_viewport_size({"width":320, "height":740})
    page.goto(base + "/manga")
    page.get_by_role("link", name="家庭书库").click()
    page.get_by_text("连接 Komga 服务器", exact=True).click()
    page.get_by_label("连接名称").fill("测站服务器")
    page.get_by_label("服务器地址").fill(server)
    page.get_by_label("API 密钥").fill("key-a")
    page.get_by_role("button", name="验证并连接").click()
    page.get_by_role("link", name="测站资料").click()
    expect(page.get_by_role("heading", name="测站资料")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("link", name="下一页").click()
    link = page.get_by_role("link", name="海岸图集 2")
    expect(link).to_be_visible()
    dest = parse_qs(urlsplit(link.get_attribute("href")).query)
    assert dest["source"] == ["komga"] and dest["id"][0].endswith("~series-1")
    page.get_by_role("link", name="服务器阅读进度").click()
    entry = page.get_by_role("link", name="藏品 P90 上册").first
    expect(entry).to_be_visible()
    jump = parse_qs(urlsplit(entry.get_attribute("href")).query)
    assert jump["pg"] == ["2"] and jump["chapter_id"] == ["vol"] and jump["cid"] == dest["id"]
    page.get_by_role("link", name="← 测站资料").click()
    expect(link).to_be_visible()
    page.get_by_label("在本库搜索系列").fill("无匹配")
    page.get_by_role("button", name="搜索", exact=True).click()
    expect(page.get_by_role("status").first).to_have_text("此书库中没有匹配的系列。")
    expect(page.get_by_role("link", name="下一页")).to_have_count(0)
    page.go_back()
    expect(link).to_be_visible()
    page.get_by_role("link", name="← 测站服务器").click()
    page.get_by_role("link", name="← 家庭书库").click()
    page.get_by_text("管理连接", exact=True).click()
    page.get_by_role("button", name="更新密钥").click()
    expect(page.get_by_label("API 密钥")).to_have_value("")
    assert "key-a" not in page.url
    assert not errors
