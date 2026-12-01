from contextlib import contextmanager
import io
import json
import os

import pytest

from engine import config, opds, source_mgr as sm

API = "/api/sources/repositories"
URL = "https://catalog.example/novels.json"
SITE = "https://reader.example"
TITLE = "山河拾记"
TEXT = "石桥边的河水刚刚漫过了台阶。屋檐下的人抬头望着山那边的云。" * 30


@pytest.fixture
def repository(tmp_path, monkeypatch):
    from app import app
    sources = tmp_path / "sources"
    sources.mkdir()
    monkeypatch.setattr(sm, "SOURCES_DIR", str(sources))
    monkeypatch.setattr(config, "DATA_DIR", str(tmp_path / "data"))
    rule = dict(bookSourceName="测试文库", bookSourceUrl=SITE, searchUrl="/search?q={{key}}",
                ruleSearch={"checkKeyWord": TITLE, "bookList": "li", "name": "a@text", "bookUrl": "a@href"},
                ruleBookInfo={"name": "h1@text"}, ruleToc={"chapterList": "li", "chapterName": "a@text",
                                                        "chapterUrl": "a@href"},
                ruleContent={"content": "article@text"})
    upstream = [rule, {"name": "漫画站", "fileName": "sample.js"},
                {"name": "扩展站", "apk": "sample.apk"}, 12]
    @contextmanager
    def read(url, limit, seconds):
        assert url == URL
        yield url, "application/json", io.BytesIO(json.dumps(upstream).encode())

    def get(self, url, **kwargs):
        if "/search?" in url:
            return f'<ul><li><a href="/book">{TITLE}</a></li></ul>'
        if url == SITE + "/book":
            return f'<h1>{TITLE}</h1><ul><li><a href="/ch1">第一章 石桥</a></li></ul>'
        assert url == SITE + "/ch1", url
        return f"<article>{TEXT}</article>"

    monkeypatch.setattr(opds, "resource", read)
    from engine import crawler
    monkeypatch.setattr(crawler.Fetcher, "get", get)
    return app.test_client(), upstream, sources


def _act(client, feed, action, i=0):
    row = feed["items"][i]
    return client.post(API + "/" + feed["id"] + "/action", json={
        "generation": feed["generation"], "expected": row["expected"], "index": row["index"], "action": action})


def test_preview_sample_install_update_rollback(repository):
    c, upstream, directory = repository
    feed = c.post(API, json={"url": URL}).json
    assert [r["state"] for r in feed["items"]] == ["new", "unsupported", "unsupported", "unsupported"]
    assert _act(c, feed, "install", 1).status_code == 400
    sample = _act(c, feed, "sample").json["sample"]
    assert sample["status"] == "verified", sample
    assert sample["stages"]["content"]["excerpt"] == TEXT[:120]
    assert c.get(API + "/" + feed["id"]).json["items"][0]["last_sample"] == sample
    assert not list(directory.glob("*.json"))
    assert len(c.get(API).json["saved"]) == 1
    assert _act(c, feed, "install").status_code == 200
    show = API + "/" + feed["id"]
    row = c.get(show).json["items"][0]
    uid = row["uid"]
    assert row["state"] == "installed" and row["rollback"] is False
    # Legacy filename. Keep manual state, read local text and progress by stable URL.
    (directory / (uid + ".json")).rename(directory / "old-name.json")
    assert c.post(f"/api/sources/{uid}/toggle", json={"enabled": False}).json["ok"]
    upstream[0].update(bookSourceName="测试新文库", ruleToc=dict(upstream[0]["ruleToc"], chapterList=".new li"))
    fresh = c.post(API, json={"url": URL}).json
    assert "last_sample" not in fresh["items"][0]
    assert fresh["items"][0]["fields"] == ["bookSourceName", "ruleToc"]
    assert _act(c, feed, "install").status_code == 409
    assert _act(c, fresh, "install").status_code == 200
    assert sm.get_by_uid(uid)["enabled"] is False
    newer = c.get(show).json
    assert newer["items"][0]["rollback"]
    assert _act(c, fresh, "install").status_code == 409
    upstream[0]["ruleContent"] = {"content": ".new article@text"}
    third = c.post(API, json={"url": URL}).json
    assert _act(c, third, "install").status_code == 200
    assert _act(c, c.get(show).json, "rollback").status_code == 200
    assert sm.get_by_uid(uid)["ruleToc"]["chapterList"] == ".new li"
    assert _act(c, c.get(show).json, "rollback").status_code == 200
    restored = sm.get_by_uid(uid)
    assert restored["bookSourceName"] == "测试文库" and restored["ruleToc"]["chapterList"] == "li"
    assert restored["enabled"] is False and not c.get(show).json["items"][0]["rollback"]
    assert sorted(p.name for p in directory.glob("*.json")) == ["old-name.json"]
    assert c.delete(show).json["ok"] and c.get(API).json["saved"] == []
    assert c.get(show).status_code == 404 and sm.get_by_uid(uid) == restored


