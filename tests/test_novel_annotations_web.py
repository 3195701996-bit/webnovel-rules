"""Native browser selections against an isolated shelf and the real annotation API."""
from novel_reader_controls import reveal_reader_tools
import json
import os
from pathlib import Path

import pytest

from engine.app_utils import cache_key_of
from test_short_chapters_web import write_book

expect = pytest.importorskip("playwright.sync_api").expect

KEY = "潮汐校勘"
FIRST = "第一章 旧港"
SECOND = "第二章 潮汐表"
A = "🧭校对员指着雾港的潮位：月影沉进海湾🌙。"
B = "她用🧵缝好地图，页边留着潮水的印记。"
PREFIX = [f"第{i}次观潮，灯影落在水边。" for i in range(14)]
TAIL = [f"第{i}册航海日志收录在书架。" for i in range(28)]


@pytest.fixture
def shelf(reader_browser, tmp_path, monkeypatch):
    from server import novel_api, state
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    state_file = write_book(tmp_path / "books", KEY, "潮汐校勘录", [
        (FIRST, "\n".join([*PREFIX, A, B, *TAIL])),
        (SECOND, "📘 Reading moonlight by the water.\n下一页是第二章的潮汐表。")])
    urls = [c["url"] for c in json.loads(state_file.read_text())["chapters"]]
    base, page = reader_browser
    return base, page, urls, state_file.parent / (cache_key_of(urls[0]) + ".cache")


def enter(page, base, index):
    page.set_default_timeout(6000)
    page.goto(f"{base}/reader/{KEY}?ch={index}")
    expect(page.locator("#paper h1")).to_have_text([FIRST, SECOND][index - 1])
    expect(page).to_have_title(f"{[FIRST, SECOND][index - 1]} · 潮汐校勘录")


def point(p, cp, *, right=False):
    # Measure the actual glyph; only physical mouse/touch input changes Selection.
    return p.evaluate("""(p, [i,right]) => {
      const n=p.firstChild, start=Array.from(n.data).slice(0,i).join('').length;
      const r=new Range(); r.setStart(n,start); r.setEnd(n,start+[...n.data.slice(start)][0].length);
      const b=r.getBoundingClientRect(); return [b.x+b.width*(right?.85:.15), b.y+b.height/2];
    }""", [cp, right])


def drag(page, p, start, q, last):
    p.evaluate("p => p.scrollIntoView({block:'center',behavior:'instant'})")
    x, y = point(p, start)
    end_x, end_y = point(q, last, right=True)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(end_x, end_y, steps=18)
    page.mouse.up()
    expect(page.locator("#annotation-selection")).to_be_visible()


def snap(page, name):
    if folder := os.environ.get("WR_ANNOTATION_SCREENSHOTS"):
        page.screenshot(path=str(Path(folder) / f"{name}.png"))


def button(root, name):
    return root.get_by_role("button", name=name, exact=True)


def checked_page(page):
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" and
            not ("409" in msg.text and "resource" in msg.text) else None)
    return errors


