"""#067 — Chrome, the bookshelf import control, and self-authored field notes."""
import re
from pathlib import Path

import pytest

from novel_detail_web_actions import open_novel_tools
from test_novel_jump_history_web import survey_epub
from test_short_chapters_web import write_book

expect = pytest.importorskip("playwright.sync_api").expect
TITLE = "港湾断面测绘手记"
OTHER = "仪器交接工作手记"
PATTERN = "^测段[0-9]+$"
CUSTOM = {"kind": "custom", "pattern": PATTERN}
ORIGINAL = "".join(f"测段{i:03d}\r\n复核断面 {i} 的水准读数。\r\n"
                   for i in range(1, 103)).encode("utf-8-sig")
OTHER_TEXT = "第一卷 日班\n核对三脚架及棱镜。\n番外：归档\n已签收水准记录。".encode()


def button(scope, name):
    return scope.get_by_role("button", name=name, exact=True)


def import_file(page, filename, raw, mime="text/plain"):
    control = page.get_by_label("导入 TXT、EPUB 或 CBZ")
    expect(control).to_be_enabled()
    with page.expect_response(lambda r: "/api/books/import?" in r.url) as response:
        control.set_input_files(
            {"name": filename, "mimeType": mime, "buffer": raw})
    assert response.value.ok, response.value.text()
    return response.value.json()["key"]


def open_detail(page, title):
    page.get_by_role("navigation", name="书架视图").get_by_text("已下载", exact=True).click()
    card = page.locator("#books .card").filter(has=page.get_by_role("heading", name=title, exact=True))
    button(card, "详情").click()
    expect(page).to_have_url(re.compile(r"/novel_detail\?key="))
    expect(page).to_have_title(title)
    expect(page.locator("#title")).to_have_text(title)


def test_file_picker_waits_for_shelf_scripts(reader_browser):
    base, page = reader_browser
    held = []
    page.route("**/static/js/library_recent.js", lambda route: held.append(route))
    with page.expect_request("**/static/js/library_recent.js"):
        page.goto(base + "/library", wait_until="commit")
    control = page.get_by_label("导入 TXT、EPUB 或 CBZ")
    expect(control).to_be_disabled()
    assert held
    held[0].continue_()
    expect(control).to_be_enabled()
    with page.expect_file_chooser() as chooser:
        control.click()
    with page.expect_response("**/api/books/import?*") as accepted:
        chooser.value.set_files({"name": "入馆验收.txt", "mimeType": "text/plain",
                                "buffer": "第一章 初测\n核对水准数据。".encode()})
    assert accepted.value.ok
    expect(page.get_by_role("link", name="打开作品")).to_be_visible()


def open_editor(page):
    open_novel_tools(page)
    button(page, "调整分章").click()
    dialog = page.get_by_role("dialog", name="调整分章")
    expect(dialog).to_be_visible()
    return dialog


def preview_custom(dialog):
    dialog.get_by_label("分章规则").select_option("custom")
    dialog.get_by_label("标题匹配表达式").fill(PATTERN)
    expect(button(dialog, "应用分章")).to_be_disabled()
    button(dialog, "预览分章").click()


def saved_original(page):
    open_novel_tools(page)
    with page.expect_download() as saved:
        page.get_by_role("link", name="保存导入原文件").click()
    assert saved.value.failure() is None
    return Path(saved.value.path()).read_bytes()


