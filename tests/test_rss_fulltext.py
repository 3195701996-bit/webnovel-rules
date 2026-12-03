from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from runpy import run_path
from threading import Event
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from server import state

sample = run_path(str(Path(__file__).resolve().parents[1] /
                      "android/app/src/androidTest/assets/rss_fulltext/survey.py"))
BASE, FULL, SUPPLIED, FALLBACK, SUMMARY = (sample[k] for k in ("BASE", "FULL", "SUPPLIED", "FALLBACK", "SUMMARY"))


@pytest.fixture
def publisher(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    origin = sample["Publisher"]()
    try:
        yield origin
    finally:
        origin.close()


def start(client, name="survey"):
    r = client.post("/api/rss", json={"url": f"{BASE}/{name}.rss"})
    assert r.status_code == 201, r.json
    return "/api/rss/" + r.json["feed"]["id"]


def article(client, path, code):
    return client.get(path + "/entries/" + sha256(code.encode()).hexdigest()).json["entry"]


def issue(client, path, revision=None):
    params = {"title": "河口周刊", "feed": path.split("/")[-1]}
    if revision is None:
        return client.get("/api/rss/issue/preview", query_string=params).json["revision"]
    return client.get("/api/rss/issue.epub", query_string=dict(params, revision=revision))


def pages(data):
    with ZipFile(BytesIO(data)) as archive:
        assert archive.testzip() is None
        return ["".join(ET.fromstring(archive.read(name)).itertext()) for name in archive.namelist()
                if name.startswith("EPUB/chapter-") and name.endswith(".xhtml")]


def test_selection_cache_issue_and_fallback(publisher):
    from app import app

    client = app.test_client()
    path = start(client)
    other = start(client, "other")
    before = issue(client, path)
    assert publisher.hits == ["/survey.rss", "/other.rss"]
    result = client.post(path + "/full-text", json={"enabled": True})
    assert result.json["feed"]["full_text"] is True and result.json["feed"]["unread"] == 3
    assert publisher.hits[2:] == ["/gauge", "/seal"]
    assert article(client, other, "gauge")["text"] == SUMMARY
    assert issue(client, path, before).status_code == 409
    assert client.post(path + "/refresh").json["feed"]["unread"] == 3
    assert publisher.hits[4:] == ["/survey.rss"]
    assert client.post(path + "/full-text", json={"enabled": False}).status_code == 200
    publisher.offline = True
    count = len(publisher.hits)
    reopened = app.test_client()
    exported = pages(issue(reopened, path, issue(reopened, path)).data)
    for code, text, label in [("gauge", FULL, "原站全文"), ("bench", SUPPLIED, "订阅正文"),
                              ("seal", FALLBACK, "订阅摘要")]:
        entry = article(reopened, path, code)
        assert (entry["text"], entry["source_label"], entry["read"]) == (text, label, False)
        assert any(label in page and text in page for page in exported)
    assert len(publisher.hits) == count


def test_disable_during_download_discards_late_body(publisher, monkeypatch):
    from app import app
    from engine import rss_fulltext

    client = app.test_client()
    path = start(client)
    paused, resume = Event(), Event()

    def fetch(*args):
        paused.set()
        assert resume.wait(5)
        return "晚到的原文"

    monkeypatch.setattr(rss_fulltext, "fetch", fetch)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(app.test_client().post, path + "/full-text", json={"enabled": True})
        try:
            assert paused.wait(5)
            assert client.post(path + "/full-text", json={"enabled": False}).json["feed"]["full_text"] is False
        finally:
            resume.set()
        assert pending.result().status_code == 200
    assert article(client, path, "gauge")["text"] == SUMMARY


def test_web_reopens_offline_and_exports_displayed_text(publisher, reader_browser, tmp_path):
    from playwright.sync_api import expect
    from test_rss_browser import enter, subscribe

    base, page = reader_browser
    enter(base, page)
    subscribe(page, BASE + "/survey.rss", "河口检定通报").click()
    page.get_by_label("补取原站全文").check()
    expect(page.locator("#status")).to_have_text("已开启，后续刷新会继续补取。")
    expect(page.locator(".summary:visible")).to_contain_text("3 篇未读")
    assert publisher.hits == ["/survey.rss", "/gauge", "/seal"]
    publisher.offline = True
    # A new context has no reader JS state, HTTP cache or cookies.
    cold = page.context.browser.new_context(accept_downloads=True)
    try:
        tab = cold.new_page()
        tab.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        tab.goto(base + "/rss")
        tab.get_by_role("link", name="河口检定通报").click()
        expect(tab.get_by_label("补取原站全文")).to_be_checked()
        for title, body, label in zip(sample["TITLES"], (FULL, SUPPLIED, FALLBACK),
                                      ("原站全文", "订阅正文", "订阅摘要")):
            tab.get_by_role("link", name=title).click()
            expect(tab.locator("article .body")).to_have_text(body)
            expect(tab.locator("article .meta")).to_contain_text(label)
            tab.locator("#back").click()
        tab.locator("#back").click()
        tab.get_by_role("link", name="制作离线期刊").click()
        tab.get_by_role("checkbox", name="河口检定通报", exact=False).check()
        tab.locator("[name=title]").fill("河口周刊")
        tab.get_by_role("button", name="预览期刊").click()
        with tab.expect_download() as output:
            tab.get_by_role("button", name="下载 EPUB").click()
        file = tmp_path / "edition.epub"
        output.value.save_as(file)
        contents = pages(file.read_bytes())
        for label, body in (("原站全文", FULL), ("订阅正文", SUPPLIED), ("订阅摘要", FALLBACK)):
            assert any(label in chapter and body in chapter for chapter in contents)
        assert publisher.hits == ["/survey.rss", "/gauge", "/seal"]
    finally:
        cold.close()


@pytest.mark.parametrize("markup", [
    '<html hidden><body><article><p>未公开的页面</p></article></body></html>',
    '<main><p>订阅后查看全文</p></main>',
    '<article><p>签认记录</p></article><script type="application/ld+json">{"isAccessibleForFree":false}</script>',
    '<main><input type="password"><p>登录</p></main>',
])
def test_access_page_keeps_the_feed_summary(publisher, monkeypatch, markup):
    from app import app
    from engine import web_capture

    client = app.test_client()
    path = start(client)
    monkeypatch.setattr(web_capture, "read_page", lambda url, **opts: (url, "text/html", markup))
    assert client.post(path + "/full-text", json={"enabled": True}).json["feed"]["unread"] == 3
    entry = article(client, path, "gauge")
    assert (entry["text"], entry["source_label"], entry["origin_failed"]) == (SUMMARY, "订阅摘要", True)


def test_rate_limited_host_defers_other_originals(publisher, monkeypatch):
    from app import app
    from engine import opds, rss_fulltext, web_capture

    client = app.test_client()
    path = start(client)
    monkeypatch.setattr(rss_fulltext, "_cooldowns", {})
    hits = []

    def limited(url, *, validate_url, timeout):
        validate_url(url)
        hits.append(url)
        raise web_capture.CaptureError("等待原站") from opds.ResourceHTTPError(url, 429, "1200")

    monkeypatch.setattr(web_capture, "read_page", limited)
    assert client.post(path + "/full-text", json={"enabled": True}).status_code == 200
    assert hits == [BASE + "/gauge"]
    assert article(client, path, "seal")["text"] == FALLBACK


def test_legacy_cache_classifies_on_refresh_and_keeps_read_flags(publisher, tmp_path):
    import sqlite3
    from contextlib import closing

    from test_rss_issue_audience import seed_v2

    from app import app

    path = "/api/rss/shift"
    database = tmp_path / "rss.sqlite3"
    seed_v2(database, [("gauge", BASE + "/gauge")])
    with closing(sqlite3.connect(database)) as db, db:
        db.execute("UPDATE feeds SET url=?", (BASE + "/survey.rss",))
    client = app.test_client()
    assert client.post(path + "/full-text", json={"enabled": True}).status_code == 200
    old = article(client, path, "gauge")
    assert (old["text"], old["source_label"], old["read"]) == ("MARKER-gauge", "订阅缓存", True)
    assert publisher.hits == []
    assert client.post(path + "/refresh").status_code == 200
    current = article(client, path, "gauge")
    assert (current["text"], current["source_label"], current["read"]) == (FULL, "原站全文", True)
    publisher.feed_body = publisher.feed_body.replace(f"<description>{SUMMARY}</description>",
                                                     "<content:encoded>订阅发布了复核终稿。</content:encoded>")
    publisher.hits.clear()
    assert client.post(path + "/refresh").status_code == 200
    updated = article(client, path, "gauge")
    assert (updated["text"], updated["source_label"], updated["read"]) == ("订阅发布了复核终稿。", "订阅正文", True)
    assert publisher.hits == ["/survey.rss"]
