"""Exchange a real downloaded note file between two isolated local libraries."""
import os
import re
from pathlib import Path
from urllib.parse import quote

import pytest
from novel_detail_web_actions import open_novel_tools
from novel_reader_controls import open_chapter_steps
from test_book_transfer import (
    libraries as libraries,  # noqa: PLC0414 - shared pytest fixture
)

expect = pytest.importorskip("playwright.sync_api").expect
LEAVE = "我也想在这里停一下。"
KEEP = "只留给自己的想法。"
BODY = "\n".join(["第一章 河口", "清晨去看水位。", *[
    f"第{i}次观测，记录水面到刻度线的距离。" for i in range(1, 55)
], "测尺回到原位。", "第二章 上游", "次日清点记录。"])


def add_book(client, body=BODY):
    imported = client.post("/api/books/import?filename=沿河观测.txt", data=body.encode())
    assert imported.status_code == 201, imported.data
    return quote(imported.json["key"], safe="")


def from_detail(page, detail):
    page.goto(detail)
    open_novel_tools(page)
    page.get_by_role("link", name="离线共读留言").click()
    expect(page.get_by_role("heading", name="本书留言")).to_be_visible()


def from_reader(page):
    open_chapter_steps(page)
    page.get_by_role("link", name="离线共读留言").click()
    expect(page.get_by_role("heading", name="本书留言")).to_be_visible()


def read_passage(page, action, target):
    def recorded(response):
        if not response.url.endswith("/recap/passages") or not response.ok:
            return False
        return any(span["paragraph"] == target for span in response.request.post_data_json["passages"])
    with page.expect_response(recorded, timeout=15000):
        action()


def select_file(page, path):
    with page.expect_file_chooser() as chooser:
        page.get_by_label("从本机选择 JSON 文件", exact=False).click()
    chooser.value.set_files(path)


def evidence(page, name):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if folder := os.getenv("WR_BUDDY_EVIDENCE"):
        if page.viewport_size["width"] < 400:
            panel = page.locator("#receive" if name == "preview" else "#messages")
            panel.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
        page.screenshot(path=Path(folder) / f"{name}-{page.viewport_size['width']}.png")


def test_private_and_non_library_entries(libraries, reader_browser):
    client, use = libraries
    use("private")
    key = add_book(client)
    base, page = reader_browser
    calls = []
    page.on("request", lambda req: calls.append(req.url) if "/api/" in req.url and "buddy-notes" in req.url else None)
    page.goto(f"{base}/reader/{key}?private=1")
    expect(page.locator("#paper h1")).to_have_text("第一章 河口")
    expect(page.locator("#buddy-notes-open")).to_have_count(0)
    page.goto(f"{base}/novel_detail?key={key}&private=1")
    expect(page.get_by_text("离线共读留言", exact=True)).to_have_count(0)
    page.goto(f"{base}/novel_detail?name=河口")
    expect(page.get_by_text("离线共读留言", exact=True)).to_have_count(0)
    page.set_extra_http_headers({"X-Reader-Private": "1"})
    response = page.goto(f"{base}/books/{key}/buddy-notes")
    assert "no-store" in response.headers["cache-control"]
    expect(page.get_by_text("当前为无痕阅读。", exact=False)).to_be_visible()
    expect(page.locator("input,textarea")).to_have_count(0)
    assert calls == []
    endpoint = f"/api/books/{key}/buddy-notes"
    for query in ("", "?private=1"):
        if query:
            page.set_extra_http_headers({})
        result = page.evaluate("""async url => {
          const reply = await fetch(url);
          return [reply.status, await reply.json()];
        }""", endpoint + query)
        assert result[0] == 409 and "无痕" in result[1]["error"]
        assert not ({"items", "positions", "locked"} & result[1].keys())


