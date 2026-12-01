"""Real Chrome → inbox → daily plan → managed worker at a real minute boundary."""
import json
import time
from datetime import datetime, timedelta

import pytest

from test_favorite_schedule import API, library as schedule_library

library = schedule_library
expect = pytest.importorskip("playwright.sync_api").expect


def test_mobile_schedule_fires_at_wall_clock_and_wide_window_restores(library, reader_browser, tmp_path, monkeypatch):
    import app
    from server import runtime, state
    from engine.manga.base import ComicDetails, Chapter
    from server import manga_api
    # Run the actual source check and shelf snapshot, supplying only the source adapter.
    monkeypatch.setattr(manga_api, "_manga_check_one", state._manga_check_one)
    client, root, gid, calls = library
    chapters = [Chapter("1", "第1话")]
    class Source:
        def comic_info(self, cid):
            calls.append((cid, time.time()))
            return ComicDetails(id=cid, title="合成连载", publisher_next_date="2026-12-18" if cid == "a" else "",
                                chapters=list(chapters))
    monkeypatch.setattr(state, "_manga_adapter", lambda key: Source())
    fav = root / "favorites.json"
    records = json.loads(fav.read_text())
    records["xkcd:b"]["unread_count"] = 3
    fav.write_text(json.dumps(records))
    base, page = reader_browser
    print("Browser plugin not available; Chrome", page.context.browser.version, base)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.set_viewport_size(dict(width=390, height=844))
    page.goto(base + "/library?tab=favorites")
    expect(page.locator("#favorite-manga-check-status")).to_contain_text("已检查 3 部收藏")
    assert [cid for cid, _ in calls] == ["a", "b", "outside"]
    calls.clear()
    (root / "history.json").write_text(json.dumps({"xkcd:a": {"read_chapter_ids": ["1"]}}))
    chapters.append(Chapter("2", "第2话"))
    page.get_by_role("link", name="追更收件箱").click()
    page.get_by_role("link", name="检查计划").click()
    expect(page).to_have_title("检查计划 · 追更收件箱")
    assert page.url == base + "/manga_inbox/check-schedule"
    page.get_by_label("启用定时检查").check()
    page.get_by_label("所选收藏夹", exact=True).check()
    page.get_by_label("追连载", exact=True).check()
    page.get_by_label("跳过有未读章节的作品").check()
    # Leave enough time to commit the form before the boundary even at xx:xx:59.
    target = (datetime.now() + timedelta(seconds=64)).replace(second=0, microsecond=0)
    page.get_by_label("检查时间").fill(target.strftime("%H:%M"))
    page.get_by_role("button", name="保存计划").click()
    expect(page.get_by_role("status").filter(has_text="检查计划已保存")).to_be_visible()
    assert client.get(API).json["next_run_at"] == int(target.timestamp())
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path / "plan-390.png")
    service = runtime.RuntimeController(workers={"favorite-schedule":app._RUNTIME._workers["favorite-schedule"]})
    service.start(wsgi_app=None, env={"WR_BG_FAVORITE_SCHEDULE":"1"})
    assert service.worker_alive("favorite-schedule")
    try:
        deadline = target.timestamp() + 30
        while time.time() < deadline:
            run = client.get(API).json["last_run"]
            if run and run["status"] == "done":
                break
            time.sleep(1)
        assert run and run["status"] == "done", run
        assert run["skipped"] == 1 and run["succeeded"] == 1
        assert [row[0] for row in calls] == ["a"]
        assert target.timestamp() <= calls[0][1] < deadline
        print("minute", target.isoformat(), "source", calls, "persisted", run)
        page.set_viewport_size(dict(width=1280, height=820))
        page.reload()
        expect(page.get_by_label("追连载", exact=True)).to_be_checked()
        expect(page.get_by_role("status").filter(has_text="成功 1，失败 0，跳过 1")).to_be_visible()
        page.get_by_text("查看作品查更日期", exact=True).click()
        expect(page.get_by_text("出版方预告 · 2026-12-18", exact=True)).to_be_visible()
        page.screenshot(path=tmp_path / "plan-1280.png")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        assert errors == []
        page.get_by_role("link", name="返回追更收件箱", exact=False).click()
        expect(page).to_have_title("追更收件箱 · 我的书架")
        expect(page.get_by_role("heading", name="同名漫画")).to_be_visible()
        assert client.get("/api/manga/inbox?kind=main").json["total"] == 1
        fresh = page.context.browser.new_page()
        try:
            fresh.goto(base + "/library?tab=favorites")
            expect(fresh.locator("#favorite-manga-check-status")).to_contain_text("已按检查计划")
            assert [cid for cid, _ in calls] == ["a"]
        finally:
            fresh.close()
    finally:
        assert not service.stop()["workers_alive"]


def test_conflict_keeps_draft_until_explicit_save(library, reader_browser):
    client, _, gid, _ = library
    base, page = reader_browser
    page.goto(base + "/manga_inbox/check-schedule")
    page.set_viewport_size(dict(width=360, height=640))
    page.get_by_label("所选收藏夹", exact=True).check()
    page.get_by_label("追连载").check()
    page.get_by_label("检查时间").fill("07:55")
    other = client.get(API).json
    assert client.post(API, json=dict(other,time="11:25")).status_code == 200
    page.get_by_role("button", name="保存计划").press("Enter")
    expect(page.get_by_text("计划已在其他页面修改，请重读后确认")).to_be_visible()
    page.get_by_role("button", name="重新读取").click()
    expect(page.get_by_text("你的草稿已保留",exact=False)).to_be_visible()
    expect(page.get_by_label("检查时间")).to_have_value("07:55")
    expect(page.get_by_label("追连载")).to_be_checked()
    assert client.get(API).json["time"] == "11:25"
    page.get_by_role("button", name="保存计划").press("Enter")
    expect(page.get_by_text("检查计划已保存")).to_be_visible()
    assert client.get(API).json["shelf_ids"] == [gid]
