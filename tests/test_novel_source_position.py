"""Migrate a cursor before download, using normal source rules and the real task worker."""

import time
from urllib.parse import urlencode

import pytest
from novel_detail_web_actions import open_novel_tools
from test_book_transfer import libraries as libraries  # noqa: PLC0414
from test_reading_position import novel, post, save_novel

from engine.app_utils import book_key_of
from engine.fetcher import Fetcher
from engine.search_service import toc_cache_key
from server import novel_api, state

UID = "harbour-survey"
URL = "https://harbour.example/survey/"
TITLE = "河岸测绘"
SOURCE = {
    "uid": UID, "bookSourceName": "港务书屋", "bookSourceUrl": "https://harbour.example",
    "ruleBookInfo": {"name": "h1@text"},
    "ruleToc": {"chapterList": "li", "chapterName": "a@text", "chapterUrl": "a@href"},
    "ruleContent": {"content": "article@text"},
}


@pytest.fixture
def harbour(libraries, monkeypatch):
    client, use = libraries
    root = use("harbour")
    src = dict(SOURCE)
    for module in (state, novel_api):
        monkeypatch.setattr(module, "get_by_uid", lambda uid: src if uid == UID else None)
    monkeypatch.setattr(state, "TASKS_DIR", str(root / "tasks"))
    (root / "tasks").mkdir()
    monkeypatch.setattr(state, "_tasks", {})
    monkeypatch.setattr(state, "_toc_cache", {})
    monkeypatch.setattr(state, "_toc_cache_save", lambda: None)
    titles = ["港区前言", "第一章 出发", "第二章 靠岸"]
    pages = {URL: "<h1>河岸测绘</h1><ul>" + "".join(
        f'<li><a href="{i}.html">{name}</a></li>' for i, name in enumerate(titles, 1)
    ) + "</ul>"}
    for i, name in enumerate(titles, 1):
        paragraphs = "".join(f"<p>港务版本《{name}》第 {j} 次水位实测记录。</p>" for j in range(180))
        pages[URL + f"{i}.html"] = f"<article>{paragraphs}</article>"
    monkeypatch.setattr(Fetcher, "get", lambda self, url, **kw: pages[url])
    old, chapters = novel(client, "初版观测")
    save_novel(client, old, chapters[-1], 2, 47)
    return client, root, src, old, pages


def toc(client):
    result = client.post("/api/search-toc", json={"source_uid": UID, "book_url": URL})
    assert result.status_code == 200, result.json
    assert len(result.json["chapters"]) == 3
    return result.json["position_target"]


def test_confirm_bound_to_current_source_rules_catalog_and_saved_positions(harbour):
    client, root, source, old, _ = harbour
    target = toc(client)
    assert target["key"] == book_key_of(UID, URL)
    review = post(client, "preview", target, previous=old)
    assert review.status_code == 200, review.json
    candidate = review.json["suggestion"]
    assert candidate["name"] == "第二章 靠岸" and candidate["index"] == 3
    choice = dict(previous=old, revision=review.json["revision"], chapter_id=candidate["id"], position="previous")
    wrong = dict(target, catalog={"source_uid": UID, "book_url": URL + "another"})
    assert post(client, "apply", wrong, **choice).status_code == 400
    source["enabled"] = False
    assert post(client, "apply", target, **choice).status_code == 409
    source["enabled"] = True
    source["ruleContent"] = {"content": "main@text"}
    assert post(client, "apply", target, **choice).status_code == 409
    source["ruleContent"] = SOURCE["ruleContent"]
    cached = state._toc_cache[toc_cache_key(source, URL)]
    before = cached["chapters"][:]
    cached["chapters"].insert(0, dict(index=1, name="第二章 靠岸", url=URL + "annex.html"))
    assert post(client, "apply", target, **choice).status_code == 409
    assert post(client, "preview", target, previous=old).json["suggestion"] is None
    cached["chapters"] = before
    cached["ts"] = 0
    assert post(client, "apply", target, **choice).status_code == 409
    assert not (root / "books" / target["key"]).exists()
    assert not client.get("/api/books/" + target["key"] + "/progress").json.get("pct")


