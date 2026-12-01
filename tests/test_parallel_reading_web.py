import pytest

from novel_reader_controls import reveal_reader_tools
from test_parallel_reading import make_pair_library as make_pair_library
from test_parallel_reading import endpoint

expect = pytest.importorskip("playwright.sync_api").expect


def open_pair(page):
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置", exact=True).click()
    page.get_by_role("button", name="双书对读", exact=True).click()
    return page.get_by_role("dialog", name="双书对读", exact=True)


def pick(page, side, key):
    page.get_by_role("button", name="选择" + side, exact=True).click()
    picker = page.locator("#compare-picker")
    expect(picker).to_be_visible()
    picker.get_by_role("searchbox").fill(key)
    picker.get_by_role("listitem").get_by_role("button").press("Enter")
    expect(picker).to_be_hidden()


def scroll(page, pane, delta):
    article = pane.get_by_role("article")
    article.hover()
    page.mouse.wheel(0, delta)
    page.wait_for_function("s => document.querySelector('[data-pane=' + s + '] article').scrollTop > 400",
                           arg=pane.get_attribute("data-pane"))


def section(page, name):
    return page.locator(f'[data-pane="{name}"]')


def opening(base, page, key, width):
    page.set_viewport_size(dict(width=width,height=740))
    page.goto(base + "/novel_detail?key=" + key + "&catalog=local")
    page.locator("#chap-list a.chap-item").nth(1).click()
    expect(page.locator("#paper h1")).to_contain_text("放样")
    return open_pair(page)


def test_wide_same_title_real_text_independent_scroll_switch_and_reopen(pair_library, reader_browser, tmp_path):
    client, (a, b, c), _ = pair_library
    base, page = reader_browser
    page.set_default_timeout(6000)
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    def work(key):
        return dict(kind="novel", key=key, title="岸线测绘")
    linked = client.post("/api/edition-links", json=dict(work=work(a), other=work(b), revision="0",
                                                        other_revision="0", action="link"))
    assert linked.status_code == 200, linked.json
    assert client.post("/api/edition-links", json=dict(work=work(b), revision=linked.json["revision"],
                                                       action="label", label="校订本")).status_code == 200
    dialog = opening(base, page, a, 1180)
    left, right = section(page, "left"), section(page, "right")
    expect(left.get_by_role("article")).to_contain_text("手稿记录 00")
    expect(left.locator("h4")).to_contain_text("放样")
    assert client.get(f"/api/books/{b}/progress").json.get("idx") is None
    pick(page, "右书", b)
    expect(right.get_by_role("article")).to_contain_text("校订记录 00")
    expect(right.locator("small")).to_contain_text("校订本")
    lb, rb = left.bounding_box(), right.bounding_box()
    assert lb["x"] + lb["width"] <= rb["x"] + 1
    scroll(page, left, 680)
    left_top = left.locator("article").evaluate("e=>e.scrollTop")
    scroll(page, right, 1200)
    assert left.locator("article").evaluate("e=>e.scrollTop") == left_top
    page.screenshot(path=tmp_path / "parallel-wide.png")
    dialog.get_by_role("button", name="关闭对读").click()
    expect(dialog).to_be_hidden()
    saved = client.get(endpoint(a)).json
    assert saved["positions"][a]["index"] == 2 and saved["positions"][b]["index"] == 1
    assert 0 < saved["positions"][a]["paragraph"] < saved["positions"][b]["paragraph"]
    open_pair(page)
    expect(right.locator("h4")).to_contain_text("踏勘")
    assert abs(left.locator("article").evaluate("e=>e.scrollTop") - left_top) < 3
    right_top = right.locator("article").evaluate("e=>e.scrollTop")
    pick(page, "右书", c)
    expect(right.locator("h3")).to_have_text("测站附录")
    expect(right.get_by_role("article")).to_contain_text("附录记录 00")
    right.locator("select").select_option(index=2)
    expect(right.locator("h4")).to_contain_text("放样")
    pick(page, "右书", b)
    expect(right.get_by_role("article")).to_contain_text("校订记录 00")
    assert abs(right.locator("article").evaluate("e=>e.scrollTop") - right_top) < 3
    pick(page, "左书", c)
    expect(left.get_by_role("article")).to_contain_text("附录记录 00")
    expect(left.locator("h4")).to_contain_text("放样")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(page.locator("#paper .body")).to_contain_text("手稿记录 00")
    assert client.get(f"/api/books/{b}/progress").json.get("idx") is None
    assert not errors