def test_import_cancel_apply_reopen_other_book_and_original(reader_browser, tmp_path):
    base, page = reader_browser
    errors, applies = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type in ("error", "warning") else None)
    page.on("request", lambda r: applies.append(r.post_data_json) if r.url.endswith("/txt-chapters/apply") else None)
    page.goto(base + "/")
    page.get_by_role("link", name="打开书架").click()
    key = import_file(page, TITLE + ".txt", ORIGINAL)
    other_key = import_file(page, OTHER + ".txt", OTHER_TEXT)
    api = base + "/api/books/"
    before = page.request.get(api + key).json()
    other_before = page.request.get(api + other_key).json()

    open_detail(page, TITLE)
    expect(page.locator("#chap-count")).to_have_text("1 章")
    dialog = open_editor(page)
    expect(dialog.get_by_label("分章规则")).to_have_value("default")
    expect(dialog.get_by_role("status")).to_have_text("共 1 章。")
    preview_custom(dialog)
    expect(dialog.get_by_role("status")).to_have_text("共 102 章，预览前 100 章。")
    rows = dialog.get_by_role("listitem")
    expect(rows).to_have_count(100)
    expect(rows.first).to_contain_text("测段001")
    expect(rows.first).to_contain_text("第 1 行")
    expect(rows.first).to_contain_text("复核断面 1")
    expect(rows.last).to_contain_text("测段100")
    page.screenshot(path=tmp_path / "preview.png")
    button(dialog, "取消").click()
    expect(dialog).to_be_hidden()
    assert not applies
    assert page.request.get(api + key).json() == before
    expect(page.locator("#chap-count")).to_have_text("1 章")

    dialog = open_editor(page)
    expect(dialog.get_by_label("分章规则")).to_have_value("default")
    with page.expect_response(lambda r: r.url.endswith("/txt-chapters/preview")
                              and r.request.post_data_json["rule"] == CUSTOM) as preview:
        preview_custom(dialog)
    revision = preview.value.json()["revision"]
    with page.expect_response(api + key + "/txt-chapters/apply") as applied:
        button(dialog, "应用分章").click()
    assert applied.value.ok, applied.value.text()
    expect(page.locator("#chap-count")).to_have_text("102 章")
    assert applies == [{"rule": CUSTOM, "revision": revision}]
    expect(page.locator("#chap-list .chap-item").last).to_contain_text("测段102")
    assert saved_original(page) == ORIGINAL
    dialog = open_editor(page)
    expect(dialog.get_by_label("分章规则")).to_have_value("custom")
    expect(dialog.get_by_label("标题匹配表达式")).to_have_value(PATTERN)
    expect(dialog.get_by_role("listitem")).to_have_count(100)
    page.set_viewport_size({"width": 390, "height": 740})
    expect(button(dialog, "应用分章")).to_be_in_viewport()
    page.screenshot(path=tmp_path / "narrow-preview.png")
    page.keyboard.press("Escape")
    page.locator("#chap-list .chap-item").last.click()
    expect(page.locator("#paper h1")).to_have_text("测段102")
    expect(page.locator("#paper .body")).to_contain_text("复核断面 102 的水准读数。")

    page.goto(base + "/library")
    open_detail(page, OTHER)
    expect(page.locator("#chap-count")).to_have_text("2 章")
    assert saved_original(page) == OTHER_TEXT
    dialog = open_editor(page)
    expect(dialog.get_by_label("分章规则")).to_have_value("default")
    expect(dialog.get_by_role("listitem")).to_have_count(2)
    assert page.request.get(api + other_key).json() == other_before
    assert len(applies) == 1 and not errors


def test_real_invalid_pattern_and_conflicting_write(reader_browser):
    base, page = reader_browser
    page.goto(base + "/library")
    title = "岸线水准复核手记"
    key = import_file(page, title + ".txt", "测段01\n复核起点。\n测段02\n复核闭合差。".encode())
    path = base + "/api/books/" + key + "/txt-chapters/"
    open_detail(page, title)
    dialog = open_editor(page)
    dialog.get_by_label("分章规则").select_option("custom")
    dialog.get_by_label("标题匹配表达式").fill("[")
    with page.expect_response(lambda r: r.url == path + "preview"
                              and r.request.post_data_json["rule"].get("pattern") == "[") as invalid:
        button(dialog, "预览分章").click()
    assert invalid.value.status == 400
    expect(dialog.get_by_role("status")).to_contain_text(invalid.value.json()["error"])
    expect(button(dialog, "应用分章")).to_be_disabled()

    preview_custom(dialog)
    expect(dialog.get_by_role("status")).to_have_text("共 2 章。")
    # Another client applies a different rule after this tab's preview.
    competing = {"rule": {"kind": "custom", "pattern": "^测段01$"}}
    fresh = page.request.post(path + "preview", data=competing)
    assert fresh.ok, fresh.text()
    write = page.request.post(path + "apply", data={**competing, "revision": fresh.json()["revision"]})
    assert write.ok, write.text()
    with page.expect_response(path + "apply") as conflict:
        button(dialog, "应用分章").click()
    assert conflict.value.status == 409
    expect(dialog.get_by_role("status")).to_contain_text("请重新预览")
    expect(button(dialog, "应用分章")).to_be_disabled()
    expect(dialog.get_by_label("标题匹配表达式")).to_have_value(PATTERN)
    button(dialog, "预览分章").click()
    button(dialog, "应用分章").click()
    expect(page.locator("#chap-count")).to_have_text("2 章")
    expect(page.locator("#chap-list .chap-item").last).to_contain_text("测段02")


