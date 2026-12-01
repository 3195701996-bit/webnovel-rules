"""Daily portions in real Chrome, using an original surveying manual on a loopback shelf."""
from novel_reader_controls import reveal_reader_tools
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from engine.app_utils import cache_key_of

expect = pytest.importorskip("playwright.sync_api").expect

TITLE = "河岸工程测量作业手册"
FIRST, SECOND = "重复观测与现场复核", "收站签核"
# Repeated excerpts, including astral characters, deliberately defeat indexOf-based jumps.
LINE = "🧭架平仪器，回测基准点，记录往返高差。" * 1200
LAST = "复核员核对原始观测记录，签署交接表。"
NAME = "每日分段阅读计划"
DAY = "2026-12-01"
START = datetime.fromisoformat(DAY + "T00:10:00+08:00")


def manual():
    assert len(LINE) > 20000
    buffer = BytesIO()
    with ZipFile(buffer, "w", compression=ZIP_DEFLATED) as z:
        z.writestr("META-INF/container.xml",
                   '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
        z.writestr("book.opf", f"""<package><metadata><title>{TITLE}</title><creator>测量组</creator></metadata>
            <manifest><item id="a" href="a.xhtml" media-type="application/xhtml+xml"/>
            <item id="b" href="b.xhtml" media-type="application/xhtml+xml"/>
            <item id="nav" href="nav.xhtml" properties="nav" media-type="application/xhtml+xml"/></manifest>
            <spine><itemref idref="a"/><itemref idref="b"/></spine></package>""")
        z.writestr("nav.xhtml", f"""<html xmlns:epub="http://www.idpf.org/2007/ops"><body>
            <nav epub:type="toc"><ol><li><a href="a.xhtml">{FIRST}</a></li>
            <li><a href="b.xhtml">{SECOND}</a></li></ol></nav></body></html>""")
        for path, title, body in (("a", FIRST, LINE), ("b", SECOND, LAST)):
            z.writestr(path + ".xhtml", f"<html><body><h1>{title}</h1><p>{body}</p></body></html>")
    return buffer.getvalue()


def button(root, text):
    return root.get_by_role("button", name=text, exact=True)


@dataclass
class Book:
    page: object
    api: str
    reader: str
    directory: Path
    original: bytes
    server_time: datetime = START

    def advance_days(self, days, *, wall_only=False):
        self.server_time += timedelta(days=days)
        if wall_only:
            self.page.clock.set_system_time(self.server_time)
        else:
            self.page.clock.fast_forward(days * 86_400_000)

    def open(self, day=DAY, code=200):
        reveal_reader_tools(self.page)
        toggle = button(self.page, "目录")
        if toggle.is_visible() and toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
        with self.page.expect_response(self.api + "/daily-plan?day=" + day) as opened:
            button(self.page, NAME).click()
        assert opened.value.status == code, opened.value.text()
        dialog = self.page.get_by_role("dialog", name=NAME)
        expect(dialog).to_be_visible()
        return dialog

    def action(self, dialog, label, body, status=200):
        with self.page.expect_response(self.api + "/daily-plan") as saved:
            button(dialog, label).click()
        res = saved.value
        assert res.request.method == "POST" and res.request.post_data_json == body
        assert res.status == status, res.text()
        return res.json()

    def get(self, path):
        res = self.page.request.get(self.api + path)
        assert res.ok, res.text()
        return res

    def create(self, dialog, size=1500, token=""):
        dialog.get_by_role("spinbutton").fill(str(size))
        payload = {"action": "create", "day": DAY, "revision": token, "target_chars": size}
        return self.action(dialog, "重新制定计划" if token else "创建计划", payload)["plan"]


@pytest.fixture
def book(reader_browser, monkeypatch, tmp_path):
    from server import novel_api, reading_stats, state

    base, browser_page = reader_browser
    page = browser_page.context.browser.new_page(timezone_id="Asia/Shanghai", viewport={"width": 1180, "height": 770})
    page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    data = manual()
    reply = page.request.post(base + "/api/books/import", params={"filename": TITLE + ".epub"},
                              headers={"Content-Type": "application/epub+zip"}, data=data)
    assert reply.status == 201, reply.text()
    key = reply.json()["key"]
    result = Book(page, base + "/api/books/" + key, base + "/reader/" + key,
                  tmp_path / "books" / key, data)
    errors = []

    def console(message):
        if message.type == "error" and not (
            message.text.startswith("Failed to load resource:") and "409" in message.text
        ):
            errors.append(message.text)

    page.on("console", console)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(5000)
    # At this instant UTC still has the preceding date.
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(reading_stats, "now_ms", lambda: int(result.server_time.timestamp() * 1000))
    page.clock.install(time=START)
    with page.expect_response(lambda r: r.url == result.api + "/progress" and r.request.method == "POST"):
        page.goto(result.reader + "?ch=2")
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    assert TITLE in page.title()
    yield result
    page.context.close()
    assert not errors


def test_daily_lifecycle_rollover_gap_and_preservation(book, tmp_path):
    page = book.page
    toc = book.get("").json()["chapters"]
    assert [c["name"] for c in toc] == [FIRST, SECOND]
    ch = book.get("/chapter/2").json()
    mark = {"url": ch["url"], "revision": ch["revision"], "paragraph": 0, "start": 0}
    assert page.request.post(book.api + "/bookmarks", data={"anchor": mark}).ok
    marks = book.get("/bookmarks").json()
    assert len(marks["items"]) == 1
    progress, export = book.get("/progress").json(), book.get("/txt").body()

    dialog = book.open()
    expect(dialog.get_by_role("spinbutton")).to_have_value("1500")
    for invalid in ("", "99", "20001", "999.5"):
        field = dialog.get_by_role("spinbutton")
        field.fill(invalid)
        button(dialog, "创建计划").click()
        assert not field.evaluate("el => el.checkValidity()")
    assert book.get("/daily-plan?day=" + DAY).json()["plan"] is None
    p = book.create(dialog, 20000)
    assert p["total"] >= 2 and p["portion"]["number"] == 1
    first = p["portion"]
    expect(button(dialog, "暂停计划")).to_be_visible()
    page.screenshot(path=tmp_path / "desktop-active.png")
    p = book.action(dialog, "暂停计划", {"action": "pause", "day": DAY, "revision": p["revision"]})["plan"]
    assert p["portion"] == first and not p["available"]
    expect(button(dialog, "完成本段")).to_be_disabled()
    expect(button(dialog, "阅读本段起点")).to_be_disabled()
    button(dialog, "关闭").click()
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    dialog = book.open()
    p = book.action(dialog, "恢复计划", {"action": "resume", "day": DAY, "revision": p["revision"]})["plan"]
    assert p["available"] and p["portion"] == first
    p = book.action(dialog, "完成本段", {"action": "complete", "day": DAY, "revision": p["revision"]})["plan"]
    second = p["portion"]
    assert p["completed"] == 1 and second["number"] == 2 and not p["available"]
    expect(dialog.get_by_role("status")).to_contain_text("2026-12-02")
    expect(button(dialog, "查看本段终点")).to_be_disabled()

    with page.expect_response(book.api + "/daily-plan?day=2026-12-02"):
        book.advance_days(1)
    expect(button(dialog, "完成本段")).to_be_enabled()
    # Keep the same tab, as on a device returning from sleep several days later.
    with page.expect_response(book.api + "/daily-plan?day=2026-12-06"):
        book.advance_days(4)
    p = book.get("/daily-plan?day=2026-12-06").json()["plan"]
    assert p["available"] and p["completed"] == 1 and p["portion"] == second
    day = "2026-12-06"
    while p["status"] != "done":
        p = book.action(dialog, "完成本段", {"action": "complete", "day": day, "revision": p["revision"]})["plan"]
        if p["status"] != "done":
            day = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
            with page.expect_response(book.api + "/daily-plan?day=" + day):
                book.advance_days(1)
    expect(dialog.get_by_role("status")).to_contain_text("全部完成")
    button(dialog, "关闭").click()
    expect(book.open(day).get_by_role("status")).to_contain_text("全部完成")
    assert book.get("/progress").json() == progress
    assert book.get("/bookmarks").json() == marks
    assert book.get("").json()["chapters"] == toc
    assert book.get("/original").body() == book.original and book.get("/txt").body() == export


@pytest.mark.parametrize("paged", [False, True], ids=["desktop-scroll", "mobile-paged"])
def test_exact_start_and_last_included_glyph_after_reflow(book, paged, tmp_path):
    page = book.page
    if paged:
        page.set_viewport_size({"width": 390, "height": 780})
        reveal_reader_tools(page)
        button(page, "阅读设置").click()
        page.get_by_label("阅读方式").select_option("paged")
        page.keyboard.press("Escape")
    dialog = book.open()
    p = book.create(dialog)
    part = p["portion"]
    if paged:
        expect(button(dialog, "暂停计划")).to_be_visible()
        page.screenshot(path=tmp_path / "mobile-active.png")
    for side, label in [("end", "查看本段终点"), ("start", "阅读本段起点")]:
        a = part[side]
        assert a["paragraph"] == 0
        expected = a["start"]
        assert expected == (part["chars"] - 1 if side == "end" else 0)
        with page.expect_response(book.api + "/locations/resolve") as checked:
            button(dialog, label).click()
        assert checked.value.request.post_data_json == {"read": True, "anchor": a}
        expect(dialog).to_be_hidden()
        expect(page.locator("#paper h1")).to_have_text(FIRST)
        mark = page.locator("#paper .body > p").nth(a["paragraph"]).locator("mark")
        expect(mark).to_have_text(a["quote"])
        expect(mark).to_be_in_viewport()
        assert mark.evaluate("m => Array.from(m.previousSibling.textContent).length") == expected
        if side == "end":
            page.set_viewport_size({"width": 680 if paged else 320, "height": 610})
            expect(mark).to_be_in_viewport()
            reveal_reader_tools(page)
            button(page, "阅读设置").click()
            page.locator("#m-fs-inc").click()
            page.keyboard.press("Escape")
            expect(mark).to_be_in_viewport()
            dialog = book.open()

    stored = book.get("/daily-plan?day=" + DAY).json()["plan"]
    assert stored["completed"] == 0 and stored["portion"] == part


def test_conflict_refresh_and_explicit_edition_replacement(book):
    page = book.page
    dialog = book.open()
    p = book.create(dialog)
    # Another client pauses. Completing with the stale revision must only refresh.
    peer = page.request.post(book.api + "/daily-plan", data={"action": "pause", "day": DAY, "revision": p["revision"]})
    assert peer.ok, peer.text()
    with page.expect_response(book.api + "/daily-plan?day=" + DAY):
        conflict = book.action(dialog, "完成本段", {"action": "complete", "day": DAY, "revision": p["revision"]}, 409)
    assert conflict["code"] == "conflict"
    expect(button(dialog, "恢复计划")).to_be_visible()
    expect(button(dialog, "完成本段")).to_be_disabled()
    p = peer.json()["plan"]

    # Edit only the temporary imported text. Its checksum now describes another edition.
    file = book.directory / (cache_key_of(p["portion"]["start"]["url"]) + ".cache")
    file.write_text(file.read_text(encoding="utf-8") + "\n补记桥台位移复测。", encoding="utf-8")
    changed = book.action(dialog, "恢复计划", {"action": "resume", "day": DAY, "revision": p["revision"]}, 409)
    assert changed["code"] == "edition_changed" and changed["revision"]
    expect(button(dialog, "重新制定计划")).to_be_visible()
    button(dialog, "关闭").click()
    dialog = book.open(code=409)
    expect(dialog.get_by_role("spinbutton")).to_have_value("1500")
    expect(button(dialog, "完成本段")).to_be_hidden()
    p = book.create(dialog, 1200, changed["revision"])
    assert p["target_chars"] == 1200 and p["completed"] == 0 and p["available"]


def test_changed_source_resolve_refreshes_edition_and_reopen_clears_errors(book):
    page = book.page
    dialog = book.open()
    p = book.create(dialog)
    a = p["portion"]["end"]
    ch = book.get("/chapter/1").json()
    assert ch["url"] == a["url"] and ch["revision"] == a["revision"]
    path = book.directory / (cache_key_of(ch["url"]) + ".cache")
    original = path.read_bytes()
    path.write_bytes(original + "\n补测。".encode())
    with (page.expect_response(book.api + "/daily-plan?day=" + DAY) as refreshed,
          page.expect_response(book.api + "/locations/resolve") as checked):
        button(dialog, "查看本段终点").click()
    assert refreshed.value.status == 409 and refreshed.value.json()["code"] == "edition_changed"
    assert checked.value.ok and checked.value.json()["items"][0]["revision"] != a["revision"]
    expect(button(dialog, "重新制定计划")).to_be_visible()
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    expect(page.locator("#paper mark")).to_have_count(0)
    path.write_bytes(original)
    button(dialog, "关闭").click()
    dialog = book.open()
    expect(dialog.get_by_role("status")).not_to_contain_text("变化")
    expect(button(dialog, "完成本段")).to_be_enabled()


@pytest.mark.parametrize(("status", "data"), [
    (200, {"eligible": True}),
    (200, {"eligible": True, "plan": {"status": "active", "revision": "partial"}}),
    (409, {"code": "edition_changed", "error": "缺少版本凭据"}),
])
def test_invalid_reply_cannot_mutate_and_retry_recovers(book, status, data):
    page = book.page
    writes = []
    page.on("request", lambda r: writes.append(r) if r.method == "POST" and r.url.endswith("/daily-plan") else None)
    page.route(book.api + "/daily-plan?*", lambda route: route.fulfill(status=status, json=data), times=1)
    dialog = book.open(code=status)
    expect(button(dialog, "创建计划")).to_be_hidden()
    expect(button(dialog, "重新制定计划")).to_be_hidden()
    expect(button(dialog, "完成本段")).to_be_hidden()
    button(dialog, "重新加载计划").click()
    expect(button(dialog, "创建计划")).to_be_visible()
    assert not writes


def test_reopen_ignores_delayed_response_from_closed_dialog(book):
    page = book.page
    dialog = book.open()
    p = book.create(dialog)
    expect(button(dialog, "暂停计划")).to_be_visible()
    button(dialog, "关闭").click()

    # Hold one GET across close/reopen. Its obsolete empty state must not replace
    # the newer, persisted paused plan or briefly expose a create/complete action.
    delayed = []
    page.route(book.api + "/daily-plan?*", lambda route: delayed.append(route), times=1)
    with page.expect_request(book.api + "/daily-plan?day=" + DAY):
        button(page, NAME).click()
    expect(dialog.get_by_role("status")).to_contain_text("正在读取")
    expect(button(dialog, "暂停计划")).to_be_hidden()
    expect(button(dialog, "创建计划")).to_be_hidden()
    button(dialog, "关闭").click()
    peer = page.request.post(book.api + "/daily-plan", data={"action": "pause", "day": DAY, "revision": p["revision"]})
    assert peer.ok
    dialog = book.open()
    expect(button(dialog, "恢复计划")).to_be_visible()
    with page.expect_request_finished(lambda r: r.url == book.api + "/daily-plan?day=" + DAY):
        delayed[0].fulfill(json={"eligible": True, "plan": None})
    expect(button(dialog, "恢复计划")).to_be_visible()
    expect(button(dialog, "创建计划")).to_be_hidden()


def test_same_revision_wrong_occurrence_never_opens(book):
    page = book.page
    dialog = book.open()
    p = book.create(dialog)
    a = p["portion"]["end"]
    chapter = book.get("/chapter/1").json()
    wrong_start = LINE.index(a["quote"])
    assert wrong_start != a["start"]
    wrong = dict(a, start=wrong_start)
    page.route(book.api + "/locations/resolve", lambda route: route.fulfill(json={
        "count": 1, "items": [wrong], "chapter": chapter,
    }), times=1)
    with page.expect_response(book.api + "/daily-plan?day=" + DAY) as refreshed:
        button(dialog, "查看本段终点").click()
    assert refreshed.value.status == 200 and refreshed.value.json()["plan"] == p
    expect(button(dialog, "重新制定计划")).to_be_hidden()
    expect(page.locator("#paper mark")).to_have_count(0)
    expect(dialog.get_by_role("status")).to_contain_text("位置已变化")
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    assert book.get("/daily-plan?day=" + DAY).json()["plan"] == p


def test_tools_follow_import_metadata(book):
    # Exercise a detail response without imported EPUB eligibility, using only
    # the same local surveying content. The hidden tool must not probe plans.
    page = book.page
    detail = book.get("").json()
    requested = []
    page.on("request", lambda r: requested.append(r) if "/daily-plan" in r.url else None)
    page.route(book.api, lambda r: r.fulfill(json=dict(detail, original_format=None, local_import=False)))
    page.reload()
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    expect(button(page, NAME)).to_be_hidden()
    assert not requested


def test_focus_rollover_supersedes_pending_jump(book):
    page = book.page
    dialog = book.open()
    p = book.create(dialog)
    delayed, days = [], []
    page.on("request", lambda r: days.append(r.url) if "/daily-plan?day=" in r.url else None)
    page.route(book.api + "/locations/resolve", lambda route: delayed.append(route), times=1)
    with page.expect_request(book.api + "/locations/resolve"):
        button(dialog, "查看本段终点").click()
    focus = "() => window.dispatchEvent(new Event('focus'))"
    page.evaluate(focus)
    expect(dialog.get_by_role("status")).to_contain_text("正在核对")
    peer = page.request.post(book.api + "/daily-plan", data={"action": "pause", "day": DAY, "revision": p["revision"]})
    assert peer.ok
    book.advance_days(1, wall_only=True)
    tomorrow = book.api + "/daily-plan?day=2026-12-02"
    with page.expect_response(tomorrow) as refreshed:
        page.evaluate(focus)
    assert refreshed.value.json()["plan"]["status"] == "paused"
    expect(button(dialog, "恢复计划")).to_be_visible()
    with page.expect_response(book.api + "/locations/resolve") as located:
        delayed[0].continue_()
    assert located.value.json()["items"] == [p["portion"]["end"]]
    # Let the settled fetch and its rendering callbacks run before inspecting the reader.
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert days == [tomorrow]
    expect(button(dialog, "恢复计划")).to_be_visible()
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    expect(page.locator("#paper mark")).to_have_count(0)


def test_narrow_dialog_layout_and_keyboard_reading(book):
    page = book.page
    page.set_viewport_size({"width": 320, "height": 568})
    dialog = book.open()
    book.create(dialog)
    button(dialog, "关闭").click()
    dialog = book.open()
    start = button(dialog, "阅读本段起点")
    end = button(dialog, "查看本段终点")
    expect(start).to_be_enabled()
    boxes = [b.bounding_box() for b in dialog.get_by_role("button").all()]
    assert all(b and b["width"] >= 44 and b["height"] >= 44 for b in boxes)
    assert start.bounding_box()["y"] + 44 <= end.bounding_box()["y"]
    assert start.evaluate("el => getComputedStyle(el).backgroundColor") != end.evaluate(
        "el => getComputedStyle(el).backgroundColor")
    assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")
    # WebKit/macOS reserves Tab for form fields by default. Option+Tab visits all controls.
    tab_key = "Alt+Tab" if page.context.browser.browser_type.name == "webkit" else "Tab"
    expect(button(dialog, "关闭")).to_be_focused()
    page.keyboard.press(tab_key)
    expect(start).to_be_focused()
    with page.expect_response(book.api + "/locations/resolve"):
        page.keyboard.press("Enter")
    expect(dialog).to_be_hidden()
    expect(page.locator("#paper .body > p").first).to_be_focused()
