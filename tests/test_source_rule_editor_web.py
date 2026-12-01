"""Real Chrome, the normal source list and editor API, and a disposable Legado source."""
import json
import threading
from contextlib import contextmanager
from io import BytesIO

import pytest

expect = pytest.importorskip("playwright.sync_api").expect
UID = "潮汐-station"
NAME = "潮汐 12 号观测站"
ROOT = "https://tidal.example"
HTML = "".join(f'<article><a href="/station/{i}">测站 {i}</a></article>' for i in range(69))
JSON_SAMPLE = '{"chapter":{"text":"潮汐日志正文"}}'


@pytest.fixture
def coast(reader_browser, tmp_path, monkeypatch):
    from engine import opds, source_mgr

    base, page = reader_browser
    folder = tmp_path / "sources"
    folder.mkdir()
    monkeypatch.setattr(source_mgr, "SOURCES_DIR", str(folder))
    original = {
        "uid": UID, "bookSourceName": NAME, "bookSourceUrl": ROOT, "bookSourceGroup": "海岸",
        "enabled": True, "searchUrl": "/index", "ruleSearch": {"bookList": "//article", "name": "a@text",
        "bookUrl": "a@href"}, "ruleBookInfo": {"name": "//h1/text()"},
        "ruleToc": {"chapterList": "//li"}, "ruleContent": {"content": "//p/text()"},
    }
    path = folder / "one.json"
    path.write_text(json.dumps(original), encoding="utf-8")
    for n in range(20):
        other = dict(original, uid=f"coast-{n}", bookSourceName=f"潮汐 {n:02d} 号副站")
        (folder / f"coast-{n}.json").write_text(json.dumps(other), encoding="utf-8")
    adapter = dict(original, uid="coast-adapter", bookSourceName="适配器合成源", bookSourceUrl="https://www.aozora.gr.jp")
    (folder / "adapter.json").write_text(json.dumps(adapter), encoding="utf-8")
    source_mgr.invalidate_sources_cache()
    calls, errors = [], []
    gate = threading.Event()

    @contextmanager
    def resource(url, limit, timeout, **kwargs):
        calls.append(url)
        if url == ROOT + "/unavailable":
            raise OSError("sample unavailable")
        if url == ROOT + "/slow":
            assert gate.wait(10)
        yield url, "text/html", BytesIO(HTML.encode())

    monkeypatch.setattr(opds, "resource", resource)
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(5000)
    yield base, page, path, calls, gate
    gate.set()
    source_mgr.invalidate_sources_cache()
    assert not errors


def enter(coast, width):
    base, page, *_ = coast
    page.set_viewport_size({"width": width, "height": 900 if width >= 900 else 780})
    page.goto(base + "/sources")
    page.get_by_label("过滤书源", exact=True).fill("潮汐")
    page.get_by_label("按分组过滤书源").select_option("海岸")
    entry = page.get_by_role("link", name="编辑与试跑 " + NAME)
    entry.evaluate("""a => {
        a.scrollIntoView({block:'center', behavior:'instant'});
        a.addEventListener('click', () => sessionStorage.setItem('test.sourceDepartureTop',
            String(a.getBoundingClientRect().top)), {once:true});
    }""")
    page.locator(".source-row").filter(has=entry).get_by_role("switch").press("Tab")
    expect(entry).to_be_focused()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    entry.press("Enter")
    expect(page).to_have_title(NAME + " · 编辑与试跑规则")
    expect(page.get_by_role("heading", name="编辑与试跑规则")).to_be_visible()
    expect(page.locator("#source-name")).to_have_text(NAME)
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    return entry, float(page.evaluate("sessionStorage.getItem('test.sourceDepartureTop')"))


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def paste(page, text):
    page.get_by_role("radio", name="粘贴 HTML / JSON").check()
    page.get_by_label("样本 HTML / JSON").fill(text)


