"""Rendered schedule interactions on the local surveying EPUB used by the plan tests."""
from novel_reader_controls import reveal_reader_tools
import json
from datetime import date, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest

import test_novel_daily_plan_web as daily_plan_web
from test_novel_daily_plan_web import DAY, FIRST, SECOND, button, expect

# Register the shared Chrome fixture locally, including when this file runs alone.
book = daily_plan_web.book

PATH = "/daily-plan/schedule"
NAME = "阅读日程"


def later(days):
    return (date.fromisoformat(DAY) + timedelta(days=days)).isoformat()


def open_schedule(book, plan, day):
    with book.page.expect_response(book.api + PATH + "?day=" + day) as loaded:
        button(plan, NAME).click()
    assert loaded.value.ok, loaded.value.text()
    dialog = book.page.get_by_role("dialog", name=NAME)
    expect(dialog).to_be_visible()
    expect(plan).to_be_hidden()
    expect(dialog.locator("li").first).to_be_visible()
    return dialog, loaded.value.json()


def row(dialog, number):
    return dialog.locator(f'li[value="{number}"]')


def save(book, control, payload):
    with book.page.expect_response(book.api + PATH) as response:
        control.click()
    assert response.value.ok, response.value.text()
    assert response.value.request.post_data_json == payload
    return response.value.json()


def back(book, dialog, day):
    with book.page.expect_response(book.api + "/daily-plan?day=" + day) as response:
        button(dialog, "返回计划").click()
    assert response.value.ok, response.value.text()
    expect(dialog).to_be_hidden()
    return response.value.json()["plan"]


@pytest.mark.parametrize(("width", "height"), [(1180, 770), (320, 568)], ids=["desktop", "mobile"])
def test_backlog_pages_exact_anchors_reflow_and_rewind(book, tmp_path, width, height):
    page = book.page
    page.set_viewport_size({"width": width, "height": height})
    if width == 320:
        reveal_reader_tools(page)
        button(page, "阅读设置").click()
        page.get_by_label("阅读方式").select_option("paged")
        page.keyboard.press("Escape")
    plan = book.open()
    expect(button(plan, NAME)).to_be_hidden()
    p = book.create(plan, 700)
    day = later(23)
    with page.expect_response(book.api + "/daily-plan?day=" + day):
        page.clock.fast_forward(23 * 86400_000)
    dialog, data = open_schedule(book, plan, day)
    assert data["page"] == 1 and data["due_count"] == 24 and data["total"] > 24
    expect(dialog.locator("[data-due]")).to_have_text("24 段")
    expect(dialog.locator("[data-first]")).to_contain_text("第 1 段 · " + DAY)
    expect(dialog.locator("li")).to_have_count(20)
    expect(button(dialog, "上一页")).to_be_disabled()
    assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth && d.offsetHeight <= innerHeight")
    page.screenshot(path=tmp_path / f"schedule-{width}.png")
    if width == 320:
        page.locator("html").evaluate("el => el.style.fontSize = '23px'")
        dialog.locator("[data-adjust] summary").click()
        for area in (dialog, dialog.locator(".schedule-body"), dialog.locator("form")):
            assert area.evaluate("el => el.scrollWidth <= el.clientWidth")
        expect(dialog.get_by_label("开始日期")).to_be_in_viewport()
        dialog.locator("[data-adjust] summary").click()
        page.locator("html").evaluate("el => el.style.removeProperty('font-size')")
    with page.expect_response(book.api + PATH + "?day=" + day + "&page=2"):
        button(dialog, "下一页").click()
    expect(dialog.locator("[data-page]")).to_have_text(f"第 2 / {data['pages']} 页")
    expect(row(dialog, 25)).to_contain_text("未到期")
    expect(button(row(dialog, 25), "阅读起点")).to_be_hidden()
    assert dialog.locator(".schedule-body").evaluate("el => el.scrollWidth <= el.clientWidth")
    if width == 320:
        assert all(b.evaluate("el => el.offsetWidth >= 44 && el.offsetHeight >= 44")
                   for b in row(dialog, 21).get_by_role("button").all())

    writes = []
    page.on("request", lambda r: writes.append(r) if r.url == book.api + PATH and r.method == "POST" else None)
    for side, label in (("end", "查看终点"), ("start", "阅读起点")):
        with (page.expect_response(lambda r: PATH in r.url and "number=21" in r.url) as inspected,
              page.expect_response(book.api + "/locations/resolve") as resolved):
            button(row(dialog, 21), label).click()
        assert parse_qs(urlsplit(inspected.value.url).query) == {
            "day": [day], "page": ["2"], "revision": [p["revision"]], "number": ["21"]}
        part = inspected.value.json()["portion"]
        anchor = part[side]
        assert part["number"] == 21
        assert resolved.value.request.post_data_json == {"anchor": anchor, "read": True}
        expect(dialog).to_be_hidden()
        expect(page.locator("#paper h1")).to_have_text(FIRST)
        mark = page.locator("#paper mark")
        expect(mark).to_have_text(anchor["quote"])
        expect(mark).to_be_in_viewport()
        assert mark.evaluate("m => Array.from(m.previousSibling.textContent).length") == anchor["start"]
        if side == "end":
            page.set_viewport_size({"width": 390 if width == 320 else 960, "height": height})
            expect(mark).to_be_in_viewport()
        plan = book.open(day)
        dialog, data = open_schedule(book, plan, day)
        assert data["revision"] == p["revision"] and data["read_count"] == 0
        button(dialog, "下一页").click()
    assert not writes
    marked = save(book, button(row(dialog, 21), "标为已读"),
                  {"action": "mark_read", "number": 21, "revision": p["revision"], "day": day, "page": 2})
    expect(row(dialog, 21)).to_contain_text("已读")
    assert marked["due_count"] == 23 and marked["first_unread"] == 1
    dialog.locator("[data-adjust] summary").click()
    field = dialog.get_by_label("开始日期")
    assert field.get_attribute("min") == day
    field.fill(later(22))
    button(dialog, "重新排期").click()
    assert not field.evaluate("el => el.checkValidity()") and len(writes) == 1
    field.fill(later(25))
    renewed = save(book, button(dialog, "重新排期"),
                   {"action": "rewind", "start_on": later(25), "revision": marked["revision"], "day": day, "page": 2})
    assert renewed["due_count"] == 0 and renewed["next_on"] == later(25)
    expect(row(dialog, 21)).to_contain_text(later(20))
    expect(button(row(dialog, 21), "重读起点")).to_be_visible()
    expect(row(dialog, 22)).to_contain_text(later(45))
    primary = back(book, dialog, day)
    assert primary["revision"] == renewed["revision"] and primary["portion"]["number"] == 1
    expect(button(plan, "完成本段")).to_be_disabled()