def test_narrow_alternates_and_reopens_on_saved_side(pair_library, reader_browser, tmp_path):
    client, (a, b, _), _root = pair_library
    base, page = reader_browser
    dialog = opening(base, page, a, 320)
    left, right = section(page, "left"), section(page, "right")
    expect(left.locator("h4")).to_contain_text("放样")
    expect(right).to_be_hidden()
    dialog.get_by_role("button", name="右书", exact=True).click()
    picker = page.locator("#compare-picker")
    picker.get_by_role("searchbox").fill(b)
    picker.get_by_role("listitem").get_by_role("button").click()
    expect(right.get_by_role("article")).to_contain_text("校订记录 00")
    expect(left).to_be_hidden()
    right.locator("select").select_option(index=2)
    expect(right.locator("h4")).to_contain_text("放样")
    scroll(page, right, 1000)
    dialog.get_by_role("button", name="左书", exact=True).press("Enter")
    expect(left).to_be_visible()
    expect(right).to_be_hidden()
    dialog.get_by_role("button", name="右书", exact=True).click()
    assert right.locator("article").evaluate("e=>e.scrollTop") > 900
    assert dialog.evaluate("e => e.scrollWidth <= e.clientWidth")
    page.screenshot(path=tmp_path / "parallel-320.png")
    dialog.get_by_role("button", name="关闭对读").click()
    expect(dialog).to_be_hidden()
    page.reload()
    open_pair(page)
    expect(right.locator("h4")).to_contain_text("放样")
    expect(left).to_be_hidden()
    assert right.locator("article").evaluate("e=>e.scrollTop") > 900
    page.set_viewport_size(dict(width=980,height=740))
    expect(left.get_by_role("article")).to_be_visible()
    expect(right.get_by_role("article")).to_be_visible()
    expect(dialog.locator(".compare-recovery")).to_be_hidden()


def test_failed_save_multiwindow_conflict_and_changed_text(pair_library, reader_browser):
    from engine.app_utils import cache_key_of
    client, (a, b, c), books = pair_library
    base, page = reader_browser
    page.set_default_timeout(6000)
    dialog = opening(base, page, a, 980)
    target = section(page, "right")
    pick(page, "右书", b)
    expect(target.get_by_role("article")).to_contain_text("校订记录")
    dialog.get_by_role("button", name="关闭对读").click()
    expect(dialog).to_be_hidden()
    open_pair(page)
    expect(target.get_by_role("article")).to_contain_text("校订记录")
    initial = client.get(endpoint(a)).json
    def cannot_save(route):
        if route.request.method == "POST":
            route.fulfill(status=503, json={"error":"测试书库暂时无法写入"})
        else:
            route.continue_()
    page.route("**" + endpoint(a), cannot_save)
    scroll(page, target, 700)
    dialog.get_by_role("button", name="关闭对读").click()
    expect(dialog).to_be_visible()
    expect(dialog.locator(".compare-feedback")).to_contain_text("无法写入")
    assert client.get(endpoint(a)).json == initial
    page.unroute("**" + endpoint(a), cannot_save)
    dialog.get_by_role("button", name="重试保存").click()
    expect(dialog.locator(".compare-recovery")).to_be_hidden()
    saved = client.get(endpoint(a)).json
    assert saved["positions"][b]["paragraph"] > 0
    # A second client changes the pair; this tab must not silently reselect B.
    assert client.post(endpoint(a), json=dict(revision=saved["revision"], right_key=c)).status_code == 200
    target.locator("select").select_option(index=2)
    expect(dialog.locator(".compare-feedback")).to_contain_text("另一窗口")
    assert client.get(endpoint(a)).json["right_key"] == c
    dialog.get_by_role("button", name="放弃未保存更改并重新读取").click()
    expect(target.get_by_role("article")).to_contain_text("附录记录")
    stamp = saved["positions"][b]
    (books / b / (cache_key_of(stamp["chapter_url"]) + ".cache")).write_text("重新编辑的章节。")
    pick(page, "右书", b)
    expect(target.get_by_role("status")).to_contain_text("正文已变化")
    expect(target.get_by_role("article")).to_be_empty()
    assert client.get(endpoint(a)).json["positions"][b] == stamp
    target.locator("select").select_option(stamp["chapter_url"])
    expect(target.get_by_role("article")).to_contain_text("重新编辑的章节")
    dialog.get_by_role("button", name="关闭对读").click()
    expect(dialog).to_be_hidden()
    assert client.get(endpoint(a)).json["positions"][b]["revision"] != stamp["revision"]