@pytest.mark.parametrize("width", [320, 390, 1280])
def test_sample_preview_save_and_return(coast, width, tmp_path):
    _, page, path, calls, _ = coast
    original = json.loads(path.read_text())
    console_errors = []
    page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
    entry, y = enter(coast, width)
    stages = page.get_by_label("采集阶段")
    assert stages.locator("option").all_text_contents() == ["搜索", "详情", "目录", "正文"]
    expect(page.get_by_label("样本 URL", exact=True)).to_have_value(ROOT)
    run = button(page, "试跑当前草稿")
    save = button(page, "保存本阶段规则")
    expect(save).to_be_disabled()
    if width < 900:
        page.get_by_role("link", name="跳到试跑样本").press("Enter")
        expect(page.get_by_role("heading", name="试跑样本")).to_be_focused()
    paste(page, HTML)
    run.press("Enter")
    expect(page.locator("#steps")).to_contain_text("作品列表 · 命中 69 项")
    expect(page.locator("#steps")).to_contain_text("书名 · 命中 64 项")
    expect(page.locator("#steps")).to_contain_text(ROOT + "/station/0")
    expect(page.locator("#preview-status")).to_contain_text("仅抽查前 64 行")
    assert not calls
    if width < 900:
        page.get_by_role("link", name="回到阶段规则").press("Enter")
        expect(page.get_by_role("heading", name="阶段规则")).to_be_focused()
    stages.select_option("detail")
    page.locator("#rule-name").fill("//h2/text()")
    stages.select_option("toc")
    expect(page.get_by_label("章节列表", exact=False)).to_have_value("//li")
    stages.select_option("content")
    page.locator("#rule-content").fill("$.chapter.text")
    paste(page, JSON_SAMPLE)
    run.press("Enter")
    expect(page.locator("#steps")).to_contain_text("潮汐日志正文")
    assert json.loads(path.read_text()) == original and not calls
    if width < 900:
        expect(page.locator("#result-title")).to_be_focused()
    expect(page.locator("#steps pre").first).to_be_in_viewport()
    page.screenshot(path=tmp_path / f"editor-{width}.png")
    with page.expect_request(lambda req: req.method == "POST" and req.url.endswith("/rule-editor")) as request:
        save.press("Enter")
    assert set(request.value.post_data_json) == {"revision", "stage", "rules"}
    assert request.value.post_data_json["stage"] == "content"
    assert "name" not in request.value.post_data_json["rules"]
    expect(page.locator("#save-status")).to_have_text("已保存此阶段规则。")
    expect(page.locator("#steps")).to_contain_text("潮汐日志正文")
    stored = json.loads(path.read_text())
    assert stored["ruleContent"]["content"] == "$.chapter.text"
    for key in ("ruleSearch", "ruleBookInfo", "ruleToc"):
        assert stored[key] == original[key]
    stages.select_option("detail")
    expect(page.locator("#rule-name")).to_have_value("//h2/text()")
    expect(save).to_be_enabled()
    if width == 390:
        page.go_back()
    else:
        page.get_by_role("link", name="返回来源管理", exact=False).press("Enter")
    expect(entry).to_be_focused()
    expect(page.get_by_label("过滤书源", exact=True)).to_have_value("潮汐")
    expect(page.get_by_label("按分组过滤书源")).to_have_value("海岸")
    assert abs(entry.bounding_box()["y"] - y) <= 2
    entry.press("Enter")
    stages.select_option("content")
    expect(page.locator("#rule-content")).to_have_value("$.chapter.text")
    stages.select_option("detail")
    expect(page.locator("#rule-name")).to_have_value("//h1/text()")
    assert not console_errors