def test_single_pending_paused_and_finished_reread(book):
    page = book.page
    plan = book.open()
    p = book.create(plan, 20000)
    assert p["total"] == 2
    day = later(1)
    with page.expect_response(book.api + "/daily-plan?day=" + day):
        page.clock.fast_forward(86400_000)
    dialog, listing = open_schedule(book, plan, day)
    one = save(book, button(row(dialog, 2), "标为已读"),
               {"action": "mark_read", "number": 2, "revision": listing["revision"], "day": day, "page": 1})
    dialog.locator("[data-adjust] summary").click()
    dialog.get_by_label("开始日期").fill(day)
    save(book, button(dialog, "重新排期"),
         {"action": "rewind", "start_on": day, "revision": one["revision"], "day": day, "page": 1})
    primary = back(book, dialog, day)
    book.action(plan, "暂停计划", {"action": "pause", "day": day, "revision": primary["revision"]})
    for state in ("paused", "done"):
        dialog, before = open_schedule(book, plan, day)
        assert before["status"] == state
        expect(dialog.locator("[data-adjust] summary")).to_be_hidden()
        if state == "paused":
            expect(button(row(dialog, 1), "标为已读")).to_be_hidden()
            expect(row(dialog, 1)).to_contain_text("已暂停")
        else:
            assert before["first_unread"] is None and before["page"] == 1 and before["due_count"] == 0
            expect(dialog.locator("[data-first]")).to_contain_text("全书已读完")
        with page.expect_response(book.api + "/locations/resolve") as resolved:
            button(row(dialog, 2), "查看终点").click()
        a = resolved.value.request.post_data_json["anchor"]
        expect(dialog).to_be_hidden()
        expect(page.locator("#paper h1")).to_have_text(SECOND)
        expect(page.locator("#paper mark")).to_have_text(a["quote"])
        assert book.get(PATH + "?day=" + day).json() == before
        if state == "paused":
            plan = book.open(day)
            book.action(plan, "恢复计划", {"action": "resume", "day": day, "revision": before["revision"]})
            dialog, listing = open_schedule(book, plan, day)
            save(book, button(row(dialog, 1), "标为已读"),
                 {"action": "mark_read", "number": 1, "revision": listing["revision"], "day": day, "page": 1})
            back(book, dialog, day)
            expect(plan.get_by_role("status")).to_contain_text("全部完成")


