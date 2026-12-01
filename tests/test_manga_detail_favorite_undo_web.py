"""Undo from online manga details, using real subscriptions in a temporary library."""
import json

from manga_detail_web_actions import open_manga_tools, close_manga_tools

import pytest

from engine.manga.base import Chapter
import test_favorite_auto_download as subscription_fixtures
from test_favorite_auto_download import BOOK, FAVORITES, SOURCE

shelf = subscription_fixtures.shelf

expect = pytest.importorskip("playwright.sync_api").expect
MEMBER = f"{FAVORITES}/{SOURCE}/{BOOK}"
DETAIL = f"/manga_detail?source={SOURCE}&id={BOOK}"
TITLE = "测绘手记"


def open_detail(base, page):
    page.goto(base + DETAIL)
    expect(page).to_have_title(TITLE + " · 漫画详情")
    return page.locator(".op-fav")


def undo_button(page):
    return page.get_by_role("button", name=f"撤销取消收藏《{TITLE}》")


def remove(base, page, favorite):
    close_manga_tools(page)
    expect(favorite).to_have_attribute("data-fav", "1")
    favorite.focus()
    with page.expect_response(base + MEMBER + "?undo=1") as removed:
        page.keyboard.press("Enter")
    assert removed.value.request.method == "DELETE"
    receipt = removed.value.json()
    assert receipt["removed"] is True and receipt["undo_seconds"] == 15
    expect(undo_button(page)).to_be_focused()
    return receipt


@pytest.mark.parametrize("width", [320, 1200])
def test_detail_restores_subscription_and_focus(shelf, reader_browser, tmp_path, width):
    base, page = reader_browser
    page.set_default_timeout(6000)
    errors, dialogs = [], []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    def dismiss(dialog):
        dialogs.append(dialog.type)
        dialog.dismiss()
    page.on("dialog", dismiss)
    page.set_viewport_size({"width": width, "height": 700})
    if width == 320:
        device = page.context.new_cdp_session(page)
        device.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=700, deviceScaleFactor=2, mobile=True))
        device.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    shelf.baseline()
    shelf.manual_task(pause=True)
    shelf.rows.append(Chapter("tide", "第3话 潮位测量"))
    shelf.check()
    shelf.state(enabled=True, baseline_pending=False, pending_count=1)
    files = [shelf.root / "_favorites.json", *shelf.root.glob("_subscriptions/*.json"), *shelf.root.glob("_auto_download/*.json")]
    assert len(files) == 3
    original = {f: json.loads(f.read_text()) for f in files}
    inbox = base + "/api/manga/inbox?kind=main"
    notices = page.request.get(inbox).json()["items"]
    assert [row["chapter_id"] for row in notices] == ["tide"]
    instance = page.request.get(base + "/api/health").json()["runtime"]["instance_id"]
    page.add_init_script("sessionStorage.setItem(" + json.dumps("manga-favorite-update-check:" + instance) + ", '1')")
    page.goto(base + "/library?tab=favorites")
    listed = page.request.get(base + FAVORITES).json()["favorites"]
    shelf_title = next(row["title"] for row in listed if row["source"] == SOURCE and row["comic_id"] == BOOK)
    entry = page.get_by_role("link", name=f"打开《{shelf_title}》完整目录")
    entry.press("Enter")
    expect(page).to_have_title(TITLE + " · 漫画详情")
    favorite = page.locator(".op-fav")
    auto = page.get_by_role("switch", name="自动下载新章")
    open_manga_tools(page)
    expect(auto).to_be_checked()
    receipt = remove(base, page, favorite)
    expect(favorite).to_have_attribute("data-fav", "0")
    expect(page.locator("#favorite-auto-download")).to_have_attribute("hidden", "")
    assert not page.request.get(base + MEMBER).json()["favorite"]
    assert all(not f.exists() for f in files[1:])
    assert page.request.get(inbox).json()["items"] == []
    undo = undo_button(page)
    expect(undo).to_be_in_viewport()
    assert undo.evaluate("""b => { const r = b.getBoundingClientRect();
        return r.left >= 0 && r.right <= innerWidth && r.height >= 44 &&
            b.contains(document.elementFromPoint(r.x + r.width/2, r.y + r.height/2)); }""")
    page.screenshot(path=tmp_path / f"detail-undo-{width}.png")
    with page.expect_response(base + MEMBER + "/undo") as restored:
        page.keyboard.press("Enter")
    assert restored.value.request.post_data_json == {"undo_token": receipt["undo_token"]}
    assert restored.value.json() == {"ok": True, "restored": True}
    expect(favorite).to_be_focused()
    expect(favorite).to_have_attribute("data-fav", "1")
    open_manga_tools(page)
    expect(auto).to_be_checked()
    expect(page.locator("#auto-download-status")).to_contain_text("待入队 1 章")
    assert {f: json.loads(f.read_text()) for f in files} == original
    assert page.request.get(inbox).json()["items"] == notices
    shelf.state(enabled=True, baseline_pending=False, pending_count=1)
    page.reload()
    open_manga_tools(page)
    expect(auto).to_be_checked()
    expect(undo).to_have_count(0)
    close_manga_tools(page)
    page.get_by_role("link", name="← 返回书架").click()
    expect(entry).to_be_visible()
    expect(page.locator(".favorite-manga-card").filter(has=entry).get_by_role("button", name="取消收藏")).to_be_visible()
    assert not dialogs and not errors