def test_conflicting_save_keeps_input_and_merges_only_edited_fields(coast):
    base, page, path, *_ = coast
    enter(coast, 390)
    page.get_by_label("采集阶段").select_option("detail")
    api = base + f"/api/sources/{UID}/rule-editor"
    dto = page.request.get(api).json()
    page.locator("#rule-name").fill("//h3/text()")
    paste(page, "<h3>我的草稿</h3>")
    button(page, "试跑当前草稿").click()
    expect(page.locator("#steps")).to_contain_text("我的草稿")
    other = {"name": "//h2/text()", "author": ".latest-author@text"}
    assert page.request.post(api, data={"stage": "detail", "rules": other, "revision": dto["revision"]}).ok
    save = button(page, "保存本阶段规则")
    with page.expect_response(lambda r: r.url.endswith("/rule-editor") and r.status == 409):
        save.press("Enter")
    compare = button(page, "查看最新规则")
    expect(compare).to_be_focused()
    expect(save).to_be_disabled()
    expect(page.locator("#rule-name")).to_have_value("//h3/text()")
    expect(page.locator("#sample")).to_have_value("<h3>我的草稿</h3>")
    expect(page.locator("#steps")).to_contain_text("我的草稿")
    compare.press("Enter")
    expect(page.locator("#latest")).to_contain_text("//h2/text()")
    button(page, "保留我的修改并采用此版本").press("Enter")
    expect(page.locator("#rule-author")).to_have_value(".latest-author@text")
    expect(page.locator("#rule-name")).to_have_value("//h3/text()")
    assert json.loads(path.read_text())["ruleBookInfo"] == other
    save.press("Enter")
    expect(page.locator("#save-status")).to_contain_text("已保存")
    assert json.loads(path.read_text())["ruleBookInfo"] == {**other, "name": "//h3/text()"}


def test_url_empty_failure_and_superseded_preview(coast):
    _, page, path, calls, gate = coast
    original = path.read_bytes()
    enter(coast, 1280)
    address = page.get_by_label("样本 URL", exact=True)
    run = button(page, "试跑当前草稿")
    posts = []
    page.on("request", lambda r: posts.append(r.post_data_json)
            if r.url.endswith("/rule-preview") else None)
    address.fill(ROOT + "/index")
    run.click()
    expect(page.locator("#steps")).to_contain_text("测站 0")
    assert calls == [ROOT + "/index"] and "sample" not in posts[-1]
    page.locator("#rule-bookList").fill("//missing")
    run.click()
    expect(page.locator("#steps")).to_contain_text("未命中")
    page.get_by_label("采集阶段").select_option("content")
    page.locator("#rule-content").fill("@js:unsupportedRule")
    address.fill(ROOT + "/index")
    run.click()
    expect(page.locator("#steps")).to_contain_text("无法执行")
    address.fill(ROOT + "/unavailable")
    run.click()
    expect(page.locator("#preview-status")).to_contain_text("读取失败")
    expect(page.locator("#rule-content")).to_have_value("@js:unsupportedRule")
    address.fill(ROOT + "/slow")
    with page.expect_request("**/rule-preview"):
        run.click()
    page.get_by_label("采集阶段").select_option("search")
    gate.set()
    paste(page, "<article></article>")
    run.click()
    expect(page.locator("#steps")).to_contain_text("作品列表 · 未命中")
    assert path.read_bytes() == original


def test_adapter_preview_and_direct_return(coast):
    base, page, _, calls, _ = coast
    page.set_viewport_size({"width": 320, "height": 740})
    page.goto(base + "/sources/coast-adapter/rule-editor")
    expect(page.locator("#adapter")).to_contain_text("实际采集使用内置适配器")
    page.get_by_label("采集阶段").select_option("content")
    page.locator("#rule-content").fill("$.chapter.text")
    paste(page, JSON_SAMPLE)
    button(page, "试跑当前草稿").press("Enter")
    expect(page.locator("#steps")).to_contain_text("潮汐日志正文")
    expect(button(page, "保存本阶段规则")).to_be_disabled()
    assert not calls
    page.get_by_role("link", name="返回来源管理", exact=False).press("Enter")
    expect(page.get_by_role("link", name="编辑与试跑 适配器合成源")).to_be_focused()