@pytest.mark.parametrize("width,height", [(1280, 820), (280, 700)])
def test_export_select_preview_import_and_read_to_unlock(libraries, reader_browser, tmp_path, width, height):
    client, use = libraries
    use("author")
    key = add_book(client)
    base, author = reader_browser
    size = {"width": width, "height": height}
    author.set_viewport_size(size)
    detail = f"{base}/novel_detail?key={key}&catalog=local&from=downloaded#catalog-label"
    reader = f"{base}/reader/{key}?ch=1&catalog=local"
    errors, exports = [], []

    def watch(page):
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    watch(author)
    author.on("request", lambda r: exports.append(r.post_data_json) if r.url.endswith("/buddy-notes/export") else None)
    from_detail(author, detail)
    expect(author.locator("#save")).to_be_disabled()
    expect(author.get_by_role("link", name="返回作品")).to_have_attribute("href", detail)
    author.get_by_role("link", name="返回作品").click()
    expect(author).to_have_url(detail)

    # Actually display and dwell at both ends of one chapter. No synthetic
    # progress, recap request, handwritten JSON attachment or intercepted API.
    read_passage(author, lambda: author.goto(reader), 0)
    if width == 1280:
        # Accumulate enough genuine viewport records to exercise the second page.
        for paragraph in (15, 30, 45):
            text = author.locator(f"#paper p[data-recap-paragraph='{paragraph}']")
            read_passage(author, lambda p=text: p.evaluate("p => p.scrollIntoView({block:'center'})"), paragraph)
    last = author.locator("#paper p[data-recap-paragraph]").last
    target = int(last.get_attribute("data-recap-paragraph"))
    read_passage(author, last.scroll_into_view_if_needed, target)
    from_reader(author)
    expect(author).to_have_title("沿河观测 · 离线共读留言")
    expect(author.get_by_role("link", name="返回阅读器")).to_have_attribute("href", reader)
    chooser = author.get_by_label("我读过的位置")
    wanted = chooser.get_by_role("option", name=re.compile(f"第 {target + 1} 段"))
    if width == 1280:
        author.get_by_role("button", name="下一页").click()
        expect(author.locator("#page-number")).to_have_text("第 2 页")
        author.get_by_role("button", name="上一页").click()
        expect(author.locator("#page-number")).to_have_text("第 1 页")
    while wanted.count() == 0:
        with author.expect_response(lambda r: "/buddy-notes?position_page=" in r.url):
            author.get_by_role("button", name="下一页").click()
        expect(author.locator("#workspace")).to_be_enabled()
    chooser.select_option(label=wanted.first.text_content())
    for message in [LEAVE, KEEP]:
        author.get_by_label("留言正文").fill(message)
        author.get_by_role("button", name="保存到本机").click()
        expect(author.locator("#items li").filter(has_text=message)).to_be_visible()
    assert exports == []
    row = author.locator("#items li").filter(has_text=LEAVE)
    row.get_by_role("checkbox").check()
    evidence(author, "author")
    with author.expect_download() as download, author.expect_response(lambda r: r.url.endswith("/buddy-notes/export")) as exported:
        author.get_by_role("button", name="导出所选留言").click()
    directory = Path(os.environ.get("WR_BUDDY_EVIDENCE", tmp_path))
    saved = directory / f"沿河观测-{width}.json"
    download.value.save_as(saved)
    assert download.value.failure() is None and saved.read_bytes() == exported.value.body()
    assert len(exports) == 1 and exports[0]["ids"] == [row.locator("input").input_value()]
    if width == 1280:
        # The reader's address still says chapter one after an in-page turn.
        # Returning from the notes must restore the chapter actually displayed.
        author.get_by_role("link", name="返回阅读器").click()
        open_chapter_steps(author)
        read_passage(author, lambda: author.locator('#chapter-list [data-ch-idx="2"]').click(), 0)
        from_reader(author)
        expect(author.get_by_label("我读过的位置").locator("option").last).to_contain_text("第二章 上游")
        author.get_by_role("link", name="返回阅读器").click()
        expect(author.locator("#paper h1")).to_have_text("第二章 上游")
        from_reader(author)
        author.wait_for_load_state("networkidle")
    author.goto("about:blank")

    use("friend")
    assert add_book(client) == key
    with author.context.browser.new_context(viewport=size) as friend_context:
        friend = friend_context.new_page()
        friend.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        watch(friend)
        imported, previewed = [], []
        friend.on("request", lambda r: imported.append(r.post_data_buffer) if r.url.endswith("/buddy-notes/import") else None)
        friend.on("request", lambda r: previewed.append(r.post_data_buffer) if r.url.endswith("/buddy-notes/preview") else None)
        from_detail(friend, detail)
        select_file(friend, saved)
        expect(friend.locator("#preview-counts")).to_have_text("新增 1 条，已有 0 条，可见 0 条，未解锁 1 条。")
        expect(friend.locator("#counts")).to_have_text("可见 0 条 · 未解锁 0 条")
        assert not imported and LEAVE not in friend.content()
        evidence(friend, "preview")
        friend.get_by_role("button", name="取消", exact=True).click()
        expect(friend.locator("#preview")).to_be_hidden()
        assert not imported
        select_file(friend, saved)
        friend.get_by_role("button", name="确认导入").click()
        expect(friend.locator("#counts")).to_have_text("可见 0 条 · 未解锁 1 条")
        assert LEAVE not in friend.content()
        select_file(friend, saved)
        expect(friend.locator("#preview-counts")).to_have_text("新增 0 条，已有 1 条，可见 0 条，未解锁 1 条。")
        friend.get_by_role("button", name="确认导入").click()
        expect(friend.locator("#file-status")).to_contain_text("已导入。新增 0 条")
        assert imported == [saved.read_bytes()] * 2
        assert previewed == [saved.read_bytes()] * 3
        read_passage(friend, lambda: friend.goto(reader), 0)
        from_reader(friend)
        expect(friend.locator("#counts")).to_have_text("可见 0 条 · 未解锁 1 条")
        assert LEAVE not in friend.content()
        friend.get_by_role("link", name="返回阅读器").click()
        expect(friend.locator("#paper h1")).to_have_text("第一章 河口")
        read_passage(friend, lambda: friend.locator("#paper p[data-recap-paragraph]").last.scroll_into_view_if_needed(), target)
        from_reader(friend)
        expect(friend.locator("#counts")).to_have_text("可见 1 条 · 未解锁 0 条")
        expect(friend.locator("#items .body-text")).to_have_text(LEAVE)
        expect(friend.locator("#items input")).to_have_count(0)
        assert KEEP not in friend.content()
        friend.get_by_role("link", name="查看与导出").click()
        evidence(friend, "unlocked")
        friend.once("dialog", lambda dialog: dialog.dismiss())
        friend.get_by_role("button", name="移除").click()
        expect(friend.locator("#items li")).to_have_count(1)
        friend.once("dialog", lambda dialog: dialog.accept())
        friend.get_by_role("button", name="移除").click()
        expect(friend.locator("#counts")).to_have_text("可见 0 条 · 未解锁 0 条")
        # A different edition of the same title rejects the genuine export.
        different = add_book(client, BODY + "修订。")
        wrong = friend_context.new_page()
        from_detail(wrong, f"{base}/novel_detail?key={different}&catalog=local")
        with wrong.expect_response(lambda r: r.url.endswith("/buddy-notes/preview")) as rejected:
            select_file(wrong, saved)
        assert rejected.value.status == 409
        expect(wrong.locator("#file-status")).to_contain_text("另一个版本")
        expect(wrong.get_by_role("button", name="确认导入")).to_have_count(0)
        expect(wrong.locator("#counts")).to_have_text("可见 0 条 · 未解锁 0 条")
        assert LEAVE not in wrong.content()
    assert not errors
