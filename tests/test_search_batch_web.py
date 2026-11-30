"""Search-to-shelf flows in Chrome with deterministic source streams and a temporary library."""
import json
from urllib.parse import parse_qs, urlsplit

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

TITLE = "潮汐观测档案"
WEST = "https://catalog.example/west"
EAST = "https://catalog.example/east"
COVER = "/static/cover-fixture.svg"


@pytest.fixture
def workspace(reader_browser, monkeypatch, tmp_path):
    from app import app
    from server import manga_api, state

    base, page = reader_browser
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(state, "BOOKS_DIR", str(tmp_path / "books"))
    favorites = tmp_path / "favorites.json"
    for module in (manga_api, state):
        monkeypatch.setattr(module, "MANGA_FAV_FILE", str(favorites))
    client = app.test_client()
    for title, fields in [("航测手记", {}), ("自动归档", {"rule": {"q": "观测"}}), ("隐藏档案", {})]:
        created = client.post("/api/shelves", json={"op": "create", "name": title, **fields}).json
        assert created["ok"], created
        if title == "隐藏档案":
            assert client.post("/api/shelves", json=dict(op="visibility", id=created["id"],
                               revision=created["revision"], hidden=True)).json["ok"]

    issues = []
    page.on("pageerror", lambda e: issues.append(str(e)))
    page.on("console", lambda m: issues.append(m.text) if m.type in {"warning", "error"} else None)
    page.route("**/api/sources", lambda r: r.fulfill(json=dict(sources=[
        dict(uid="records", enabled=True, supports_search=True, bookSourceName="档案索引")])))
    page.route("**/api/manga/sources*", lambda r: r.fulfill(json=dict(sources=[dict(key="records", name="档案索引")])))
    page.route("**/api/manga/favorites/check-updates", lambda r: r.fulfill(json=dict(ok=True, started=0)))
    page.route("**/api/search-detail", lambda r: r.fulfill(json=dict(ok=True, name=TITLE)))
    page.route("**/api/search-toc*", lambda r: r.fulfill(json=dict(ok=True, chapters=[])))
    page.route("**/api/manga/records/west*", lambda r: r.fulfill(json=dict(title=TITLE, chapters=[])))
    page.route("**" + COVER, lambda r: r.fulfill(content_type="image/svg+xml",
               body='<svg xmlns="http://www.w3.org/2000/svg" width="12" height="16"/>'))
    # Flush exactly one SSE event per test action, even across navigation and cold restores.
    page.add_init_script("""(() => {
        const fetchOriginal = window.fetch;
        window.fetch = (url, options) => {
            if (!String(url).includes('/search/stream?')) return fetchOriginal(url, options);
            return Promise.resolve(new Response(new ReadableStream({
                start(controller) {
                    window.sendBatchSearchEvent = event => {
                        controller.enqueue(new TextEncoder().encode('data: '+JSON.stringify(event)+'\\n\\n'));
                        if (event.finished) controller.close();
                    };
                }
            }), {headers:{'Content-Type':'text/event-stream'}}));
        };
    })()""")
    yield base, page, client, favorites
    assert not issues, issues


def emit(page, **event):
    page.wait_for_function("typeof window.sendBatchSearchEvent === 'function'")
    page.evaluate("event => window.sendBatchSearchEvent(event)", dict(done=1, total=3, **event))


def dialog_for(page):
    page.get_by_role("button", name="批量收藏", exact=True).click()
    dialog = page.get_by_role("dialog", name="批量收藏")
    expect(dialog).to_be_visible()
    return dialog


def assert_fits(dialog):
    assert dialog.evaluate("""dialog => {
        const r = dialog.getBoundingClientRect();
        const submit = dialog.querySelector('[type=submit]').getBoundingClientRect();
        return r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight &&
            submit.bottom <= r.bottom && dialog.scrollWidth <= dialog.clientWidth &&
            dialog.querySelector('.batch-versions').scrollWidth <= dialog.querySelector('.batch-versions').clientWidth;
    }""")


def send(page, dialog):
    with page.expect_request(lambda req: urlsplit(req.url).path == "/api/shelves/batch") as req:
        dialog.get_by_role("button", name="确认收藏").click()
    return req.value.post_data_json


