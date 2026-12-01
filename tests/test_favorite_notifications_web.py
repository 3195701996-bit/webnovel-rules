"""Real Chrome persistent notifications from the normal favorite catalog checks."""
import re
from tempfile import TemporaryDirectory
from uuid import uuid4
from urllib.parse import parse_qs, urlsplit

import pytest
from engine.manga.base import Chapter
from test_favorite_auto_download_web import COVER, FIELD, SOURCE, TITLE, detail, favorite, seed_local_chapter
from test_favorite_auto_download_web import survey as survey_fixture

library = survey_fixture
expect = pytest.importorskip("playwright.sync_api").expect
SCOPE = "/static/js/favorite-notifications/"
FEED = "/api/manga/favorites/notifications"


@pytest.fixture
def notification_browser(reader_browser):
    # The macOS notification center outlives the browser. A fresh incognito
    # context still uses the Default profile identity for native notification cleanup.
    base, original = reader_browser
    chromium = original.context.browser.browser_type
    with TemporaryDirectory(prefix="reader-notification-") as profile:
        with chromium.launch_persistent_context(profile, channel="chrome",
                args=["--profile-directory=ReaderTest" + uuid4().hex]) as context:
            context.route("**/*", lambda route: route.continue_()
                          if route.request.url.startswith(base + "/") else route.abort())
            yield base, context


def close_unrelated_context(browser, base):
    with browser.new_context() as other:
        other.grant_permissions(["notifications"], origin=base)
        tab = other.new_page()
        tab.goto(base + "/manga_inbox")
        tab.evaluate("""async scope => {
          const reg = await navigator.serviceWorker.register('/static/js/favorite_notification_worker.js', {scope});
          await reg.getNotifications();
        }""", SCOPE)


def inspect_notes(page):
    return page.evaluate("""async scope => {
        const reg = await navigator.serviceWorker.getRegistration(scope);
        return reg ? (await reg.getNotifications()).map(n => ({
            title:n.title, label:n.body, icon:n.icon, href:n.data.href, tag:n.tag
        })) : [];
    }""", SCOPE)


def hold_next_inbox_response(page):
    page.add_init_script("""(() => {
        if (location.pathname !== '/manga_inbox' || sessionStorage.getItem('held-notice-response')) return;
        const original = window.fetch;
        window.fetch = async (...args) => {
            const response = await original(...args);
            if (!response.url.includes('/favorites/notifications?') || window.heldCursorResponse) return response;
            sessionStorage.setItem('held-notice-response', '1');
            window.heldCursorResponse = response.status;
            await new Promise(resolve => { window.releaseCursorResponse = resolve; });
            return response;
        };
    })()""")


def check_inbox(page, failed=False):
    with page.expect_response(lambda r: r.url.endswith("/favorites/check-updates") and r.request.method == "POST"):
        page.get_by_role("button", name="检查收藏", exact=True).click()
    expect(page.locator("#notice")).to_contain_text("1 部失败" if failed else "1 部成功")
    page.wait_for_function("!document.getElementById('check').disabled")