@pytest.mark.parametrize("route", ["/api/search", "/api/search/stream"])
def test_search_uses_selected_rule_revision(repository, route):
    c, upstream, _ = repository
    feed = c.post(API, json={"url": URL}).json
    assert _act(c, feed, "install").status_code == 200
    uid = feed["items"][0]["uid"]
    def groups(**params):
        response = c.get(route, query_string={"q": TITLE, **params})
        if response.status_code == 404:
            return None
        if response.is_json:
            return response.json.get("groups", [])
        return json.loads(response.data.decode().strip().split("data: ")[-1]).get("groups", [])
    assert groups() and groups(source=uid)
    assert c.post(f"/api/sources/{uid}/toggle", json={"enabled": False}).json["ok"]
    assert not groups()
    upstream[0]["ruleSearch"]["name"] = "h3@text"
    feed = c.post(API, json={"url": URL}).json
    assert _act(c, feed, "install").status_code == 200
    assert not groups(source=uid)
    assert c.delete("/api/sources/" + uid).json["ok"]
    assert groups(source=uid) is None


def test_revalidation_does_not_resurrect_deleted_or_overwrite_updated_rules(repository):
    c, upstream, directory = repository
    src = dict(upstream[0], uid="legacy")
    path = directory / "older-file.json"
    path.write_text(json.dumps(src))
    assert sm.set_enabled("legacy", False)
    result = {"ok": True, "tested_at": "now"}
    assert sm.record_validation("legacy", src, result)
    assert len(list(directory.glob("*.json"))) == 1 and not sm.get_by_uid("legacy")["enabled"]
    path.write_text(json.dumps(dict(src, searchUrl="/v2")))
    assert not sm.record_validation("legacy", src, result)
    assert sm.delete_source("legacy") and not sm.record_validation("legacy", src, result)


def test_invalid_rows_and_stale_snapshots(repository, monkeypatch):
    c, upstream, directory = repository
    upstream.extend([{"bookSourceName": "脚本源", "bookSourceUrl": SITE, "searchUrl": "@js:xxx"},
                     dict(upstream[0], uid=5), dict(upstream[0], ruleContent="old")])
    feed = c.post(API, json={"url": URL}).json
    assert all(row["state"] == "unsupported" for row in feed["items"][1:])
    assert c.post(API, json={"url": "https://127.0.0.1"}).status_code == 400
    for name, endpoint in [("base", SITE), ("other", SITE + "/other")]:
        (directory / (name + ".json")).write_text(json.dumps(dict(upstream[0], uid="duplicate", bookSourceUrl=endpoint)))
    assert _act(c, feed, "install").status_code == 400
    upstream[:] = [{"unexpected": "field"}]
    assert c.post(API, json={"url": URL}).status_code == 400
    assert c.get(API + "/" + feed["id"]).json["generation"] == feed["generation"]


@pytest.mark.parametrize("width", [390, 1280])
def test_repository_browser_selective_update(repository, reader_browser, width):
    from playwright.sync_api import expect
    c, upstream, directory = repository
    upstream.extend({"name": f"扩展{i}", "apk": "item.apk"} for i in range(65))
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 820})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "/sources")
    page.get_by_role("link", name="书源仓库").click()
    page.get_by_role("textbox", name="仓库地址").fill(URL)
    page.get_by_role("button", name="添加仓库").click()
    expect(page.locator("article")).to_have_count(60)
    page.get_by_role("button", name="再显示 9 项").click()
    expect(page.locator("article")).to_have_count(69)
    page.get_by_label("状态", exact=True).select_option("unsupported")
    expect(page.get_by_role("button", name="安装此源")).to_have_count(0)
    page.get_by_label("筛选书源").fill("Venera")
    expect(page.locator("article")).to_have_count(1)
    page.get_by_label("状态", exact=True).select_option("")
    page.get_by_label("筛选书源").fill("测试文库")
    page.get_by_role("button", name="试读样章").click()
    expect(page.locator("article")).to_contain_text(TEXT[:30])
    assert not list(directory.glob("*.json"))
    page.get_by_role("button", name="安装此源").click()
    expect(page.locator("article")).to_contain_text("已安装此规则")
    upstream[0]["ruleContent"] = {"content": ".body@text"}
    page.get_by_role("button", name="检查更新").click()
    expect(page.locator("article")).to_contain_text("变更字段 · ruleContent")
    page.get_by_role("button", name="更新此源").click()
    expect(page.get_by_role("button", name="撤回规则更新")).to_be_visible()
    if os.getenv("WR_REPOSITORY_SCREENSHOTS"):
        page.screenshot(path=f"/tmp/wn4-repository-{width}.png")
    page.get_by_role("button", name="撤回规则更新").click()
    expect(page.get_by_role("button", name="更新此源")).to_be_visible()
    page.reload()
    saved = page.get_by_role("button", name=URL, exact=False)
    saved.click()
    parent = page.get_by_role("link", name="← 仓库列表")
    expect(parent).to_be_focused()
    page.keyboard.press("Enter")
    expect(saved).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_text("漫画站", exact=True)).to_be_visible()
    expect(page.get_by_text("需要 Venera 插件运行时", exact=False)).to_be_visible()
    page.get_by_role("button", name="取消订阅").click()
    expect(page.get_by_text("还没有订阅仓库")).to_be_visible()
    assert not errors and len(list(directory.glob("*.json"))) == 1


