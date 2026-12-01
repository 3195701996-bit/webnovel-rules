"""Real keyboard and network interactions on the bookshelf, with a synthetic local store."""
import json

import pytest

expect = pytest.importorskip("playwright.sync_api").expect
FAVORITES = "/api/manga/favorites"
NAMES = {"coast": "沿岸测绘", "ridge": "山脊测绘"}


@pytest.fixture
def visit(isolated_comic_library, reader_browser, monkeypatch):
    from server import manga_api

    client, root = isolated_comic_library
    base, page = reader_browser
    (root / "favorites.json").write_text(json.dumps(
        {f"mangadex:{cid}": {"title": title, "ts": i + 1}
         for i, (cid, title) in enumerate(NAMES.items())}, ensure_ascii=False))
    # A returning session has checked this engine already. No source requests are needed.
    instance = client.get("/api/health").json["runtime"]["instance_id"]
    page.add_init_script("sessionStorage.setItem(" + json.dumps("manga-favorite-update-check:" + instance) + ", '1')")
    monkeypatch.setattr(manga_api, "_manga_check_one", lambda *a, **kw: pytest.fail("unexpected source check"))
    monkeypatch.setattr(manga_api, "_manga_stats_get", lambda *a: {"verified_chapters": 0})
    page.on("dialog", lambda dialog: dialog.accept())
    return base, page


def follow_url(base, cid):
    return base + FAVORITES + "/mangadex/" + cid


def remove_button(page, cid):
    card = page.locator(".favorite-manga-card").filter(has_text=NAMES[cid])
    return card.get_by_role("button", name="取消收藏", exact=True)


def remove(base, page, cid):
    with page.expect_response(follow_url(base, cid) + "?undo=1") as result:
        button = remove_button(page, cid)
        button.focus()
        page.keyboard.press("Enter")
    assert result.value.ok and result.value.json()["removed"]
    expect(button).to_have_count(0)
    return page.get_by_role("button", name="撤销取消收藏《" + NAMES[cid] + "》")


@pytest.mark.parametrize("width", [320, 1200])
def test_separate_keyboard_undo_and_page_navigation(visit, width):
    base, page = visit
    page.set_viewport_size({"width":width, "height":650})
    page.goto(base + "/library?tab=favorites")
    coast = remove(base, page, "coast")
    expect(coast).to_be_focused()
    ridge = remove(base, page, "ridge")
    expect(ridge).to_be_focused()
    for action in (coast, ridge):
        expect(action).to_be_in_viewport()
        assert action.evaluate("""b => {const r=b.getBoundingClientRect();
            return r.left >= 0 && r.right <= innerWidth && r.height >= 44 &&
                b.contains(document.elementFromPoint(r.x+r.width/2, r.y+r.height/2));}""")
    coast.focus()
    with page.expect_response(follow_url(base, "coast") + "/undo") as undone:
        page.keyboard.press("Enter")
    assert undone.value.json() == {"ok": True, "restored": True}
    expect(remove_button(page, "coast")).to_be_focused()
    expect(page.get_by_text("《沿岸测绘》已恢复收藏。", exact=True)).to_be_visible()
    expect(ridge).to_be_visible()
    page.get_by_role("link", name="最近阅读", exact=True).click()
    page.go_back()
    expect(remove_button(page, "coast")).to_be_visible()
    expect(ridge).to_have_count(0)
    expect(remove_button(page, "ridge")).to_have_count(0)
    page.reload()
    expect(remove_button(page, "coast")).to_be_visible()
    expect(page.get_by_role("region", name="收藏操作反馈").get_by_role("button")).to_have_count(0)
    assert not page.request.get(follow_url(base, "ridge")).json()["favorite"]


def test_offline_and_lost_reply_do_not_report_success(visit):
    base, page = visit
    page.goto(base + "/library?tab=favorites")
    page.wait_for_load_state("networkidle")  # The returning-session check refreshes this list once.
    coast = remove_button(page, "coast")
    expect(coast).to_be_visible()
    page.context.set_offline(True)
    coast.click()
    expect(page.get_by_text("《沿岸测绘》的取消结果未确认，请刷新收藏核对。", exact=True)).to_be_visible()
    expect(coast).to_be_enabled()
    page.context.set_offline(False)
    assert page.request.get(follow_url(base, "coast")).json()["favorite"]
    action = remove(base, page, "coast")
    page.context.set_offline(True)
    action.click()
    expect(page.get_by_text("未能确认《沿岸测绘》是否恢复", exact=False)).to_be_visible()
    expect(action).to_be_enabled()
    page.context.set_offline(False)
    # Server commits the retry, but the HTTP response is lost on the way back to the page.
    def lose_reply(route):
        assert route.fetch().json()["restored"]
        route.abort("failed")
    page.route(follow_url(base, "coast") + "/undo", lose_reply, times=1)
    with page.expect_event("requestfailed", predicate=lambda r: r.url.endswith("/undo")):
        action.click()
    expect(action).to_be_enabled()
    expect(page.get_by_text("《沿岸测绘》已恢复收藏。", exact=True)).to_have_count(0)
    with page.expect_response(follow_url(base, "coast") + "/undo") as replayed:
        action.click()
    assert replayed.value.status == 410
    expect(remove_button(page, "coast")).to_be_visible()
    expect(action).to_have_count(0)


def test_late_delete_acknowledgement_offers_no_expired_undo(visit):
    base, page = visit
    page.clock.install()
    page.goto(base + "/library?tab=favorites")
    url = follow_url(base, "coast") + "?undo=1"

    def delay_reply(route):
        response = route.fetch()
        assert response.json()["removed"]
        page.clock.fast_forward(16000)
        route.fulfill(response=response)

    page.route(url, delay_reply, times=1)
    remove_button(page, "coast").click()
    expect(page.get_by_text("《沿岸测绘》已取消收藏，撤销时间已过。", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="撤销取消收藏《沿岸测绘》")).to_have_count(0)
    expect(remove_button(page, "coast")).to_have_count(0)


def test_expiration_and_another_windows_new_favorite(visit):
    base, page = visit
    page.clock.install()
    page.goto(base + "/library?tab=favorites")
    coast = remove(base, page, "coast")
    page.clock.fast_forward(15500)
    expect(coast).to_have_count(0)
    expect(page.get_by_text("《沿岸测绘》的撤销时间已过。")).to_be_visible()
    expect(page.get_by_role("button", name="刷新", exact=True)).to_be_focused()
    assert not page.request.get(follow_url(base, "coast")).json()["favorite"]
    action = remove(base, page, "ridge")
    peer = page.context.browser.new_page()
    peer.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
    peer.goto(base + "/library?tab=recent")
    result = peer.evaluate("""async record => (await fetch('/api/manga/favorites', {
        method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(record)
    })).json()""", {"source": "mangadex", "comic_id": "ridge", "title": "另一窗口的收藏"})
    assert result["ok"]
    with page.expect_response(follow_url(base, "ridge") + "/undo") as conflict:
        action.click()
    assert conflict.value.status == 409
    expect(page.get_by_text("这部漫画的收藏已变更", exact=False)).to_be_visible()
    expect(page.locator(".favorite-manga-title", has_text="另一窗口的收藏")).to_be_visible()
    expect(action).to_have_count(0)
    peer.close()