def test_mouse_across_emoji_edit_relocate_conflict_delete(shelf):
    base, page, urls, cache = shelf
    errors = checked_page(page)
    page.set_viewport_size({"width": 1280, "height": 800})
    enter(page, base, 1)
    reader_url = page.url
    ps = page.locator("#paper .body > p")
    i = len(PREFIX)
    # Display alias has a different UTF-16 length from its source spelling.
    page.evaluate("""key => localStorage.setItem('reader_aliases:'+key, JSON.stringify({
      enabled:true,rules:[{source:'雾港',display:'灯塔旁的旧码头',enabled:true}]}))""", KEY)
    page.reload()
    expect(ps.nth(i)).to_contain_text("灯塔旁的旧码头")
    drag(page, ps.nth(i), A.index("雾港") + 1, ps.nth(i), A.index("雾港") + 3)
    page.locator("#annotation-selection").click()
    expect(page.get_by_text("请完整选取正文文字。显示名的一部分无法对应原文。", exact=True)).to_be_visible()
    expect(page.locator("#novel-annotations")).to_be_hidden()
    drag(page, ps.nth(i), A.index("雾港"), ps.nth(i + 1), B.index("🧵"))
    assert "灯塔旁的旧码头" in page.evaluate("getSelection().toString()")
    snap(page, "wide-selection")
    page.keyboard.press("Alt+Shift+n")
    panel = page.locator("#novel-annotations")
    quote = A[A.index("雾港"):] + "\n" + B[:B.index("🧵") + 1]
    expect(panel.locator("form blockquote")).to_have_text(quote, use_inner_text=False)
    panel.get_by_label("批注（选填）").fill("手稿中海湾的异名。")
    panel.get_by_label("划线颜色").select_option("green")
    button(panel, "保存划线").click()
    expect(panel.get_by_role("status")).to_have_text("划线笔记已保存。")
    api = f"{base}/api/books/{KEY}/annotations"
    item, = page.request.get(api).json()["items"]
    assert (item["url"], item["quote"], item["note"], item["color"]) == (urls[0], quote, "手稿中海湾的异名。", "green")
    assert item["start"] == {"paragraph": i, "offset": A.index("雾港")}
    assert item["end"] == {"paragraph": i + 1, "offset": B.index("🧵") + 1}
    assert page.url == reader_url
    button(panel, "修改").click()
    panel.get_by_label("划线颜色").select_option("rose")
    panel.get_by_label("批注（选填）").fill("校样已核对。")
    button(panel, "保存划线").click()
    expect(panel.locator("li")).to_contain_text("校样已核对。")
    assert page.request.get(api).json()["items"][0]["revision"] != item["revision"]
    button(panel, "关闭").click()
    page.wait_for_function("CSS.highlights.get('novel-note-rose')?.size === 1 && !CSS.highlights.has('novel-note-green')")
    page.keyboard.press("ArrowRight")
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    page.keyboard.press("Alt+Shift+n")
    expect(panel.get_by_role("status")).to_have_text("还没有划线笔记。")
    panel.get_by_label("查看范围").select_option("book")
    expect(panel.locator("li")).to_have_count(1)
    original = cache.read_text()
    cache.write_text("重版说明在卷首。\n" + original)
    button(panel, "回到原文").click()
    expect(panel).to_be_hidden()
    target = ps.nth(i + 1)
    expect(target).to_be_focused()
    expect(target).to_be_in_viewport()
    page.wait_for_function("CSS.highlights.get('novel-note-rose')?.size === 1")
    assert page.evaluate("""() => {
        const [r]=CSS.highlights.get('novel-note-rose'); return r.toString();
    }""") == quote.replace("雾港", "灯塔旁的旧码头").replace("\n", "")
    snap(page, "wide-return")
    page.keyboard.press("ArrowRight")
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    page.keyboard.press("Alt+Shift+n")
    expect(panel.locator("li")).to_have_count(1)
    before = page.evaluate("({url:location.href,y:scrollY,title:document.title})")
    # The original resolve succeeds, then a local rewrite wins before the reader
    # fetches the chapter. The second version check must precede any navigation.
    def rewrite_after_resolve(route):
        response = route.fetch()
        assert response.ok
        cache.write_text(original + "\n" + original)
        route.fulfill(response=response)
    page.route("**/annotations/*/resolve", rewrite_after_resolve, times=1)
    button(panel, "回到原文").click()
    expect(panel.get_by_role("status")).to_contain_text("位置已变更")
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    assert page.evaluate("({url:location.href,y:scrollY,title:document.title})") == before
    with page.expect_response(lambda r: r.url.endswith("/resolve")) as resolved:
        button(panel, "回到原文").click()
    assert resolved.value.status == 409
    expect(panel.get_by_role("status")).to_contain_text("核对")
    assert page.evaluate("({url:location.href,y:scrollY,title:document.title})") == before
    expect(page.locator("#paper h1")).to_have_text(SECOND)
    button(panel, "删除").click()
    button(panel, "取消删除").click()
    assert len(page.request.get(api).json()["items"]) == 1
    button(panel, "删除").click()
    button(panel, "确认删除").click()
    expect(panel.locator("li")).to_have_count(0)
    assert page.request.get(api).json()["items"] == []
    assert page.request.get(api.replace("/annotations", "/bookmarks")).json()["items"] == []
    assert not errors


def test_touch_native_selection_at_320(shelf):
    base, desktop, urls, _ = shelf
    with desktop.context.browser.new_context(viewport={"width": 320, "height": 650},
                                            is_mobile=True, has_touch=True) as context:
        context.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        errors = checked_page(page)
        enter(page, base, 2)
        p = page.locator("#paper .body p").first
        p.scroll_into_view_if_needed()
        x, y = point(p, 13)
        page.evaluate("""() => window.addEventListener('contextmenu', e => {
            window.nativeMenuAllowed = !e.defaultPrevented;
        }, {once:true})""")
        session = context.new_cdp_session(page)
        page.bring_to_front()
        page.wait_for_function("document.hasFocus()")
        session.send("Input.synthesizeTapGesture", {"x": x, "y": y, "gestureSourceType": "touch", "duration": 1000})
        page.wait_for_function("!getSelection().isCollapsed")
        assert page.evaluate("getSelection().toString()") == "moonlight"
        assert page.evaluate("window.nativeMenuAllowed") is True
        chip = page.locator("#annotation-selection")
        expect(chip).to_be_in_viewport()
        rect = chip.bounding_box()
        assert 48 <= rect["height"] and rect["width"] < 160 and rect["x"] >= 0 and rect["x"] + rect["width"] <= 320
        assert rect["y"] + rect["height"] <= page.locator(".mobile-bar").bounding_box()["y"]
        snap(page, "touch-selection")
        chip.tap()
        panel = page.locator("#novel-annotations")
        expect(panel.locator("form blockquote")).to_have_text("moonlight")
        panel.get_by_label("批注（选填）").fill("核对月光的译名。")
        snap(page, "touch-note")
        button(panel, "保存划线").tap()
        expect(panel.get_by_role("status")).to_have_text("划线笔记已保存。")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        item, = page.request.get(f"{base}/api/books/{KEY}/annotations").json()["items"]
        assert (item["url"], item["start"]["offset"], item["end"]["offset"]) == (urls[1], 10, 19)
        button(panel, "关闭").tap()
        page.wait_for_function("CSS.highlights.get('novel-note-yellow')?.size === 1")
        reveal_reader_tools(page)
        button(page, "目录").tap()
        button(page, "划线笔记").tap()
        expect(panel.locator("li")).to_contain_text("核对月光的译名。")
        assert not errors


