"""Chrome against an isolated real library, passage ledger, strict resolver and reader."""
import json
import os
import re
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from engine.app_utils import cache_key_of
from test_book_transfer import libraries as libraries
from test_novel_recap import library as library
from test_novel_recap_web import LONG, assert_visible_slice, recorded, shelf as shelf

QUERY = "潮🌊标"
UNSEEN = "未显示的下文"
URL = "urn:c:0"


@pytest.fixture
def shown(library):
    app, root = library
    client = app.test_client()
    # Same book and chapter titles, including another occurrence of the quote
    # on the same line outside the displayed span.
    for key in ("a", "b"):
        intro = ["观测台。" * 12] * (2 if key == "a" else 58)
        count = 30 if key == "a" else 1
        line = f"🧭{QUERY}{UNSEEN}｜{key}岸记录 {QUERY} 已见。{UNSEEN}"
        file = root / key / (cache_key_of(URL) + ".cache")
        file.write_text("\n".join(intro + [line] * count))
        chapter = client.get(f"/api/books/{key}/chapter/1").json
        start = line.index(f"{key}岸记录")
        spans = [dict(paragraph=i, start=start, end=line.rindex(UNSEEN))
                 for i in range(len(intro), len(intro) + count)]
        response = client.post(f"/api/books/{key}/recap/passages", json=dict(
            chapter_url=URL, revision=chapter["revision"], passages=spans))
        assert response.status_code == 200
    return root


def search(page, base):
    page.goto(base + "/shelves?view=search")
    page.get_by_role("navigation", name="搜索范围").get_by_role("link", name="已读正文").click()
    expect(page.get_by_label("搜索已读原文")).to_be_visible()
    expect(page.get_by_text("保存为智能分组")).to_have_count(0)
    page.get_by_label("搜索已读原文").fill(QUERY)
    page.get_by_label("搜索已读原文").press("Enter")
    expect(page.locator("#read-hits li")).to_have_count(30)


def capture(page, name):
    if dest := os.getenv("WR_READ_TEXT_SCREENSHOTS"):
        page.screenshot(path=Path(dest) / (name + ".png"))