@pytest.mark.parametrize("missing", [False, True], ids=["reordered", "removed"])
def test_source_detail_confirm_download_and_resume(harbour, reader_browser, missing):
    from playwright.sync_api import expect
    client, root, _src, old, pages = harbour
    base, page = reader_browser
    page.set_viewport_size({"width": 360, "height": 740})
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    key = book_key_of(UID, URL)
    params = urlencode({"source_uid": UID, "book_url": URL, "name": TITLE})
    page.goto(base + "/novel_detail?" + params)
    open_novel_tools(page)
    page.get_by_role("button", name="从其他版本迁入阅读位置").click()
    dialog = page.get_by_role("dialog", name="从其他版本迁入阅读位置")
    expect(dialog.locator("[data-target]")).to_contain_text(UID)
    dialog.locator("article").filter(has_text=old["key"]).get_by_role("button").click()
    expect(dialog.locator("[data-old]")).to_contain_text("47%")
    dialog.locator("article").filter(has_text="建议章节").get_by_role("button").click()
    dialog.get_by_label("旧章内位置").check()
    dialog.get_by_role("button", name="确认使用此位置").click()
    expect(dialog.get_by_role("status")).to_contain_text("第二章 靠岸")
    assert not (root / "books" / key).exists()
    dialog.get_by_role("button", name="关闭").click()
    # The source publishes a revised table of contents between confirmation and download.
    if missing:
        pages[URL] = pages[URL].replace('<li><a href="3.html">第二章 靠岸</a></li>', '')
    else:
        pages[URL] = pages[URL].replace('<ul>', '<ul><li><a href="0.html">修订说明</a></li>')
        pages[URL + "0.html"] = pages[URL + "1.html"]
    with page.expect_response(lambda r: r.url.endswith("/api/tasks") and r.request.method == "POST") as started:
        page.locator("#dl-btn").click()
    assert started.value.status == 202
    task = started.value.json()["id"]
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        result = client.get("/api/tasks/" + task).json
        if result["status"] != "running":
            break
        time.sleep(0.05)
    assert result["status"] == "done", result
    record = client.get("/api/books/" + key + "/progress").json
    page.goto(base + "/novel_detail?key=" + key + "&catalog=local")
    if missing:
        assert record["needs_selection"] and record["idx"] == 0
        page.get_by_role("button", name="选择本地章节").click()
        expect(page.locator("#chap-search")).to_be_focused()
        assert page.url.endswith("&catalog=local")
    else:
        assert (record["idx"], record["pct"], record["chapter_url"]) == (4, 47, URL + "3.html")
        page.get_by_role("button", name="▶ 继续阅读").click()
        expect(page.locator("#paper h1")).to_have_text("第二章 靠岸")
        expect(page.locator("#paper")).to_contain_text("港务版本《第二章 靠岸》")
    assert client.get("/api/books/" + old["key"] + "/progress").json["pct"] == 47
    assert not errors


def test_switching_edition_with_delayed_catalog_only_offers_current_destination(harbour, reader_browser):
    import json
    from playwright.sync_api import expect

    client, _, _, old, pages = harbour
    base, page = reader_browser
    other = URL + "other/"
    pages[other] = pages[URL].replace("<h1>河岸测绘</h1>", "<h1>港区修订本</h1>")
    editions = [{"source_uid": UID, "book_url": url, "source_name": label}
                for url, label in [(URL, "原版"), (other, "修订本")]]
    page.add_init_script("sessionStorage.setItem('novel_detail_sources', " + json.dumps(json.dumps(editions)) + ")")
    held = []
    def route(request):
        if request.request.post_data_json["book_url"] == URL:
            held.append(request)
        else:
            request.continue_()
    page.route("**/api/search-toc", route)
    with page.expect_request("**/api/search-toc"):
        page.goto(base + "/novel_detail?" + urlencode(dict(source_uid=UID, book_url=URL, name=TITLE)))
    open_novel_tools(page)
    expect(page.locator("#recover-position-open")).to_be_hidden()
    page.locator("#src-select").select_option("1")
    page.get_by_role("button", name="从其他版本迁入阅读位置").click()
    dialog = page.get_by_role("dialog", name="从其他版本迁入阅读位置")
    expect(dialog.locator("[data-target]")).to_contain_text("港区修订本")
    # Release the old response even though the browser already cancelled it.
    held[0].fulfill(json={"ok": True, "name": TITLE, "chapters": [{"name": "旧目录"}],
                          "position_target": toc(client)})
    with page.expect_response("**/api/reading-position/preview") as response:
        dialog.locator("article").filter(has_text=old["key"]).get_by_role("button").click()
    assert response.value.ok
    assert response.value.request.post_data_json["work"]["catalog"]["book_url"] == other
    expect(dialog.locator("[data-target]")).to_contain_text("港区修订本")


