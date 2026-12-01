from datetime import datetime

from test_reading_stats import span


def test_goal_from_recent_shelf_and_failed_save(reader_browser, tmp_path, monkeypatch):
    from playwright.sync_api import expect
    from server import state, reading_stats

    base, page = reader_browser
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    # Use the actual local day of this Chrome instance, with noon as the fixed clock.
    day = page.evaluate("new Date().toLocaleDateString('sv-SE')")
    now = int(datetime.fromisoformat(day+'T12:00:00+00:00').timestamp()) * 1000
    monkeypatch.setattr(reading_stats, "now_ms", lambda: now)
    assert page.request.post(base+"/api/reading-stats/intervals", data={"intervals":[span("minute", now-60000, 60000)]}).ok
    page.set_viewport_size({"width":320, "height":740})
    page.goto(base+"/library?tab=recent")
    page.get_by_role("link", name="阅读目标").press("Enter")
    field = page.get_by_role("spinbutton", name="每天的目标（分钟）")
    save = page.get_by_role("button", name="保存目标")
    expect(page.locator("#goal")).to_be_focused()
    field.fill("1")
    save.press("Enter")
    expect(page.locator("#streak")).to_have_text("连续达标 1 天 · 最长 1 天 · 累计达标 1 天")
    expect(page.locator("#goal-notice")).to_have_text("每日目标已保存。")
    page.route("**/api/reading-stats/goal", lambda r:r.fulfill(status=503, json={"ok":False,"error":"暂时无法保存"}))
    field.fill("2")
    save.click()
    expect(page.locator("#goal-notice")).to_contain_text("保存未确认")
    page.reload()
    expect(field).to_have_value("1")
    page.unroute("**/api/reading-stats/goal")
    field.fill("0")
    save.click()
    expect(page.locator("#goal-notice")).to_have_text("已关闭每日目标。")
    expect(page.locator("#streak")).to_contain_text("连续达标 0 天")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