def test_bookmark_and_paged_landing_share_rendered_text(shelf):
    base, page, _, _ = shelf
    errors = checked_page(page)
    enter(page, base, 1)
    book = f"{base}/api/books/{KEY}"
    button(page, "书签与正文查找").click()
    locations = page.locator("#novel-locations")
    locations.get_by_label("查找已下载正文").fill("月影沉进海湾")
    button(locations, "查找").click()
    button(locations, "保存书签").click()
    expect(locations.get_by_role("status")).to_contain_text("1 枚书签")
    original = page.request.get(book + "/bookmarks").json()["items"]
    button(locations, "从这里阅读").click()
    mark = page.locator("#paper mark")
    expect(mark).to_have_text("月影沉进海湾")
    # The browser now has three separate Text nodes inside this paragraph.
    drag(page, mark, 1, mark, 3)
    page.locator("#annotation-selection").click()
    panel = page.locator("#novel-annotations")
    expect(panel.locator("form blockquote")).to_have_text("影沉进")
    button(panel, "保存划线").click()
    expect(panel.get_by_role("status")).to_have_text("划线笔记已保存。")
    button(panel, "关闭").click()
    expect(mark).to_have_text("月影沉进海湾")
    reveal_reader_tools(page)
    button(page, "阅读设置").click()
    page.locator("#reader-layout").select_option("paged")
    page.locator("#novel-han-mode").select_option("s2t")
    page.wait_for_function("!document.querySelector('#novel-han-status').textContent.includes('正在')")
    page.keyboard.press("Escape")
    expect(mark).to_have_text("月影沉進海灣")
    page.wait_for_function("""() => [...(CSS.highlights.get('novel-note-yellow') || [])]
        .some(r => r.toString() === '影沉進')""")
    reveal_reader_tools(page)
    page.locator("#btn-next").click()
    expect(page.locator("#paper h1")).to_have_text("第二章 潮汐表")
    page.keyboard.press("Alt+Shift+n")
    panel.get_by_label("查看范围").select_option("book")
    button(panel, "回到原文").click()
    expect(panel).to_be_hidden()
    expect(page.locator("#paper.paged .body p").nth(len(PREFIX))).to_be_focused()
    page.wait_for_function("""() => {
        const [r] = CSS.highlights.get('novel-note-yellow') || [];
        if (!r) return false;
        const box = r.getBoundingClientRect(), page = document.querySelector('#paper .reader-flow').getBoundingClientRect();
        return r.toString() === '影沉進' && box.left >= page.left-1 && box.right <= page.right+1 &&
            box.top >= 0 && box.bottom <= innerHeight;
    }""")
    assert page.request.get(book + "/bookmarks").json()["items"] == original
    assert not errors


def test_stale_edits_and_deletes_preserve_the_newer_note(shelf):
    base, page, _, _ = shelf
    enter(page, base, 2)
    p = page.locator("#paper .body p").first
    drag(page, p, 10, p, 18)
    page.locator("#annotation-selection").click()
    panel = page.locator("#novel-annotations")
    button(panel, "保存划线").click()
    expect(panel.locator("li")).to_have_count(1)
    api = f"{base}/api/books/{KEY}/annotations"
    def other_writer(note):
        item, = page.request.get(api).json()["items"]
        response = page.request.post(f"{api}/{item['id']}", data={
            "revision": item["revision"], "color": "blue", "note": note})
        assert response.ok, response.text()

    button(panel, "修改").click()
    panel.get_by_label("批注（选填）").fill("本窗口的草稿")
    other_writer("校对员甲的批注")
    button(panel, "保存划线").click()
    expect(panel.get_by_role("status")).to_contain_text("刷新")
    expect(panel.get_by_label("批注（选填）")).to_have_value("本窗口的草稿")
    button(panel, "取消").click()
    expect(panel.locator("li")).to_contain_text("校对员甲的批注")
    button(panel, "删除").click()
    other_writer("校对员乙的新批注")
    button(panel, "确认删除").click()
    expect(panel.get_by_role("status")).to_contain_text("刷新")
    button(panel, "刷新").click()
    expect(panel.locator("li")).to_contain_text("校对员乙的新批注")
    expect(page.locator("#paper h1")).to_have_text(SECOND)