def search(page, base, manga=False):
    page.goto(base + ("/manga" if manga else "/"))
    expect(page).to_have_title("漫画 · webnovel_rules" if manga else "发现作品 · webnovel_rules")
    expect(page.get_by_role("heading", name="漫画搜索" if manga else "小说搜索")).to_be_visible()
    expect(page.get_by_role("button", name="批量收藏")).to_be_hidden()
    page.get_by_role("textbox", name="漫画名或禁漫码" if manga else "书名或作者").fill(TITLE)
    page.locator("#manga-search-row .btn-search" if manga else "#btn-search").click()


def novel_versions():
    a = dict(source_uid="records", source_name="海图档案", book_url=EAST,
             author="东岸编者", tags=["海图"], chapter_count=30)
    b = dict(source_uid="records", source_name="海图档案", book_url=WEST,
             author="西岸编者", tags="潮汐，观测", chapter_count=20, cover=COVER)
    group = dict(name=TITLE, author="合并署名", tags=["合并标签"], sources=[a, b])
    late = dict(source_uid="other", source_name="测绘馆", book_url="https://catalog.example/late",
                chapter_count=80)
    return group, dict(group, sources=[late, a, b])


@pytest.mark.parametrize("width", [1180, 320])
def test_novel_snapshot_return_create_retry_and_idempotence(workspace, width, tmp_path):
    base, page, client, _ = workspace
    page.set_viewport_size(dict(width=width, height=740))
    search(page, base)
    early, final = novel_versions()
    emit(page, groups=[early])
    dialog = dialog_for(page)
    expect(dialog.get_by_text("已选 0 / 2 个版本")).to_be_visible()
    dest = dialog.get_by_label("收藏位置")
    dest.select_option(label="稍后读")
    assert dest.locator("option").all_text_contents() == ["请选择收藏位置", "稍后读", "航测手记", "新建普通分组…"]
    expect(dialog.get_by_role("button", name="确认收藏")).to_be_disabled()
    all_versions = dialog.get_by_label("全选当前范围")
    all_versions.check()
    expect(dialog.get_by_text("已选 2 / 2 个版本")).to_be_visible()
    all_versions.uncheck()
    west = dialog.get_by_role("checkbox", name="西岸编者", exact=False)
    west.check()
    dest.select_option(label="新建普通分组…")
    dialog.get_by_label("新分组名称").fill("航线复核")
    emit(page, groups=[final], finished=True)
    expect(page.locator("#search-status")).to_contain_text("搜索结果")
    expect(dialog.get_by_text("已选 1 / 2 个版本")).to_be_visible()
    expect(west).to_be_checked()
    assert_fits(dialog)
    page.screenshot(path=tmp_path / f"novel-editions-{width}.png")
    before = page.url
    dialog.locator(".batch-versions > div").filter(has_text="西岸编者").get_by_role("link").click()
    page.wait_for_url("**/novel_detail?*")
    params = parse_qs(urlsplit(page.url).query)
    assert (params["source_uid"], params["book_url"], params["tags"]) == (["records"], [WEST], ["潮汐", "观测"])
    page.go_back()
    expect(page).to_have_url(before)
    expect(west).to_be_checked()
    expect(dest).to_have_value("create")
    expect(dialog.get_by_label("新分组名称")).to_have_value("航线复核")

    # Fail the first batch after the real group creation. The original editions and
    # returned group ID must be reused, and a successful replay must count as existing.
    page.route("**/api/shelves/batch", lambda r: r.fulfill(json={"error": "暂时无法保存"}), times=1)
    first = send(page, dialog)
    expect(dialog.get_by_role("alert")).to_have_text("暂时无法保存")
    expect(west).to_be_checked()
    assert first["items"] == [dict(kind="novel", source="records", key="", url=WEST, title=TITLE,
                                   author="西岸编者", tags=["潮汐", "观测"], cover=COVER)]
    assert set(first) == {"id", "items"}
    assert send(page, dialog) == first
    expect(page.locator("#batch-notice")).to_have_text("航线复核 · 新增 1，已有 0，共 1 个版本。")
    assert [item["url"] for item in client.get("/api/shelves/" + first["id"]).json["entries"]] == [WEST]

    dialog = dialog_for(page)
    expect(dialog.get_by_text("已选 0 / 3 个版本")).to_be_visible()
    west.check()
    dest.select_option(label="航线复核")
    assert send(page, dialog) == first
    expect(page.locator("#batch-notice")).to_contain_text("新增 0，已有 1，共 1 个版本")