def test_immediate_reload_after_wheel_preserves_visible_position(pair_library, reader_browser):
    client, (a, b, _), _root = pair_library
    base, page = reader_browser
    dialog = opening(base, page, a, 320)
    dialog.get_by_role("button", name="右书", exact=True).click()
    picker = page.locator("#compare-picker")
    picker.get_by_role("searchbox").fill(b)
    picker.get_by_role("listitem").get_by_role("button").click()
    right = section(page, "right")
    expect(right.get_by_role("article")).to_contain_text("校订记录")
    scroll(page, right, 1050)
    page.reload()
    open_pair(page)
    expect(right.locator("h4")).to_contain_text("踏勘")
    assert right.locator("article").evaluate("e=>e.scrollTop") > 900
    assert client.get(endpoint(a)).json["positions"][b]["paragraph"] > 0


def visible_passage(pane):
    return pane.locator("article").evaluate("""article => {
      const edge = article.getBoundingClientRect().top;
      const node = [...article.children].find(n => n.getBoundingClientRect().bottom > edge);
      const rect = node.getBoundingClientRect();
      return [node.textContent, Math.max(0, (edge - rect.top) / rect.height)];
    }""")


def test_choose_using_normal_resume_then_swap_without_moving_the_text(pair_library, reader_browser):
    client, (a, b, _), _root = pair_library
    base, page = reader_browser
    assert client.post(f"/api/books/{b}/progress", json=dict(idx=2, pct=45)).status_code == 200
    ordinary = client.get(f"/api/books/{b}/progress").json
    dialog = opening(base, page, a, 1024)
    pick(page, "右书", b)
    right = section(page, "right")
    expect(right.locator("h4")).to_contain_text("放样")
    right_top = right.locator("article").evaluate("e=>e.scrollTop")
    assert right_top > 500
    text, fraction = visible_passage(right)
    dialog.get_by_role("button", name="选择右书").click()
    page.locator("#compare-picker").get_by_role("button", name="交换左右书").press("Enter")
    left = section(page, "left")
    expect(left.get_by_role("article")).to_contain_text("校订记录 00")
    expect(right.get_by_role("article")).to_contain_text("手稿记录 00")
    restored, offset = visible_passage(left)
    assert restored == text and abs(offset - fraction) < .035
    dialog.get_by_role("button", name="关闭对读").click()
    expect(dialog).to_be_hidden()
    assert client.get(endpoint(a)).json["active"] == "left"
    assert client.get(f"/api/books/{b}/progress").json == ordinary


def test_private_reader_preserves_ordinary_comparison(pair_library, reader_browser):
    client, (a, _, c), _root = pair_library
    base, page = reader_browser
    saved = client.post(endpoint(a), json=dict(revision=0, right_key=c, active="right")).json
    requests = []
    page.on("request", lambda req: requests.append(req.url) if "/parallel-reading" in req.url else None)
    page.goto(base + "/reader/" + a + "?private=1&catalog=local")
    expect(page.locator("#paper .body")).to_contain_text("手稿记录")
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置", exact=True).click()
    expect(page.get_by_role("dialog", name="阅读设置")).to_be_visible()
    expect(page.get_by_role("button", name="双书对读")).to_have_count(0)
    expect(page.locator("#parallel-reader")).to_have_count(0)
    page.goto(base + "/reader/" + a + "?private=1&ch=2&catalog=local")
    expect(page.locator("#paper h1")).to_contain_text("放样")
    reveal_reader_tools(page)
    page.get_by_role("link", name="退出无痕阅读").click()
    expect(page).to_have_url(base + "/novel_detail?key=" + a + "&catalog=local")
    denied = client.post(endpoint(a), headers={"X-Reader-Private":"1"}, json=dict(revision=saved["revision"], active="left"))
    assert denied.status_code == 409 and denied.json["code"] == "private_reading"
    assert client.get(endpoint(a)).json == saved
    assert requests == []
