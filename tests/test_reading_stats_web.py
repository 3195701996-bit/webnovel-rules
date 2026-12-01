"""Chrome drives normal local novel and manga readers and the recent-reading shelf."""
from pathlib import Path
import sqlite3
import time

from test_cbz_import import archive, png


def test_readers_focus_offline_queue_and_heatmaps(reader_browser, monkeypatch, tmp_path):
    from playwright.sync_api import expect
    from server import state

    base, page = reader_browser
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    context = page.context.browser.new_context()
    context.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
    page = context.new_page()
    # Playwright enables focus emulation by default. Restore Chrome's actual
    # window focus so selecting a sibling tab interrupts the reading session.
    native_focus = context.new_cdp_session(page)
    sibling = context.new_page()
    context.new_cdp_session(sibling).send("Emulation.setFocusEmulationEnabled", {"enabled": False})
    page.bring_to_front()
    txt = "第一章 潮位记录\n" + "复核岸边的潮位与观测时间。\n" * 60
    novel = page.request.post(base + "/api/books/import", params={"filename": "潮位统计.txt"},
                              data=txt.encode(), headers={"Content-Type": "text/plain"}).json()["key"]
    manga = page.request.post(base + "/api/manga/import", params={"filename": "色卡统计.cbz"},
                              data=archive([("色卡/1.png", png("red")), ("色卡/2.png", png("blue"))])).json()["key"]
    def rows():
        with sqlite3.connect(Path(tmp_path) / "reading-stats.sqlite3") as db:
            return db.execute("SELECT kind, start_ms, end_ms FROM intervals ORDER BY start_ms").fetchall()

    def total():
        return page.request.get(base + "/api/reading-stats", params={"period":"week", "tz":"UTC"}).json()["total_ms"]

    assert total() == 0
    held = []
    page.route("**/chapter/1*", lambda route: held.append(route))
    page.goto(base + "/reader/" + novel + "?ch=1")
    expect(page.locator("#paper .loading")).to_be_visible()
    page.wait_for_timeout(350)
    assert not rows()
    loaded = time.time_ns() // 1_000_000
    for route in held:
        route.continue_()
    page.unroute("**/chapter/1*")
    expect(page.locator("#paper .body p").first).to_be_visible()
    with page.expect_response(lambda r: r.url.endswith("/reading-stats/intervals") and r.ok, timeout=16000):
        page.wait_for_function("document.hasFocus()")
    native_focus.send("Emulation.setFocusEmulationEnabled", {"enabled": False})
    sibling.bring_to_front()
    page.wait_for_function("!document.hasFocus()", polling=50, timeout=3000)
    page.wait_for_timeout(350)  # let the final blur interval reach disk
    before = rows()
    assert before and all(kind == "novel" and start >= loaded - 200 for kind, start, end in before)
    page.wait_for_timeout(5300)
    assert rows() == before

    page.bring_to_front()
    page.goto(base + "/manga_reader?source=local_cbz&catalog=local&cid=" + manga)
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    context.set_offline(True)
    page.wait_for_timeout(6500)
    native_focus.send("Emulation.setFocusEmulationEnabled", {"enabled": False})
    sibling.bring_to_front()
    page.wait_for_function("!document.hasFocus()", polling=50, timeout=3000)
    page.wait_for_timeout(150)
    assert all(kind == "novel" for kind, _, _ in rows())
    page.close()  # pending native IndexedDB transaction survives the reader
    context.set_offline(False)
    sibling.set_viewport_size({"width": 320, "height": 780})
    sibling.goto(base + "/library?tab=recent")
    sibling.get_by_role("link", name="阅读统计", exact=True).click()
    expect(sibling.locator("#report")).to_be_visible()
    recorded = rows()
    assert sum(b-a for kind,a,b in recorded if kind == "manga") >= 5000
    buttons = sibling.locator("#calendar button")
    expect(buttons).to_have_count(7)
    for period, size in [("month", (28, 31)), ("year", (365, 366))]:
        sibling.locator("select[name=period]").select_option(period)
        sibling.get_by_role("button", name="查看", exact=True).click()
        sibling.wait_for_function("n => document.querySelectorAll('#calendar button').length >= n", arg=size[0])
        assert size[0] <= buttons.count() <= size[1]
    buttons.first.press("Enter")
    expect(sibling.locator("#selected-day")).to_contain_text("01-01")
    assert sibling.evaluate("document.documentElement.scrollWidth <= innerWidth")
    context.close()