def test_update_impact_and_rollback_after_unsubscribe(repository, monkeypatch, tmp_path):
    from engine.app_utils import cache_key_of
    from server import novel_api, state
    c, upstream, _ = repository
    feed = c.post(API, json={"url": URL}).json
    assert _act(c, feed, "install").status_code == 200
    uid = feed["items"][0]["uid"]
    books = tmp_path / "books"
    key = uid + "_a012345678"
    d = books / key
    d.mkdir(parents=True)
    progress = tmp_path / "progress.json"
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(progress))
    saved = SITE + "/chapter/kept"
    before = {"book": {"name": TITLE}, "chapters": [
        {"url": SITE + "/chapter/first", "name": "开篇"}, {"url": saved, "name": "石桥"}]}
    manifest = d / "_state.json"
    manifest.write_text(json.dumps(before))
    (d / (cache_key_of(saved) + ".cache")).write_text("石桥\n" + TEXT)
    base = "/api/books/" + key
    assert c.post(base + "/progress", json=dict(idx=2, pct=62, chapter_url=saved, name="石桥")).status_code == 200
    raw_progress = progress.read_bytes()
    upstream[0]["tocSort"] = "reversed"
    feed = c.post(API, json={"url": URL}).json
    assert _act(c, feed, "impact").json["impact"] == {"books": 1, "chapters": 1, "names": [TITLE]}
    assert _act(c, feed, "install").status_code == 200
    assert c.delete(API + "/" + feed["id"]).json["ok"]
    before["chapters"].reverse()
    manifest.write_text(json.dumps(before))
    state.invalidate_book_state(str(manifest))
    revision = c.get("/api/sources").json["sources"][0]["rollback_revision"]
    assert revision and c.post(f"/api/sources/{uid}/rollback", json={"revision": revision}).status_code == 200
    assert c.post(f"/api/sources/{uid}/rollback", json={"revision": revision}).status_code == 409
    assert c.get(base + "/progress").json["idx"] == 1 and progress.read_bytes() == raw_progress
    result = c.get(base + "/chapter/2", query_string={"chapter_url": saved}).json
    assert result["url"] == saved and result["index"] == 1 and TEXT in result["content"]


def test_direct_import_retains_alias_and_latest_enabled_setting(repository, monkeypatch):
    c, upstream, sources = repository
    original = dict(upstream[0], enabled=False, uid="reader")
    (sources / "old-name.json").write_text(json.dumps(original))
    upstream[0]["bookSourceName"] = "改名文库"
    monkeypatch.setattr(sm, "validate_source", lambda candidate: {"ok": True})
    assert c.post("/api/sources/import", json=[upstream[0], "坏条目"]).json["imported"] == 1
    current = sm.get_by_uid("reader")
    assert current["bookSourceName"] == "改名文库" and not current["enabled"]
    assert sorted(p.name for p in sources.glob("*.json")) == ["old-name.json"]
    revision = c.get("/api/sources").json["sources"][0]["rollback_revision"]
    assert c.post("/api/sources/reader/rollback", json={"revision": revision}).status_code == 200
    assert sm.get_by_uid("reader")["bookSourceName"] == "测试文库"


def test_interrupted_update_and_retry_keep_last_committed_rule(repository, monkeypatch):
    c, upstream, directory = repository
    feed = c.post(API, json={"url": URL}).json
    assert _act(c, feed, "install").status_code == 200
    uid = feed["items"][0]["uid"]
    upstream[0]["bookSourceName"] = "修改后"
    feed = c.post(API, json={"url": URL}).json
    raw = (directory / (uid + ".json")).read_bytes()
    atomic = sm._atomic_write
    def fail(path, data):
        if os.path.dirname(path) == str(directory):
            raise OSError("out of space")
        return atomic(path, data)
    with monkeypatch.context() as patch:
        patch.setattr(sm, "_atomic_write", fail)
        from engine import source_repository
        with pytest.raises(OSError):
            source_repository.act(feed["id"], feed["generation"], 0, feed["items"][0]["expected"], "install")
    assert raw == (directory / (uid + ".json")).read_bytes()
    assert _act(c, feed, "install").status_code == 200
    assert _act(c, c.get(API + "/" + feed["id"]).json, "rollback").status_code == 200
    assert sm.get_by_uid(uid)["bookSourceName"] == "测试文库"