def test_default_page_with_first_unread_and_midnight_ignores_old_anchor(book):
    page = book.page
    plan = book.open()
    p = book.create(plan, 700)
    day = later(20)
    with page.expect_response(book.api + "/daily-plan?day=" + day):
        page.clock.fast_forward(20 * 86400_000)
    revision = p["revision"]
    for number in range(1, 21):
        response = page.request.post(book.api + PATH, data={
            "action": "mark_read", "day": day, "number": number, "revision": revision})
        assert response.ok, response.text()
        revision = response.json()["revision"]
    dialog, listing = open_schedule(book, plan, day)
    assert listing["page"] == 2 and listing["first_unread"] == 21
    expect(row(dialog, 22)).to_contain_text("未到期")
    delayed = []
    page.route(book.api + PATH + "?*number=21*", lambda route: delayed.append(route), times=1)
    with page.expect_request(lambda r: PATH in r.url and "number=21" in r.url):
        button(row(dialog, 21), "阅读起点").click()
    with page.expect_response(book.api + PATH + "?day=" + later(21) + "&page=2"):
        page.clock.fast_forward(86400_000)
    expect(row(dialog, 22)).to_contain_text("到期可读")
    with page.expect_request_finished(lambda r: PATH in r.url and "number=21" in r.url):
        delayed[0].continue_()
    expect(dialog).to_be_visible()
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    expect(page.locator("#paper mark")).to_have_count(0)


def test_stale_read_and_write_refresh_without_replay(book):
    page = book.page
    plan = book.open()
    p = book.create(plan)
    dialog, listing = open_schedule(book, plan, DAY)
    for action, label in (("pause", "阅读起点"), ("resume", None), ("pause", "标为已读")):
        peer = page.request.post(book.api + "/daily-plan", data={"action": action, "day": DAY, "revision": p["revision"]})
        assert peer.ok, peer.text()
        p = peer.json()["plan"]
        if label is None:
            back(book, dialog, DAY)
            dialog, listing = open_schedule(book, plan, DAY)
            continue
        with (page.expect_response(lambda r: PATH in r.url and r.status == 409) as stale,
              page.expect_response(book.api + PATH + "?day=" + DAY + "&page=1") as refreshed):
            button(row(dialog, 1), label).click()
        assert stale.value.json()["code"] == "conflict" and refreshed.value.json()["revision"] == p["revision"]
        expect(dialog.locator("[data-plan-status]")).to_have_text("已暂停")
        expect(button(row(dialog, 1), label)).to_be_hidden()
        expect(page.locator("#paper h1")).to_have_text(SECOND)
    assert book.get(PATH + "?day=" + DAY).json()["read_count"] == 0


@pytest.mark.parametrize("fault", ["revision", "locked", "edition_changed"])
def test_failed_inspection_refreshes_without_open_or_mark(book, fault):
    page = book.page
    plan = book.open()
    p = book.create(plan, 20000)
    part = p["portion"]
    # Only the selected-anchor reply is fault-injected. The list and refresh use Flask.
    dialog, listing = open_schedule(book, plan, DAY)
    if fault == "revision":
        page.route(book.api + PATH + "?*number=1*", lambda r: r.fulfill(json=dict(
            listing, revision="other-revision", portion=part)), times=1)
    else:
        page.route(book.api + PATH + "?*number=1*", lambda r: r.fulfill(
            status=409, json={"code": fault, "error": "请刷新日程。"}), times=1)
    writes = []
    page.on("request", lambda r: writes.append(r.url) if r.method == "POST" else None)
    with page.expect_response(book.api + PATH + "?day=" + DAY + "&page=1"):
        button(row(dialog, 1), "查看终点").click()
    expect(dialog.get_by_role("status")).not_to_have_text("")
    expect(row(dialog, 1)).to_be_visible()
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    assert book.api + PATH not in writes and book.api + "/locations/resolve" not in writes


def test_escape_during_mark_waits_for_write_before_showing_regular_plan(book):
    page = book.page
    plan = book.open()
    book.create(plan)
    dialog, _ = open_schedule(book, plan, DAY)
    delayed = []
    page.route(book.api + PATH, lambda route: delayed.append(route), times=1)
    with page.expect_request(book.api + PATH):
        button(row(dialog, 1), "标为已读").click()
    page.keyboard.press("Escape")
    expect(plan).to_be_visible()
    expect(button(plan, "完成本段")).to_be_hidden()
    with page.expect_response(book.api + "/daily-plan?day=" + DAY) as refreshed:
        delayed[0].continue_()
    assert refreshed.value.json()["plan"]["completed"] == 1
    expect(plan.locator("[data-portion]")).to_contain_text("第 2 段")


