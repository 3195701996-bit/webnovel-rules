"""Child navigation uses the existing reader shell and real Chrome session history."""
import re
from urllib.parse import parse_qs, urlsplit

import pytest

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture(params=[320, 1280], ids=["compact", "desktop"])
def shell(reader_browser, request):
    base, desktop = reader_browser
    width = request.param
    with desktop.context.browser.new_context(
        viewport={"width": width, "height": 740}, has_touch=width == 320, is_mobile=width == 320,
    ) as context:
        context.route("**/*", lambda route: route.continue_()
                      if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        yield base, page, width
        assert not errors


def test_bookmarks_and_focus(shell):
    base, page, width = shell
    for path, title, current, fallback in [
        ("/sources", "内容来源", "设置", "/library?view=settings"),
        ("/diagnostics", "运行诊断", "设置", "/library?view=settings"),
        ("/sources/groups", "我的来源分组", "设置", "/sources"),
        ("/sources/repositories", "书源仓库", "设置", "/sources"),
        ("/manga_inbox?kind=gap&q=abc", "追更收件箱", "书架", "/library?tab=favorites"),
        ("/shelves", "书架分组", "书架", "/library"),
        ("/shelves?group=later&q=abc", "稍后读", "书架", "/shelves"),
        ("/shelves?kind=novel&key=offline&title=abc", "保存到书架分组", "书架",
         "/novel_detail?key=offline&name=abc"),
    ]:
        page.goto(base + path)
        expect(page.get_by_role("heading", level=1)).to_have_text(title)
        nav = page.get_by_role("navigation", name="主导航")
        parent = page.locator("[data-reader-parent]")
        expect(parent).to_be_visible()
        assert parent.evaluate("a => a.href") == base + fallback
        if width == 320:
            expect(nav).to_have_count(0)
            assert parent.bounding_box()["height"] >= 48
        else:
            expect(nav.get_by_role("link")).to_have_text(["书架", "浏览", "下载", "设置"])
            expect(nav.locator("[aria-current=page]")).to_have_text(current)
            assert nav.bounding_box()["x"] == 0
        assert page.evaluate("document.documentElement.scrollWidth") <= width, path
        assert page.locator("main h1, main input, main select, #kinds").evaluate_all("""nodes =>
            nodes.filter(node => node.getClientRects().length).every(node => {
                for (; node; node = node.parentElement) {
                    if (['fixed', 'sticky'].includes(getComputedStyle(node).position)) return false;
                }
                return true;
            })"""), path
        page.keyboard.press("Tab")
        expect(page.get_by_role("link", name="跳到主要内容")).to_be_focused()
        page.keyboard.press("Enter")
        expect(page.get_by_role("main")).to_be_focused()
        page.keyboard.press("Tab")
        expect(parent).to_be_focused()


def return_to_entry(page, origin, entry):
    parent = page.locator("[data-reader-parent]")
    expect(parent).to_have_js_property("href", origin)
    parent.focus()
    page.keyboard.press("Enter")
    expect(page).to_have_url(origin)
    assert page.evaluate("navigation.currentEntry.key") == entry


def test_settings_and_browse_entries(shell):
    base, page, width = shell
    for root, label in [
        ("/library?view=settings", "管理与验证来源"),
        ("/library?view=settings", "我的来源分组"),
        ("/library?view=settings", "书源仓库"),
        ("/library?view=settings", "运行诊断与报告"),
        ("/?scope=novel#search-q", "管理内容来源"),
    ]:
        page.goto(base + root)
        origin, entry = page.url, page.evaluate("navigation.currentEntry.key")
        link = page.get_by_role("link", name=label, exact=True).first
        child = link.evaluate("a => a.href")
        if width == 320:
            link.tap()
        else:
            link.focus()
            page.keyboard.press("Enter")
        expect(page).to_have_url(child)
        return_to_entry(page, origin, entry)
        page.go_forward()
        expect(page).to_have_url(child)
        page.go_back()
        expect(page).to_have_url(origin)


def test_source_filters_nested_pages_and_report(shell):
    base, page, _ = shell
    page.goto(base + "/sources?other=keep")
    group = page.locator("#src-group-filter option").nth(1)
    group.wait_for(state="attached")
    title = page.get_by_role("heading", level=1)
    field = page.get_by_label("过滤书源", exact=True)
    title_y, field_y = title.bounding_box()["y"], field.bounding_box()["y"]
    page.evaluate("scrollTo({top: 500, behavior: 'instant'})")
    delta = page.evaluate("scrollY")
    assert delta > 0
    assert title.bounding_box()["y"] == pytest.approx(title_y - delta, abs=1)
    assert field.bounding_box()["y"] == pytest.approx(field_y - delta, abs=1)
    group_name = group.text_content()
    page.get_by_label("按分组过滤书源").select_option(label=group_name)
    page.get_by_label("过滤书源", exact=True).fill("offline")
    expect(page).to_have_url(re.compile("q=offline"))
    source_url, entry = page.url, page.evaluate("navigation.currentEntry.key")
    assert parse_qs(urlsplit(source_url).query) == {"q": ["offline"], "group": [group_name], "other": ["keep"]}
    for label in ["我的来源分组", "书源仓库", "运行诊断"]:
        page.get_by_role("link", name=label, exact=True).click()
        if label == "我的来源分组":
            groups_url, groups_entry = page.url, page.evaluate("navigation.currentEntry.key")
            page.get_by_role("link", name="新建分组").click()
            page.get_by_label("分组名称").fill("取消后不保存")
            expect(page.locator("[data-reader-parent]")).to_have_text("取消")
            return_to_entry(page, groups_url, groups_entry)
        if label == "运行诊断":
            page.get_by_role("button", name="生成报告").click()
            expect(page.locator("#report-text")).to_be_visible()
            expect(page.get_by_role("button", name="下载已预览报告")).to_be_enabled()
            diagnostics, diagnostics_entry = page.url, page.evaluate("navigation.currentEntry.key")
            page.get_by_role("link", name="来源管理", exact=True).click()
            return_to_entry(page, diagnostics, diagnostics_entry)
        return_to_entry(page, source_url, entry)
        expect(page.get_by_label("过滤书源", exact=True)).to_have_value("offline")
        expect(page.get_by_label("按分组过滤书源")).to_have_value(group_name)
    page.reload()
    expect(page.get_by_label("过滤书源", exact=True)).to_have_value("offline")
    expect(page.get_by_label("按分组过滤书源")).to_have_value(group_name)


def test_favorites_inbox_and_shelves(shell):
    base, page, _ = shell
    page.goto(base + "/library?tab=favorites")
    page.locator("#favorite-filter-query").fill("offline")
    expect(page).to_have_url(base + "/library?tab=favorites&q=offline")
    origin, entry = page.url, page.evaluate("navigation.currentEntry.key")
    for label in ["追更收件箱", "稍后读", "我的分组", "跨书目搜索"]:
        page.get_by_role("link", name=label, exact=True).click()
        if label == "追更收件箱":
            page.get_by_role("button", name=re.compile("本地缺页")).click()
            page.get_by_label("查找作品或来源").fill("合订本")
            expect(page).to_have_url(re.compile(r"kind=repair.*q=%"))
            page.reload()
            expect(page.get_by_label("查找作品或来源")).to_have_value("合订本")
            expect(page.get_by_role("button", name=re.compile("本地缺页"))).to_have_attribute("aria-pressed", "true")
        if label == "跨书目搜索":
            page.locator("#catalog-form [name=q]").fill("合订本")
            page.get_by_role("button", name="搜索", exact=True).click()
            expect(page).to_have_url(re.compile(r"view=search.*q=%"))
        return_to_entry(page, origin, entry)
        expect(page.locator("#favorite-filter-query")).to_have_value("offline")


def test_new_tab_and_unrelated_history(reader_browser):
    base, page = reader_browser
    origin = base + "/library?view=settings#shell-main"
    page.goto(origin)
    page.get_by_role("link", name="运行诊断与报告").click()
    parent = page.locator("[data-reader-parent]")
    with page.context.expect_page() as opened:
        parent.click(button="middle")
    expect(opened.value).to_have_url(origin)
    opened.value.close()
    expect(page).to_have_url(base + "/diagnostics")

    # A bookmark after an unrelated root must not use that older history entry.
    page.goto(origin)
    page.goto(base + "/shelves?view=search")
    page.locator("#catalog-form [name=q]").fill("offline")
    page.get_by_role("button", name="搜索", exact=True).click()
    expect(page).to_have_url(re.compile("q=offline"))
    expect(parent).to_have_js_property("href", base + "/library")
    parent.click()
    expect(page).to_have_url(base + "/library")
    page.go_back()
    expect(page.locator("#catalog-form [name=q]")).to_have_value("offline")


def test_catalog_parent_without_navigation_api(reader_browser):
    base, page = reader_browser
    page.add_init_script("Object.defineProperty(window, 'navigation', {value: undefined})")
    origin = base + "/library?tab=favorites&q=offline"
    page.goto(origin)
    page.get_by_role("link", name="跨书目搜索", exact=True).click()
    page.locator("#catalog-form [name=q]").fill("abc")
    page.get_by_role("button", name="搜索", exact=True).click()
    expect(page).to_have_url(re.compile("q=abc"))
    page.reload()
    parent = page.locator("[data-reader-parent]")
    expect(parent).to_have_js_property("href", origin)
    parent.click()
    expect(page.locator("#favorite-filter-query")).to_have_value("offline")


def test_catalog_keeps_input_typed_before_first_pageshow(reader_browser):
    base, page = reader_browser
    pending = []
    page.route("**/late-image", lambda route: pending.append(route))
    page.add_init_script("""addEventListener('DOMContentLoaded', () => {
        const img = new Image(); img.hidden = true; img.src = '/late-image'; document.body.append(img);
    })""")
    with page.expect_request("**/late-image"):
        page.goto(base + "/shelves?view=search", wait_until="domcontentloaded")
    field = page.get_by_role("searchbox", name="搜索词")
    field.fill("离线分组")
    pending.pop().fulfill(content_type="image/svg+xml", body='<svg xmlns="http://www.w3.org/2000/svg"/>')
    page.wait_for_load_state("load")
    expect(field).to_have_value("离线分组")