def test_novel_normal_detail_preserves_exact_edition_after_late_final(workspace):
    base, page, _, _ = workspace
    search(page, base)
    early, final = novel_versions()
    emit(page, groups=[early])
    picker = page.get_by_label("选择下载来源")
    picker.select_option("1")
    dialog = dialog_for(page)
    dialog.get_by_label("全选当前范围").check()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    assert not page.evaluate("window._searchCtrl.signal.aborted")
    emit(page, groups=[final], finished=True)
    expect(page.locator("#search-status")).to_contain_text("搜索结果")
    expect(picker).to_have_value("2")
    page.get_by_role("button", name="查看详情").click()
    page.wait_for_url("**/novel_detail?*")
    assert parse_qs(urlsplit(page.url).query)["book_url"] == [WEST]
    page.go_back()
    expect(picker).to_have_value("2")
    expect(dialog).to_be_hidden()


@pytest.mark.parametrize("width", [1180, 320])
def test_manga_page_scope_exclusive_destinations_and_detail_back(workspace, width, tmp_path):
    base, page, client, favorites = workspace
    page.set_viewport_size(dict(width=width, height=740))
    search(page, base, manga=True)

    def manga(source, key, name, author):
        return dict(title=TITLE, author=author, tags=["水文"], cover=COVER,
                    sources=[dict(source=source, source_name=name, id=key)])

    first = manga("records", "first", "第一卷", "编者甲")
    east = manga("records", "east", "海图档案", "东岸编者")
    west = manga("records", "west", "海图档案", "西岸编者")
    emit(page, groups=[first], finished=True, has_more=True)
    page.route("**/api/manga/search?*", lambda r: r.fulfill(json=dict(results=[east, west, west], has_more=False)))
    page.get_by_role("button", name="下一页").click()
    expect(page.locator("#status")).to_contain_text("第 2 页")
    before = page.url
    dialog = dialog_for(page)
    dialog.get_by_label("全选当前范围").check()
    expect(dialog.get_by_text("已选 2 / 2 个版本")).to_be_visible()
    dialog.get_by_label("收藏位置").select_option(label="稍后读")
    payload = send(page, dialog)
    assert set(payload) == {"id", "items"} and payload["id"] == "later"
    assert [item["key"] for item in payload["items"]] == ["east", "west"]
    expect(page.locator("#batch-notice")).to_contain_text("新增 2，已有 0，共 2 个版本")
    assert not favorites.exists()

    dialog = dialog_for(page)
    choices = dialog.locator(".batch-versions > div")
    selected = choices.filter(has_text="西岸编者")
    selected.get_by_role("checkbox").check()
    dialog.get_by_label("收藏位置").select_option(label="漫画收藏并追更")
    assert_fits(dialog)
    page.screenshot(path=tmp_path / f"manga-favorite-{width}.png")
    selected.get_by_role("link").click()
    page.wait_for_url("**/manga_detail?*")
    assert parse_qs(urlsplit(page.url).query)["id"] == ["west"]
    page.go_back()
    expect(page).to_have_url(before)
    expect(selected.get_by_role("checkbox")).to_be_checked()
    expect(dialog.get_by_label("收藏位置")).to_have_value("favorite")
    expect(page.locator("#status")).to_contain_text("第 2 页")
    favorite_body = send(page, dialog)
    assert favorite_body == {"favorite": True, "items": [dict(kind="manga", source="records", key="west",
                            title=TITLE, local=False, author="西岸编者", tags=["水文"], cover=COVER)]}
    expect(page.locator("#batch-notice")).to_contain_text("漫画收藏并追更 · 新增 1，已有 0")
    assert list(json.loads(favorites.read_text())) == ["records:west"]
    assert len(client.get("/api/shelves/later").json["entries"]) == 2
    dialog = dialog_for(page)
    dialog.get_by_role("button", name="取消", exact=True).click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#batch-open")).to_be_focused()