def test_later_edition_change_opens_verified_rebuild_in_original_plan(book):
    from engine.app_utils import cache_key_of

    page = book.page
    plan = book.open()
    p = book.create(plan, 20000)
    day = later(1)
    with page.expect_response(book.api + "/daily-plan?day=" + day):
        page.clock.fast_forward(86400_000)
    dialog, _ = open_schedule(book, plan, day)
    # Only the second chapter changed. The primary plan still verifies its first installment.
    chapter = book.get("/chapter/2").json()
    path = book.directory / (cache_key_of(chapter["url"]) + ".cache")
    path.write_text(path.read_text(encoding="utf-8") + "\n补记标高复核结果。", encoding="utf-8")
    with (page.expect_response(lambda r: PATH in r.url and r.status == 409) as changed,
          page.expect_response(book.api + "/daily-plan?day=" + day) as refreshed):
        button(row(dialog, 2), "查看终点").click()
    assert changed.value.json()["code"] == "edition_changed"
    assert refreshed.value.json()["plan"]["revision"] == p["revision"]
    expect(plan).to_be_visible()
    expect(dialog).to_be_hidden()
    expect(button(plan, "重新制定计划")).to_be_visible()
    expect(button(plan, "完成本段")).to_be_hidden()
    expect(page.locator("#paper mark")).to_have_count(0)


def test_legacy_read_dates_and_regular_plan_cas_after_schedule_write(book):
    page = book.page
    plan = book.open()
    p = book.create(plan, 700)
    p = book.action(plan, "完成本段", {"action": "complete", "day": DAY, "revision": p["revision"]})["plan"]
    day = later(1)
    with page.expect_response(book.api + "/daily-plan?day=" + day):
        page.clock.fast_forward(86400_000)
    dialog, listing = open_schedule(book, plan, day)
    assert listing["items"][0]["due_on"] is None and listing["items"][0]["read"]
    expect(row(dialog, 1)).to_contain_text("日期未记录")
    expect(button(row(dialog, 1), "重读起点")).to_be_visible()
    back(book, dialog, day)
    peer = page.request.post(book.api + PATH, data={
        "action": "mark_read", "number": 2, "revision": p["revision"], "day": day})
    assert peer.ok, peer.text()
    with page.expect_response(book.api + "/daily-plan?day=" + day) as refreshed:
        conflict = book.action(plan, "完成本段", {"action": "complete", "day": day, "revision": p["revision"]}, 409)
    assert conflict["code"] == "conflict" and refreshed.value.json()["plan"]["completed"] == 2
    expect(plan.locator("[data-portion]")).to_contain_text("第 3 段")
    expect(button(plan, "完成本段")).to_be_disabled()


CALENDAR = "/daily-plan/calendar-subscription"