@pytest.mark.parametrize("width", [390, 1280])
def test_from_favorite_to_real_notification_and_stable_reader(library, notification_browser, width, tmp_path, monkeypatch):
    from server import manga_api, state
    for module in (manga_api, state):
        monkeypatch.setattr(module, "_manga_read_adapter", manga_api._manga_adapter)
    base, context = notification_browser
    context.grant_permissions(["notifications"], origin=base)
    with context.new_page() as page:
        page.set_viewport_size({"width": width, "height": 850})
        errors, feeds = [], []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
        page.on("request", lambda req: feeds.append(req.url) if FEED in req.url else None)
        context.route(COVER, lambda route: route.fulfill(content_type="image/jpeg", body=library.photo))
        detail((base, page))
        favorite(page, False).click()
        expect(favorite(page, True)).to_be_enabled()
        page.goto(base + "/library?tab=favorites")
        expect(page.get_by_role("button", name="开启本机新章通知")).to_be_visible()
        page.get_by_role("link", name="追更收件箱").click()
        expect(page).to_have_title("追更收件箱 · 我的书架")
        check_inbox(page)
        assert feeds == [] and inspect_notes(page) == []
        page.get_by_role("button", name="开启本机新章通知").click()
        expect(page.get_by_role("button", name="关闭本机新章通知")).to_be_visible()
        assert inspect_notes(page) == []
        extra = context.new_page()
        extra.goto(base + "/manga_inbox")
        expect(extra.get_by_role("button", name="关闭本机新章通知")).to_be_visible()

        catalog = library.catalogs[FIELD]
        new = Chapter("soundings+2", "第4话 测深线")
        book = seed_local_chapter(library, SOURCE, FIELD, new)
        (book / "cover.jpg").write_bytes(library.photo)
        catalog.extend([new, Chapter("alternate", catalog[0].name)])
        if width == 1280:
            page.goto(base + "/library?tab=favorites")
            with page.expect_response(lambda r: r.url.endswith("/favorites/check-updates") and r.request.method == "POST"):
                page.get_by_role("button", name="检查更新", exact=True).click()
            expect(page.locator("#favorite-manga-check-status")).to_contain_text("已检查 1 部收藏")
        else:
            check_inbox(page)
        card = page.get_by_role("link", name=TITLE + " · " + new.name)
        expect(card).to_be_visible()
        notes = inspect_notes(page)
        assert len(notes) == 1
        note = notes[0]
        assert re.fullmatch("favorite-chapter-[0-9a-f]{64}", note["tag"])
        assert note["title"] == TITLE and note["label"] == new.name
        assert "/cover?catalog=local" in note["icon"]
        assert page.request.get(note["icon"]).body() == library.photo
        assert parse_qs(urlsplit(note["href"]).query)["chapter_id"] == [new.id]
        assert page.locator(".favorite-notification-item img").evaluate("img => img.decode().then(() => img.naturalWidth)") == 320
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=tmp_path / f"notification-{width}.png")
        if width == 1280:
            # The new document must display an existing system notification even
            # while delivery of its next cursor response is still outstanding.
            close_unrelated_context(context.browser, base)
            hold_next_inbox_response(page)
            page.get_by_role("link", name="追更收件箱").click()
            page.wait_for_function("window.heldCursorResponse === 200")
            assert inspect_notes(page) == notes
            try:
                expect(card).to_be_visible()
            finally:
                page.evaluate("window.releaseCursorResponse()")
        original_rows = list(catalog)
        catalog.clear()
        check_inbox(page, failed=True)
        assert inspect_notes(page) == notes
        catalog.extend(original_rows)
        check_inbox(extra)
        assert inspect_notes(extra) == notes
        page.reload()
        expect(card).to_be_visible()
        card.click()
        expect(page).to_have_url(re.compile("manga_reader"))
        expect(page.locator("#stage img").first).to_be_visible()
        assert page.locator("#stage img").first.evaluate("el => el.decode().then(() => el.naturalWidth)") == 320
        assert parse_qs(urlsplit(page.url).query)["chapter_id"] == [new.id]
        assert inspect_notes(page) == []
        page.screenshot(path=tmp_path / f"notification-reader-{width}.png")
        page.goto(base + "/manga_inbox")
        check_inbox(page)
        assert inspect_notes(page) == []

        catalog.append(Chapter("current", "第5话 流速"))
        check_inbox(page)
        expect(page.get_by_role("button", name="关闭提醒")).to_be_visible()
        page.get_by_role("button", name="关闭提醒").click()
        assert inspect_notes(page) == []
        page.get_by_role("button", name="关闭本机新章通知").click()
        expect(extra.get_by_role("button", name="开启本机新章通知")).to_be_visible()
        catalog.append(Chapter("disabled", "第6话 航标"))
        check_inbox(page)
        page.get_by_role("button", name="开启本机新章通知").click()
        expect(page.get_by_role("button", name="关闭本机新章通知")).to_be_visible()
        check_inbox(page)
        assert inspect_notes(page) == [] and not errors


def test_completed_check_during_previous_empty_feed(library, notification_browser):
    base, context = notification_browser
    page = context.new_page()
    page.context.grant_permissions(["notifications"], origin=base)
    detail((base, page))
    favorite(page, False).click()
    expect(favorite(page, True)).to_be_enabled()
    page.goto(base + "/manga_inbox")
    check_inbox(page)
    page.get_by_role("button", name="开启本机新章通知").click()
    expect(page.get_by_role("button", name="关闭本机新章通知")).to_be_enabled()
    hold_next_inbox_response(page)
    page.reload()
    page.wait_for_function("window.heldCursorResponse === 200")
    new = Chapter("late-chart", "第4话 复测")
    library.catalogs[FIELD].append(new)
    try:
        check_inbox(page)
        assert inspect_notes(page) == []
    finally:
        page.evaluate("window.releaseCursorResponse()")
    expect(page.get_by_role("link", name=TITLE + " · " + new.name)).to_be_visible()
    notes = inspect_notes(page)
    assert len(notes) == 1 and notes[0]["label"] == new.name


def test_denied_permission_creates_no_subscription(notification_browser):
    base, ctx = notification_browser
    ctx.grant_permissions([], origin=base)
    page = ctx.new_page()
    requests = []
    page.on("request", lambda req: requests.append(req.url) if FEED in req.url else None)
    page.goto(base + "/manga_inbox")
    button = page.get_by_role("button", name="开启本机新章通知")
    button.click()
    expect(page.locator("[data-notification-status]")).to_contain_text("浏览器未授予通知权限")
    expect(button).to_be_enabled()
    assert not requests and not ctx.service_workers