def test_detail_deadline_conflict_and_fresh_add(shelf, reader_browser, monkeypatch):
    from server import manga_favorite_undo

    base, page = reader_browser
    shelf.baseline()
    favorite = open_detail(base, page)
    undo = undo_button(page)
    started = page.evaluate("performance.now()")
    remove(base, page, favorite)
    expect(favorite).to_be_enabled()
    expect(undo).to_have_count(0, timeout=18000)
    assert page.evaluate("performance.now()") - started >= 14900
    expect(page.get_by_text("的撤销时间已过。", exact=False)).to_be_visible()
    expect(favorite).to_be_focused()
    assert not page.request.get(base + MEMBER).json()["favorite"]
    # An explicit add starts a new subscription with auto-download off.
    favorite.press("Enter")
    expect(favorite).to_have_attribute("data-fav", "1")
    open_manga_tools(page)
    expect(page.get_by_role("switch", name="自动下载新章")).not_to_be_checked()
    shelf.state(enabled=False, baseline_pending=False)
    remove(base, page, favorite)
    expect(favorite).to_be_enabled()
    now = manga_favorite_undo.monotonic
    monkeypatch.setattr(manga_favorite_undo, "monotonic", lambda: now() + 16)
    with page.expect_response(base + MEMBER + "/undo") as expired:
        undo.press("Enter")
    assert expired.value.status == 410
    expect(undo).to_have_count(0)
    expect(favorite).to_be_focused()
    expect(favorite).to_have_attribute("data-fav", "0")
    favorite.press("Enter")
    remove(base, page, favorite)
    expect(favorite).to_be_enabled()
    # Independent writer subscribes again while the detail page still holds its receipt.
    assert page.request.post(base + FAVORITES, data={"source": SOURCE, "comic_id": BOOK, "title": "新版手记"}).ok
    stored = (shelf.root / "_favorites.json").read_bytes()
    with page.expect_response(base + MEMBER + "/undo") as conflict:
        undo.press("Enter")
    assert conflict.value.status == 409
    expect(undo).to_have_count(0)
    expect(page.get_by_text("这部漫画的收藏已变更", exact=False)).to_be_visible()
    expect(favorite).to_be_focused()
    expect(favorite).to_have_attribute("data-fav", "1")
    assert (shelf.root / "_favorites.json").read_bytes() == stored
    shelf.state(enabled=False)


def test_fast_undo_ignores_earlier_membership_read_and_visit_receipt(shelf, reader_browser):
    base, page = reader_browser
    shelf.baseline()
    favorite = open_detail(base, page)
    auto = page.get_by_role("switch", name="自动下载新章")
    open_manga_tools(page)
    expect(auto).to_be_checked()
    late = []
    def hold_read(route):
        response = route.fetch()
        assert response.json() == {"favorite": False}
        late.append((route, response))
    page.route(base + MEMBER, hold_read, times=1)
    remove(base, page, favorite)
    undo = undo_button(page)
    undo.press("Enter")
    open_manga_tools(page)
    expect(auto).to_be_checked()
    assert len(late) == 1
    with page.expect_event("requestfinished", predicate=lambda r: r == late[0][0].request):
        late[0][0].fulfill(response=late[0][1])
    expect(favorite).to_have_attribute("data-fav", "1")
    open_manga_tools(page)
    expect(auto).to_be_checked()
    remove(base, page, favorite)
    page.reload()
    expect(favorite).to_have_attribute("data-fav", "0")
    expect(undo).to_have_count(0)
    assert not page.request.get(base + MEMBER).json()["favorite"]

def test_restore_read_failure_offers_retry_and_manual_refollow_discards_receipt(shelf, reader_browser):
    base, page = reader_browser
    shelf.baseline()
    favorite = open_detail(base, page)
    remove(base, page, favorite)
    expect(favorite).to_have_attribute("data-fav", "0")
    page.route(base + MEMBER, lambda r: r.fulfill(status=503, json={"error": "收藏暂时不可读"}), times=1)
    undo_button(page).press("Enter")
    retry = page.locator("#favorite-error").get_by_role("button", name="重试")
    expect(retry).to_be_focused()
    expect(favorite).to_be_disabled()
    expect(page.get_by_role("region", name="收藏操作反馈")).to_contain_text("已恢复收藏。收藏状态暂时无法刷新")
    retry.press("Enter")
    open_manga_tools(page)
    expect(page.get_by_role("switch", name="自动下载新章")).to_be_checked()
    remove(base, page, favorite)
    expect(favorite).to_have_attribute("data-fav", "0")
    favorite.press("Enter")
    expect(undo_button(page)).to_have_count(0)
    expect(favorite).to_have_attribute("data-fav", "1")
    shelf.state(enabled=False, pending_count=0)