def test_calendar_subscription_enable_copy_conflict_and_disable(book):
    page = book.page
    page.set_viewport_size({"width": 320, "height": 568})
    plan = book.open()
    p = book.create(plan)
    dialog, _ = open_schedule(book, plan, DAY)
    panel = dialog.locator("[data-calendar]")
    control = book.api + CALENDAR
    feed = book.api + "/daily-plan/schedule.ics"
    writes, feed_requests = [], []
    page.on("request", lambda r: writes.append(r.post_data_json) if r.url == control and r.method == "POST" else None)
    page.on("request", lambda r: feed_requests.append(r.url) if "schedule.ics" in r.url else None)
    with page.expect_response(control) as opened:
        panel.locator("summary").click()
    initial = opened.value.json()
    assert opened.value.request.method == "GET" and initial["enabled"] is False and not writes
    with page.expect_response(control) as enabled:
        button(panel, "启用日历订阅").click()
    assert writes == [{"enabled": True, "revision": initial["revision"], "timezone": "Asia/Shanghai"}]
    assert enabled.value.ok, enabled.value.text()
    setting = enabled.value.json()
    field = panel.get_by_label("订阅地址")
    expect(field).to_have_value(feed)
    assert field.get_attribute("readonly") is not None
    assert panel.evaluate("el => el.scrollWidth <= el.clientWidth")
    expect(panel).to_contain_text("Asia/Shanghai")
    # Capture exactly what the browser would copy without touching the machine clipboard.
    page.evaluate("""() => Object.defineProperty(navigator, 'clipboard', {configurable:true,
        value:{writeText:async text => { window.copiedFeed = text; }}})""")
    button(panel, "复制地址").click()
    expect(panel.get_by_role("status")).to_contain_text("已复制")
    assert page.evaluate("window.copiedFeed") == feed
    assert not feed_requests and len(writes) == 1
    published = page.request.get(feed)
    assert published.ok and "BEGIN:VCALENDAR" in published.text()

    # The peer changes only the subscription. A stale disable must refresh without replaying.
    peer = page.request.post(control, data={"enabled": False, "revision": setting["revision"]})
    assert peer.ok, peer.text()
    with (page.expect_response(lambda r: r.url == control and r.request.method == "POST") as conflict,
          page.expect_response(lambda r: r.url == control and r.request.method == "GET") as refreshed):
        button(panel, "停用日历订阅").click()
    assert conflict.value.status == 409 and conflict.value.json()["code"] == "conflict"
    assert refreshed.value.json()["enabled"] is False
    expect(panel.get_by_role("status")).to_have_text("订阅设置已重新加载，请核对后再操作。")
    expect(field).to_be_hidden()
    expect(button(panel, "启用日历订阅")).to_be_visible()
    assert len(writes) == 2
    with page.expect_response(control) as enabled:
        button(panel, "启用日历订阅").click()
    assert enabled.value.ok and enabled.value.json()["url"] == setting["url"]
    with page.expect_response(control) as disabled:
        button(panel, "停用日历订阅").click()
    assert disabled.value.request.post_data_json == {"enabled": False, "revision": enabled.value.json()["revision"]}
    assert disabled.value.ok and disabled.value.json()["enabled"] is False
    expect(field).to_be_hidden()
    expect(button(panel, "复制地址")).to_be_hidden()
    expect(panel.get_by_role("status")).to_have_text("已停用日历订阅。再次启用时，原订阅地址会恢复可用。")
    assert book.get(PATH + "?day=" + DAY).json()["revision"] == p["revision"]


@pytest.mark.parametrize("code", ["edition_changed", "ineligible", "unavailable"])
def test_calendar_plan_error_preserves_reason_until_manual_reload(book, code):
    page = book.page
    plan = book.open()
    book.create(plan)
    dialog, _ = open_schedule(book, plan, DAY)
    panel = dialog.locator("[data-calendar]")
    control = book.api + CALENDAR
    methods = []
    page.on("request", lambda req: methods.append(req.method) if req.url == control else None)
    with page.expect_response(control) as initial:
        panel.locator("summary").click()
    assert initial.value.json()["enabled"] is False

    # Change only the synthetic book after the dialog opens. Chrome receives the real Flask 409.
    path = book.directory / "_state.json"
    original = path.read_bytes()
    state = json.loads(original)
    if code == "edition_changed":
        state["chapters"][0]["name"] += "（修订）"
    elif code == "ineligible":
        state["local_import"]["format"] = "txt"
    else:
        state["chapters"] = None
    path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
    with page.expect_response(control) as rejected:
        button(panel, "启用日历订阅").click()
    failure = rejected.value.json()
    assert rejected.value.status == 409 and failure["code"] == code
    expect(panel.get_by_role("status")).to_have_text(failure["error"])
    expect(panel.get_by_label("订阅地址")).to_be_hidden()
    expect(button(panel, "复制地址")).to_be_hidden()
    retry = button(panel, "重新加载订阅")
    expect(retry).to_be_visible()
    assert methods == ["GET", "POST"]

    path.write_bytes(original)
    with page.expect_response(control) as refreshed:
        retry.click()
    assert refreshed.value.json() == initial.value.json()
    expect(button(panel, "启用日历订阅")).to_be_visible()
    assert methods == ["GET", "POST", "GET"]


@pytest.mark.parametrize("bad_path", ["//example.invalid/feed", "/feed?session=private", "/api/unrelated.ics"])
def test_calendar_rejects_untrusted_feed_address(book, bad_path):
    page = book.page
    plan = book.open()
    book.create(plan)
    dialog, _ = open_schedule(book, plan, DAY)
    panel = dialog.locator("[data-calendar]")
    page.route(book.api + CALENDAR, lambda route: route.fulfill(json={
        "enabled": True, "revision": "wrong-address", "timezone": "Asia/Shanghai", "url": bad_path}))
    panel.locator("summary").click()
    expect(panel.get_by_role("status")).to_contain_text("订阅信息不完整")
    expect(button(panel, "复制地址")).to_be_hidden()
    expect(panel.get_by_label("订阅地址")).to_be_hidden()