def test_retry_requires_new_preview_and_ignores_cancelled_response(reader_browser):
    base, page = reader_browser
    page.goto(base + "/library")
    title = "潮位复核工作手记"
    key = import_file(page, title + ".txt", "测段01\n复核潮位。".encode())

    def legacy_detail(route):
        detail = route.fetch().json()
        detail.pop("txt_chapter_rule", None)
        route.fulfill(json=detail)

    page.route(base + "/api/books/" + key, legacy_detail)
    open_detail(page, title)
    page.set_viewport_size({"width": 390, "height": 740})
    endpoint = base + "/api/books/" + key + "/txt-chapters/"
    previews, applies, pending_writes = [], [], []

    def serve_preview(route):
        previews.append(route)
        if len(previews) == 1:
            route.fulfill(status=503, json={"error": "暂时无法读取测绘手记"})
        elif len(previews) != 2:  # Leave a request outstanding while the user cancels.
            rows = [{"name": f"测段{i}", "line": i, "excerpt": "断面 <b>读数</b>"} for i in range(1, 103)]
            route.fulfill(json={"ok": True, "revision": f"rev-{len(previews)}", "count": len(rows),
                                "chapters": rows, "truncated": False})

    def serve_apply(route):
        applies.append(route.request.post_data_json)
        if len(applies) == 1:
            route.fulfill(status=409, json={"error": "预览版本过期"})
        else:
            pending_writes.append(route)

    page.route(endpoint + "preview", serve_preview)
    page.route(endpoint + "apply", serve_apply)
    dialog = open_editor(page)
    apply = button(dialog, "应用分章")
    status = dialog.get_by_role("status")
    expect(status).to_contain_text("暂时无法读取测绘手记")
    assert previews[0].request.post_data_json == {"rule": {"kind": "default"}}
    expect(apply).to_be_disabled()
    with page.expect_request(endpoint + "preview"):
        button(dialog, "预览分章").click()
    page.keyboard.press("Escape")
    dialog = open_editor(page)
    expect(dialog.get_by_role("listitem")).to_have_count(100)
    previews[1].fulfill(json={"ok": True, "revision": "old", "count": 0, "chapters": [], "truncated": False})
    expect(status).to_have_text("共 102 章，预览前 100 章。")
    expect(dialog.get_by_role("listitem").first).to_contain_text("断面 <b>读数</b>")
    preview_custom(dialog)
    expect(apply).to_be_enabled()
    dialog.get_by_label("标题匹配表达式").fill("^仪器$")
    expect(apply).to_be_disabled()
    expect(dialog.get_by_role("listitem")).to_have_count(0)
    button(dialog, "预览分章").click()
    apply.click()
    expect(status).to_contain_text("预览版本过期")
    expect(apply).to_be_disabled()
    expect(dialog.get_by_label("标题匹配表达式")).to_have_value("^仪器$")
    button(dialog, "预览分章").click()
    expect(apply).to_be_enabled()
    expect(apply).to_be_in_viewport()
    with page.expect_request(endpoint + "apply"):
        apply.click()
    expect(button(dialog, "取消")).to_be_disabled()
    expect(apply).to_be_disabled()
    page.keyboard.press("Escape")
    expect(dialog).to_be_visible()
    with page.expect_response(base + "/api/books/" + key):
        pending_writes[0].fulfill(json={"ok": True})
    expect(dialog).to_be_hidden()
    assert applies == [{"rule": {"kind": "custom", "pattern": "^仪器$"}, "revision": rev}
                       for rev in ("rev-5", "rev-6")]


def test_epub_and_downloaded_survey_book_have_no_adjust_action(reader_browser, monkeypatch, tmp_path):
    from server import novel_api, state

    base, page = reader_browser
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path))
    title = "控制网复测工作手记"
    write_book(tmp_path, "survey-control", title, [("设站复核", "记录仪器高与后视点。")])
    page.goto(base + "/library")
    import_file(page, "河岸测绘手记.epub", survey_epub().read(), "application/epub+zip")
    for name in ("河岸测绘手记", title):
        open_detail(page, name)
        open_novel_tools(page)
        expect(button(page, "清洗预览")).to_be_visible()
        expect(page.locator("#txt-chapters-btn")).to_be_hidden()
        page.go_back()
