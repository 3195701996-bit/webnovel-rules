"""Real Chrome enters from each edition's own detail and confirms actual reader content."""
import os
from pathlib import Path

import pytest
import test_book_transfer
from test_manga_read_lists import comic
from test_novel_annotations import select, put

expect = pytest.importorskip("playwright.sync_api").expect
activity_libraries = test_book_transfer.libraries


@pytest.mark.parametrize("kind", ["novel", "manga"])
def test_reader_and_detail_activity(kind, reader_browser, activity_libraries):
    client, use = activity_libraries
    use("browser")
    base, page = reader_browser
    page.set_viewport_size({"width":375, "height":840})
    work = {"kind":kind}
    if kind == "novel":
        work["key"] = client.post("/api/books/import?filename=测量记录.txt", data="第一章 起点\n地图上的河流。\n第二章 终点\n河口布置浮标。".encode()).json["key"]
        location = "/novel_detail?catalog=local&key=" + work["key"]
        menu = "#novel-tools summary"
        normal = "#read-btn"
        restart = "#activity-reread"
        chapter = "/api/books/" + work["key"]
        put(client, chapter + "/annotations", select(client, chapter, "地图上的河流。"))
    else:
        archive = comic({"Series":"测量记录","Number":"1"}, "测量记录", (44,100,120))
        work.update(source="local_cbz", key=client.post("/api/manga/import?filename=测量记录.cbz", data=archive).json["key"])
        location = "/manga_detail?catalog=local&source=local_cbz&id=" + work["key"]
        menu = "#detail-more-button"
        normal = "#continue-btn"
        restart = "#read-first"

    def activity():
        return client.get("/api/book-activity", query_string=work).json["events"]

    def open_activity():
        page.goto(base + location)
        page.locator(menu).click()
        page.get_by_role("link", name="阅读活动", exact=True).focus()
        page.keyboard.press("Enter")
        expect(page.get_by_role("heading", name="阅读活动", exact=True)).to_be_visible()
        expect(page.locator('#days li[data-type=added]')).to_have_count(1)

    open_activity()
    if kind == "novel":
        expect(page.locator('#days li[data-type=annotation]')).to_have_count(1)
    assert not {e["type"] for e in activity()} & {"reread","session"}
    page.get_by_role("link", name="返回作品详情", exact=False).click()
    expect(page.locator(normal)).to_be_enabled()
    # Hold up the actual body/image. Loading the reader alone cannot start a session.
    intercepted = []
    def hold(route):
        intercepted.append(route)
    pattern = "**/chapter/*/img/*" if kind == "manga" else "**/chapter/1*"
    page.route(pattern, hold)
    page.locator(normal).click()
    page.wait_for_url("**/manga_reader?**" if kind == "manga" else "**/reader/**")
    for _ in range(80):
        if intercepted:
            break
        page.wait_for_timeout(50)
    assert intercepted
    assert not {e["type"] for e in activity()} & {"session","reread"}
    page.unroute(pattern, hold)
    with page.expect_response(lambda r: r.url.endswith("/api/book-activity/sessions")) as write:
        for route in intercepted:
            route.continue_()
    assert write.value.ok
    if kind == "manga":
        page.wait_for_function("Array.from(document.querySelectorAll('#stage img')).some(i=>i.complete && i.naturalWidth > 0)")
        hist = client.get("/api/manga/history", query_string={"source":"local_cbz","comic_id":work["key"]}).json["history"]
        assert hist
        assert client.post(f"/api/manga/local_cbz/{work['key']}/bookmarks", json=dict(chapter_id=hist[0]["chapter_id"],page=1,label="测量图")).status_code == 200
    else:
        expect(page.get_by_text("地图上的河流。", exact=True).first).to_be_visible()
        pos = select(client, chapter, "地图上的河流。")
        assert client.post(chapter+"/progress", json=dict(idx=1, pct=20, chapter_url=pos["url"], name="起点")).json["ok"]
    with page.expect_response(lambda r: r.url.endswith("/api/book-activity/sessions")):
        page.reload()
    assert [e["type"] for e in activity()].count("session") == 1
    page.goto(base + location)
    page.locator(menu).click()
    with page.expect_response(lambda r: r.url.endswith("/api/book-activity/sessions")) as write:
        page.locator(restart).click()
    assert write.value.ok
    with page.expect_response(lambda r: r.url.endswith("/api/book-activity/sessions")):
        page.reload()
    open_activity()
    types = [e["type"] for e in activity()]
    assert types.count("session") == types.count("reread") == 1
    if kind == "manga":
        expect(page.locator('#days li[data-type=bookmark]')).to_have_count(1)
    old = page.locator("#days time").evaluate_all("xs => xs.map(x=>x.dateTime)")
    with page.expect_response(lambda r: "/api/book-activity?" in r.url and "order=asc" in r.url):
        page.get_by_label("时间顺序").select_option("asc")
    expect(page.locator("#days li")).to_have_count(len(old))
    assert page.locator("#days time").evaluate_all("xs => xs.map(x=>x.dateTime)") == old[::-1]
    proof = os.environ.get("WR_ACTIVITY_EVIDENCE")
    if proof:
        page.screenshot(path=str(Path(proof) / f"{kind}-activity.png"))
    page.route("**/api/book-activity?**", lambda r: r.abort())
    page.reload()
    expect(page.get_by_text("暂时无法读取本书活动", exact=False)).to_be_visible()
    expect(page.get_by_text("本书暂无可核实日期的活动", exact=False)).to_have_count(0)


def test_offline_retry_and_calendar_pages(activity_libraries, reader_browser):
    from uuid import UUID
    client, use = activity_libraries
    use("retry")
    base, page = reader_browser
    key = client.post("/api/books/import?filename=岸线.txt", data="第一章 灯塔\n前往北岸灯塔。".encode()).json["key"]
    work = dict(kind="novel", key=key)
    failed = []
    def interrupt(route):
        failed.append(route.request.post_data_json)
        route.abort()
    page.route("**/api/book-activity/sessions", interrupt)
    page.goto(base + "/reader/" + key + "?ch=1")
    expect(page.get_by_text("前往北岸灯塔。", exact=True).first).to_be_visible()
    page.wait_for_function("Object.keys(localStorage).some(k => k.startsWith('book-activity:pending:'))")
    page.wait_for_timeout(100)
    assert failed
    original = failed[0]
    assert not any(e["type"] == "session" for e in client.get("/api/book-activity", query_string=work).json["events"])
    page.goto(base + "/novel_detail?key=" + key)
    page.locator("#novel-tools summary").click()
    page.unroute("**/api/book-activity/sessions", interrupt)
    page.get_by_role("link", name="阅读活动", exact=True).click()
    expect(page.locator('li[data-type=session]')).to_have_count(1)
    visible = client.get("/api/book-activity", query_string=work).json["events"]
    saved = next(e for e in visible if e["type"] == "session")
    assert saved["at_ms"] == original["at_ms"] and saved["id"].endswith(original["session_id"])
    for n in range(52):
        payload = dict(work, mode="read", session_id=str(UUID(int=n)), at_ms=1728000000000 + (n//26)*86400000)
        assert client.post("/api/book-activity/sessions", json=payload).status_code == 200
    page.reload()
    expect(page.locator("#days li")).to_have_count(40)
    page.get_by_role("button", name="加载更多").click()
    expect(page.locator('li[data-type=session]')).to_have_count(53)
    assert page.locator("#days li").count() == 52 + len(visible)
    headings = page.locator("#days h2").all_text_contents()
    assert len(headings) == len(set(headings)) >= 3
    expect(page.locator("#load")).to_be_hidden()