@pytest.mark.parametrize("refresh", [False, True], ids=["retry-page", "changed-catalog"])
def test_long_catalog_reaches_last_chapter_after_retry(harbour, reader_browser, refresh):
    from playwright.sync_api import expect

    _, _, source, _, _ = harbour
    base, page = reader_browser
    key = toc_cache_key(source, URL)
    rows = [{"index": n, "name": f"水位记录 {n}", "url": URL + str(n)} for n in range(1, 5104)]
    cached = {"ts": time.time(), "chapters": rows, "chapter_count": len(rows), "name": TITLE}
    state._toc_cache[key] = cached
    attempts = []

    def second_page(route):
        attempts.append(route.request.url)
        if len(attempts) == 1 and refresh:
            revised = [dict(row, name="修订 " + row["name"]) for row in rows]
            state._toc_cache[key] = dict(cached, ts=cached["ts"] + 1, chapters=revised)
        if len(attempts) == 1 and not refresh:
            route.fulfill(status=503, json={"error": "暂时断线"})
        else:
            route.continue_()

    page.route("**/api/search-toc?*", second_page)
    page.goto(base + "/novel_detail?" + urlencode(dict(source_uid=UID, book_url=URL, name=TITLE)))
    retry = page.locator("#catalog-retry")
    expect(retry).to_be_visible()
    expect(page.locator("#catalog-load-status")).to_contain_text("已保留前 5000 章")
    expect(page.locator("#chap-list .chap-item")).to_have_count(200)
    search = page.get_by_role("textbox", name="查找章节（章名或目录序号）")
    search.fill("5103")
    expect(page.locator("#chap-list")).to_contain_text("无匹配章节")
    retry.click()
    expect(page.locator("#chap-count")).to_have_text("5103 章")
    expect(page.locator("#chap-list .chap-item")).to_have_text(
        "5103. " + ("修订 " if refresh else "") + "水位记录 5103")
    expect(retry).to_be_hidden()
    search.fill("1")
    expect(page.locator("#chap-list .chap-item")).to_have_text(
        "1. " + ("修订 " if refresh else "") + "水位记录 1")
    assert len(attempts) == 2
    assert (attempts[0] == attempts[1]) is not refresh


def test_switching_source_cancels_remaining_catalog_pages(harbour, reader_browser):
    import json
    from playwright.sync_api import expect

    _, _, source, _, pages = harbour
    base, page = reader_browser
    other = URL + "other/"
    pages[other] = pages[URL].replace("港区前言", "新港前言")
    state._toc_cache[toc_cache_key(source, URL)] = {
        "ts": time.time(), "chapters": [{"index": n, "name": f"旧港 {n}"} for n in range(1, 5002)]}
    editions = [{"source_uid": UID, "book_url": url, "source_name": name}
                for url, name in [(URL, "旧港"), (other, "新港")]]
    page.add_init_script("sessionStorage.setItem('novel_detail_sources', " + json.dumps(json.dumps(editions)) + ")")
    held, cancelled = [], []
    page.route("**/api/search-toc?*", lambda route: held.append(route))
    page.on("requestfailed", lambda request: cancelled.append(request.url))
    with page.expect_request("**/api/search-toc?*") as pending:
        page.goto(base + "/novel_detail?" + urlencode(dict(source_uid=UID, book_url=URL, name=TITLE)))
    expect(page.locator("#chap-count")).to_have_text("5000 章")
    page.locator("#src-select").select_option("1")
    expect(page.locator("#chap-list")).to_contain_text("新港前言")
    held[0].fulfill(json={"ok": True, "chapters": [{"index": 5001, "name": "迟到的旧港章节"}]})
    expect(page.locator("#chap-count")).to_have_text("3 章")
    expect(page.locator("#chap-list")).not_to_contain_text("旧港")
    assert pending.value.url in cancelled