@pytest.mark.parametrize("width,mode", [(1280, "scroll"), (360, "paged")])
def test_pages_reorder_highlight_and_browser_back(shown, reader_browser, width, mode):
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 780})
    page.add_init_script("localStorage.setItem('reader_settings', JSON.stringify({mode:" + json.dumps(mode) + "}))")
    errors, submitted = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("request", lambda req: submitted.append(req.post_data_json) if req.url.endswith("/locations/resolve") else None)
    search(page, base)
    assert page.title() == "已读正文 · 跨书目搜索"
    assert UNSEEN not in page.locator("main").inner_text()
    with page.expect_response(lambda r: "/api/shelves/read-text?" in r.url) as second:
        page.get_by_role("button", name="下一页").click()
    expect(page.locator("#read-page")).to_have_text("第 2 页")
    item, = second.value.json()["items"]
    assert item["key"] == "b"
    row = page.locator("#read-hits li")
    expect(row).to_have_count(1)
    expect(row).to_contain_text(item["excerpt"])
    assert UNSEEN not in page.locator("main").inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    capture(page, f"搜索-{width}")
    result_url = page.url
    assert parse_qs(urlsplit(result_url).query)["scope"] == ["read-text"]
    path = shown / "b" / "_state.json"
    state = json.loads(path.read_text())
    state["chapters"].reverse()
    path.write_text(json.dumps(state))
    row.get_by_role("button", name="从这里阅读").click()
    expect(page).to_have_url(re.compile(r"/reader/b\?read_hit="))
    mark = page.locator("#paper mark")
    expect(mark).to_have_text(QUERY)
    expect(mark).to_be_in_viewport()
    expect(mark.locator("..")).to_be_focused()
    assert submitted == [{"anchor": item["anchor"], "read": True}] * 2
    coordinates = mark.evaluate("""m => [m.dataset.sourceStart, m.dataset.sourceEnd,
        [...m.parentElement.parentElement.children].indexOf(m.parentElement)]""")
    prefix = f"🧭{QUERY}{UNSEEN}｜b岸记录 "
    assert coordinates == [str(len(prefix.encode("utf-16-le")) // 2),
                           str(len((prefix + QUERY).encode("utf-16-le")) // 2), item["anchor"]["paragraph"]]
    assert page.evaluate("displayedChapter.index") == 4
    capture(page, f"原段-{width}")
    page.go_back()
    expect(page).to_have_url(result_url)
    expect(page.get_by_label("搜索已读原文")).to_have_value(QUERY)
    expect(page.locator("#read-page")).to_have_text("第 2 页")
    expect(page.locator("#read-hits")).to_contain_text(item["excerpt"])
    page.get_by_role("button", name="上一页").click()
    expect(page.locator("#read-page")).to_have_text("第 1 页")
    expect(page.locator("#read-hits li")).to_have_count(30)
    assert not errors


@pytest.mark.parametrize("when", ["source-before-click", "text-after-click"])
def test_stale_hit_cannot_open_a_neighbor_or_overwrite_progress(shown, reader_browser, when):
    base, page = reader_browser
    search(page, base)
    results_url = page.url
    path = shown / "a" / "_state.json"
    body = shown / "a" / (cache_key_of(URL) + ".cache")
    if when == "source-before-click":
        state = json.loads(path.read_text())
        state["book"]["source_uid"] = "替换后的同名版本"
        path.write_text(json.dumps(state))
    replies, writes = [], []
    def intervene(route):
        if when == "text-after-click" and "/reader/a" in page.url:
            body.write_text(body.read_text() + "\n同样的命中仍留在原位置。")
        route.continue_()
    page.route("**/locations/resolve", intervene)
    page.on("response", lambda r: replies.append(r.status) if r.url.endswith("/locations/resolve") else None)
    page.on("request", lambda r: writes.append(r.url) if r.method == "POST" and
            (r.url.endswith("/progress") or r.url.endswith("/recap/passages")) else None)
    page.locator("#read-hits li").first.get_by_role("button").click()
    if when == "source-before-click":
        expect(page.locator("#notice")).to_have_attribute("data-error", "")
        assert page.url == results_url and replies == [409]
        expect(page.get_by_label("搜索已读原文")).to_have_value(QUERY)
    else:
        expect(page.locator("#paper")).to_contain_text("重新")
        expect(page.locator("#paper mark, #paper .body")).to_have_count(0)
        assert replies == [200, 409]
        page.go_back()
        expect(page).to_have_url(results_url)
    assert not writes


def test_real_visible_slice_is_the_only_searchable_preview(shelf):
    base, page, add = shelf
    key = add([LONG])
    page.set_viewport_size({"width": 360, "height": 720})
    span = assert_visible_slice(page, recorded(page, lambda: page.goto(f"{base}/reader/{key}?ch=1")))
    visible = LONG[span["start"]:span["end"]]
    match = re.search(r"🧭测点\d+。", visible)
    assert match and span["end"] < len(LONG)
    page.goto(base + "/shelves?view=search")
    page.get_by_role("link", name="已读正文", exact=True).click()
    query = page.get_by_label("搜索已读原文")
    query.fill("最终的站名")
    query.press("Enter")
    expect(page.locator("#notice")).to_contain_text("没有匹配")
    expect(page.locator("#read-hits li")).to_have_count(0)
    query.fill(match[0])
    with page.expect_response(lambda r: "/api/shelves/read-text?" in r.url) as res:
        query.press("Enter")
    item, = res.value.json()["items"]
    assert item["excerpt"] in visible
    expect(page.locator("#read-hits li p").last).to_have_text(item["excerpt"])
    page.locator("#read-hits li button").click()
    expect(page.locator("#paper mark")).to_have_text(match[0])
    expect(page.locator("#paper mark")).to_be_in_viewport()
    page.reload()
    expect(page.locator("#paper mark")).to_have_text(match[0])
    page.go_back()
    expect(query).to_have_value(match[0])


def test_empty_scan_page_and_cursor_restart_keep_the_original_query(shown, reader_browser, monkeypatch):
    from engine import read_text_search

    monkeypatch.setattr(read_text_search, "PAGE_BOOKS", 1)
    base, page = reader_browser
    # The first edition now has no recorded text in its current version.
    folder = shown / "a"
    path = folder / "_state.json"
    state = json.loads(path.read_text())
    state["book"]["source_uid"] = "再版"
    path.write_text(json.dumps(state))
    page.goto(base + "/shelves?view=search")
    page.get_by_role("link", name="已读正文").click()
    query = page.get_by_label("搜索已读原文")
    query.fill(QUERY)
    query.press("Enter")
    expect(page.locator("#notice")).to_contain_text("本页没有命中，可继续查找")
    page.get_by_role("button", name="下一页").click()
    expect(page.locator("#read-hits li")).to_have_count(1)
    expect(page.locator("#read-hits li mark")).to_have_text(QUERY)
    # A fresh request for the current cursor after the shelf changes must allow
    # the user to restart the original query, including in a bookmarked tab.
    path = shown / "c"
    path.mkdir()
    (path / "_state.json").write_text(json.dumps(state))
    (path / (cache_key_of(URL) + ".cache")).write_text("增补资料。")
    chapter = page.request.get(base + "/api/books/c/chapter/1").json()
    assert page.request.post(base + "/api/books/c/recap/passages", data={
        "chapter_url": URL, "revision": chapter["revision"],
        "passages": [{"paragraph": 0, "start": 0, "end": 2}],
    }).ok
    page.reload()
    expect(page.locator("#notice")).to_have_attribute("data-error", "")
    page.get_by_role("button", name="重新查找").click()
    expect(query).to_have_value(QUERY)
    expect(page.locator("#notice")).to_contain_text("本页没有命中，可继续查找")
    assert "cursor" not in parse_qs(urlsplit(page.url).query)


def test_typing_while_search_script_loads_preserves_the_first_submission(reader_browser):
    base, page = reader_browser
    # The server has already rendered an editable GET form while the browser
    # is still waiting for the script that displays the result list.
    held = []
    page.route("**/shelf_read_text.js", lambda route: held.append(route), times=1)
    with page.expect_request(lambda req: req.url.endswith("/shelf_read_text.js")):
        page.goto(base + "/shelves?view=search&scope=read-text&q=", wait_until="commit")
    query = page.get_by_label("搜索已读原文")
    query.fill("潮汐")
    assert len(held) == 1
    held.pop().continue_()
    expect(page).to_have_title("已读正文 · 跨书目搜索")
    expect(query).to_have_value("潮汐")
    with page.expect_response(lambda r: "/api/shelves/read-text?" in r.url) as search:
        query.press("Enter")
    assert parse_qs(urlsplit(search.value.url).query)["q"] == ["潮汐"]
    expect(page.locator("#notice")).to_contain_text("没有匹配")