def test_editor_retry_and_return_without_navigation_api(coast):
    _, page, *_ = coast
    page.add_init_script("Object.defineProperty(window, 'navigation', {value: undefined})")
    entry, y = enter(coast, 390)
    page.route("**/api/sources/*/rule-editor", lambda route: route.fulfill(
        status=502, json={"error": "本次未读取到规则"}), times=1)
    page.reload()
    expect(page.locator("#load-status")).to_contain_text("本次未读取到规则")
    button(page, "重新读取").press("Enter")
    expect(page.get_by_label("采集阶段")).to_be_enabled()
    page.get_by_role("link", name="返回来源管理", exact=False).press("Enter")
    expect(entry).to_be_focused()
    assert abs(entry.bounding_box()["y"] - y) <= 2
    expect(page.get_by_label("过滤书源", exact=True)).to_have_value("潮汐")
    expect(page.get_by_label("按分组过滤书源")).to_have_value("海岸")


def test_mobile_touch_sample_and_reflow(coast, tmp_path):
    base, desktop, _, calls, _ = coast
    browser = desktop.context.browser
    context = browser.new_context(is_mobile=True, has_touch=True, viewport={"width": 390, "height": 844})
    try:
        context.route("**/*", lambda route: route.continue_()
                      if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        page.goto(base + "/sources?q=潮汐&group=海岸")
        row = page.get_by_role("link", name="编辑与试跑 " + NAME)
        # The source link is visible near the bottom of the portrait screen. Its
        # old Y will be outside the landscape viewport when the list reflows.
        row.evaluate("a => scrollBy({top:a.getBoundingClientRect().top - 620, behavior:'instant'})")
        assert 590 < row.bounding_box()["y"] < 650
        row.tap()
        expect(page.locator("#source-name")).to_have_text(NAME)
        page.get_by_label("采集阶段").select_option("content")
        page.locator("#rule-content").fill("$.chapter.text")
        page.get_by_role("link", name="跳到试跑样本").tap()
        page.get_by_role("radio", name="粘贴 HTML / JSON").tap()
        page.locator("#sample").fill(JSON_SAMPLE)
        button(page, "试跑当前草稿").tap()
        expect(page.locator("#steps pre")).to_have_text("潮汐日志正文")
        expect(page.locator("#steps pre")).to_be_in_viewport()
        page.screenshot(path=tmp_path / "mobile-touch.png")
        page.set_viewport_size({"width": 844, "height": 390})
        expect(page.locator("#sample")).to_have_value(JSON_SAMPLE)
        assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
        assert not calls
        page.go_back()
        expect(row).to_be_focused()
        expect(row).to_be_in_viewport(ratio=1)
        page.screenshot(path=tmp_path / "landscape-return.png")
    finally:
        context.close()


def test_search_reports_when_title_and_link_are_in_different_rows(coast, tmp_path):
    _, page, _, calls, _ = coast
    enter(coast, 320)
    page.locator("#rule-name").fill(".title@text")
    paste(page, '<article><b class="title">潮位</b></article><article><a href="/other">另一条</a></article>')
    button(page, "试跑当前草稿").click()
    expect(page.locator("#steps")).to_contain_text("书名 · 命中 1 项")
    expect(page.locator("#steps")).to_contain_text("作品链接 · 命中 1 项")
    expect(page.locator("#preview-status")).to_contain_text("没有一条同时具备书名和链接")
    page.screenshot(path=tmp_path / "split-search-rows.png")
    paste(page, '<article><a class="title" href="/same">同一条</a></article>')
    button(page, "试跑当前草稿").click()
    expect(page.locator("#preview-status")).to_contain_text("本阶段试跑通过")
    expect(page.locator("#preview-status")).not_to_contain_text("没有一条")
    assert not calls