def test_manga_late_result_directory_retry_and_same_name_hidden_group(workspace):
    base, page, _, favorites = workspace
    search(page, base, manga=True)
    a = dict(source="records", source_name="馆藏甲", id="east", author="东岸编者")
    b = dict(source="folio", source_name="馆藏乙", id="west", author="西岸编者", tags=["水文"], cover=COVER)
    early = dict(title=TITLE, author="汇总署名", tags=["汇总标签"], sources=[a, b])
    late = dict(title=TITLE, sources=[dict(source="other", source_name="新增馆藏", id="late")])
    emit(page, groups=[early])
    page.route("**/api/shelves?manual_only=1", lambda r: r.fulfill(json=dict(error="分组暂不可读取")), times=1)
    dialog = dialog_for(page)
    selected = dialog.get_by_role("checkbox", name="馆藏乙", exact=False)
    selected.check()
    expect(dialog.get_by_role("alert")).to_have_text("分组暂不可读取")
    emit(page, groups=[early, late], finished=True)
    expect(page.locator("#status")).to_contain_text("2 部漫画")
    expect(dialog.get_by_text("已选 1 / 2 个版本")).to_be_visible()
    dialog.get_by_role("button", name="刷新分组").click()
    dest = dialog.get_by_label("收藏位置")
    dest.select_option(label="新建普通分组…")
    dialog.get_by_label("新分组名称").fill("隐藏档案")
    batches = []
    page.on("request", lambda req: batches.append(req.post_data_json)
            if urlsplit(req.url).path == "/api/shelves/batch" else None)
    dialog.get_by_role("button", name="确认收藏").click()
    expect(dialog.get_by_role("alert")).to_contain_text("同名分组当前不可加入")
    assert not batches
    expect(selected).to_be_checked()
    dest.select_option(label="航测手记")
    saved = send(page, dialog)
    assert saved["items"] == [dict(kind="manga", source="folio", key="west", local=False, title=TITLE,
                                   author="西岸编者", tags=["水文"], cover=COVER)]
    assert set(saved) == {"id", "items"}
    expect(page.locator("#batch-notice")).to_contain_text("航测手记 · 新增 1")
    assert not favorites.exists()
    dialog = dialog_for(page)
    expect(dialog.get_by_text("已选 0 / 3 个版本")).to_be_visible()
    dialog.get_by_label("全选当前范围").check()
    dialog.get_by_role("button", name="取消", exact=True).click()
    assert len(batches) == 1


def test_narrow_long_list_restores_scroll_focus_and_selection(workspace):
    base, page, _, _ = workspace
    page.set_viewport_size(dict(width=320, height=568))
    search(page, base)
    groups = [dict(name=f"潮位档案 {i:02d}", author="档案室", sources=[dict(
        source_uid="records", source_name="海图档案", book_url=f"https://catalog.example/{i}")])
        for i in range(36)]
    emit(page, groups=groups)
    dialog = dialog_for(page)
    versions = dialog.locator(".batch-versions")
    row = versions.locator(":scope > div").nth(30)
    row.get_by_role("checkbox").check()
    dialog.get_by_label("收藏位置").select_option(label="稍后读")
    link = row.get_by_role("link")
    link.scroll_into_view_if_needed()
    scroll = versions.evaluate("node => node.scrollTop")
    assert scroll > 0
    assert_fits(dialog)
    link.click()
    page.wait_for_url("**/novel_detail?*")
    assert parse_qs(urlsplit(page.url).query)["book_url"] == ["https://catalog.example/30"]
    page.go_back()
    expect(link).to_be_focused()
    expect(row.get_by_role("checkbox")).to_be_checked()
    expect(dialog.get_by_label("收藏位置")).to_have_value("group:later")
    assert abs(versions.evaluate("node => node.scrollTop") - scroll) <= 2
    dialog.get_by_role("button", name="取消", exact=True).click()
    expect(page.locator("#search-results .search-result")).to_have_count(36)
