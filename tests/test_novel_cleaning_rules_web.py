"""#066: exercise the real detail, versioned cleaning, file exchange and recovery in Chrome."""
import json
from pathlib import Path

import pytest

from novel_detail_web_actions import open_novel_tools

from engine.app_utils import cache_key_of
from test_short_chapters_web import write_book

expect = pytest.importorskip("playwright.sync_api").expect
BODY = "海堤上的旧潮尺🌊还在。\n轮值抄件\n潮讯：晚班记录\n船上另有轮值抄件。"
AFTER = "海堤上的新潮尺🌊还在。\n船上另有轮值抄件。"
RULES = [
    dict(kind="literal", find="旧潮尺🌊", replace="新潮尺🌊"),
    dict(kind="line", find="轮值抄件", replace=""),
    dict(kind="line_prefix", find="潮讯：", replace=""),
    dict(kind="line", find="未见的潮位计", replace=""),
]


def button(scope, name):
    return scope.get_by_role("button", name=name, exact=True)


@pytest.fixture
def books(tmp_path, monkeypatch):
    from server import novel_api, state

    root = tmp_path / "books"
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(root))
    for key, uid in [("first", "coast"), ("second", "coast"), ("third", "other"),
                     ("imported", "coast"), ("legacy", "")]:
        statefile = write_book(root, key, "海岸手记 " + key, [("晨班", BODY), ("晚班", BODY)])
        data = json.loads(statefile.read_text())
        data["book"].update(source_uid=uid, source_name="海岸档案")
        if key == "imported":
            data["local_import"] = {"format": "txt"}
        statefile.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return root


def files(root, key):
    folder = root / key
    chapters = json.loads((folder / "_state.json").read_text())["chapters"]
    return [folder / (cache_key_of(row["url"]) + ".cache") for row in chapters]


def open_preview(page, base, key):
    page.goto(base + "/novel_detail?key=" + key)
    expect(page).to_have_title("海岸手记 " + key)
    open_novel_tools(page)
    button(page, "清洗预览").press("Enter")
    return page.get_by_role("dialog", name="清洗已下载正文")


def open_rules(page, preview):
    button(preview, "管理替换规则").press("Enter")
    return page.get_by_role("dialog", name="正文替换规则")


def import_file(page, editor, payload):
    with page.expect_file_chooser() as chooser:
        button(editor, "导入 JSON").press("Enter")
    chooser.value.set_files({"name": "潮汐规则.json", "mimeType": "application/json", "buffer": payload})


def export_file(page, editor):
    with page.expect_download() as download:
        button(editor, "导出当前规则").press("Enter")
    assert download.value.suggested_filename.endswith(".json")
    return Path(download.value.path()).read_bytes()


@pytest.mark.parametrize("width", [320, 1180])
def test_rules_file_to_reviewed_cache_and_restore(books, reader_browser, tmp_path, width):
    base, page = reader_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type in ("warning", "error") else None)
    if width == 320:
        page.set_viewport_size({"width": width, "height": 700})
        device = page.context.new_cdp_session(page)
        device.send("Emulation.setDeviceMetricsOverride", {"width": width, "height": 700, "deviceScaleFactor": 2, "mobile": True})
        device.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    page.set_default_timeout(6000)
    first, kept = files(books, "first")
    preview = open_preview(page, base, "first")
    expect(preview.get_by_text("本次预览没有可变更的正文", exact=False)).to_be_visible()
    editor = open_rules(page, preview)
    expect(editor.locator("[data-scope]")).to_contain_text("同源书共用规则")
    import_file(page, editor, json.dumps({"version": 1, "rules": RULES}, ensure_ascii=False).encode("utf-8-sig"))
    expect(editor.get_by_role("listitem")).to_have_count(4)
    expect(editor.get_by_role("heading", name="核对导入范围")).to_be_focused()
    expect(editor.locator("[data-review-note]")).to_contain_text("同源书共用规则")
    assert page.evaluate("innerWidth") == width
    assert editor.evaluate("e => e.scrollWidth <= e.clientWidth && e.querySelector('.rules-scroll').scrollWidth <= e.querySelector('.rules-scroll').clientWidth")
    page.screenshot(path=tmp_path / f"import-{width}.png")
    page.keyboard.press("Tab")
    expect(button(editor, "确认导入到草稿")).to_be_focused()
    page.keyboard.press("Enter")
    assert page.request.get(base + "/api/books/first/reclean/rules").json()["rules"] == []
    # Manual add, edit and delete use normal keyboard controls.
    button(editor, "新增规则").press("Enter")
    field = editor.get_by_label("查找文字").last
    expect(field).to_be_focused()
    field.fill("重复值")
    editor.get_by_label("替换文字").last.fill("重复值")
    button(editor, "保存规则").press("Enter")
    expect(editor.get_by_role("status")).to_contain_text("规则无效")
    button(editor, "删除规则").last.press("Enter")
    with page.expect_response(lambda r: r.url.endswith("/rules") and r.request.method == "POST") as saved:
        button(editor, "保存规则").press("Enter")
    assert saved.value.ok and saved.value.json()["rules"] == RULES
    expect(editor.get_by_role("status")).to_contain_text("规则已保存")
    exported = export_file(page, editor)
    assert json.loads(exported.decode("utf-8")) == {"version": 1, "rules": RULES}
    assert first.read_text() == kept.read_text() == BODY
    button(editor, "返回本书预览").press("Enter")
    expect(preview.get_by_role("status")).to_contain_text("全书已选 2 章清洗")
    preview.get_by_text("本书规则命中明细（1 条未命中）").press("Enter")
    expect(preview.get_by_text("规则 1 · 2 章命中 2 处")).to_be_visible()
    expect(preview.get_by_text("规则 4 · 本次未命中")).to_be_visible()
    checks = preview.get_by_role("checkbox")
    checks.last.check()
    button(preview, "查看差异").first.press("Enter")
    expect(preview.locator("pre").first).to_contain_text("旧潮尺🌊")
    expect(preview.locator("pre").last).to_contain_text("新潮尺🌊")
    assert first.read_text() == BODY
    button(preview, "返回章节列表").press("Enter")
    expect(checks.last).to_be_checked()
    button(preview, "确认清洗（1 章）").press("Enter")
    expect(preview.get_by_role("status")).to_contain_text("已清洗 1 章，保留 1 章")
    assert first.read_text() == AFTER and kept.read_text() == BODY
    assert all(f.read_text() == BODY for f in files(books, "second"))
    button(preview, "关闭").press("Enter")
    open_novel_tools(page)
    button(page, "恢复清洗前原文").click()
    recovery = page.get_by_role("dialog", name="恢复清洗前原文")
    recovery.get_by_role("checkbox").check()
    button(recovery, "预览恢复（1）").click()
    button(recovery, "确认恢复").click()
    expect(recovery.get_by_role("status")).to_contain_text("已恢复 1 项")
    assert first.read_text() == BODY
    button(recovery, "关闭").click()
    for key in ("second", "third", "legacy", "imported"):
        preview = open_preview(page, base, key)
        editor = open_rules(page, preview)
        expect(editor.locator("[data-scope]")).to_contain_text("同源书共用规则" if key in ("second", "third") else "规则仅对本书生效")
        expect(editor.get_by_label("查找文字")).to_have_count(4 if key == "second" else 0)
        if key == "second":
            assert json.loads(export_file(page, editor))["rules"] == RULES
        if key == "legacy":
            import_file(page, editor, exported)
            expect(editor.locator("[data-review-note]")).to_contain_text("规则仅对本书生效")
            button(editor, "确认导入到草稿").press("Enter")
            button(editor, "保存规则").press("Enter")
            expect(editor.get_by_role("status")).to_contain_text("规则已保存")
            assert page.request.get(base + "/api/books/legacy/reclean/rules").json()["rules"] == RULES
        if key == "imported":
            button(editor, "新增规则").click()
            editor.get_by_label("匹配方式").select_option("line_prefix")
            editor.get_by_label("查找文字").fill("潮讯：")
            button(editor, "保存规则").click()
            expect(editor.get_by_role("status")).to_contain_text("规则已保存")
            editor.get_by_label("替换文字").fill("潮讯已归档")
            button(editor, "保存规则").click()
            expect(editor.get_by_role("status")).to_contain_text("规则已保存")
            assert json.loads(export_file(page, editor))["rules"] == [{**RULES[2], "replace": "潮讯已归档"}]
            button(editor, "删除规则").click()
            button(editor, "保存规则").click()
            expect(editor.get_by_role("status")).to_contain_text("规则已保存")
            assert page.request.get(base + "/api/books/imported/reclean/rules").json()["rules"] == []
            assert page.request.get(base + "/api/books/legacy/reclean/rules").json()["rules"] == RULES
        page.keyboard.press("Escape")
        expect(button(preview, "管理替换规则")).to_be_focused()
        page.keyboard.press("Escape")
    assert not errors


def test_conflict_and_failed_requests_keep_draft_and_preview(books, reader_browser):
    base, page = reader_browser
    page.set_viewport_size({"width": 320, "height": 700})
    page.set_default_timeout(6000)
    first, second = files(books, "first")
    original = BODY + "\n小书亭app"
    for file in (first, second):
        file.write_text(original, encoding="utf-8")
    preview = open_preview(page, base, "first")
    checks = preview.get_by_role("checkbox")
    checks.last.check()
    rules_url = base + "/api/books/first/reclean/rules"
    page.route(rules_url, lambda route: route.fulfill(status=503, json={"error": "规则暂不可读"}), times=1)
    editor = open_rules(page, preview)
    expect(editor.get_by_role("status")).to_contain_text("规则暂不可读")
    button(editor, "读取已保存版本").click()
    button(editor, "新增规则").click()
    editor.get_by_label("查找文字").fill(RULES[0]["find"])
    editor.get_by_label("替换文字").fill(RULES[0]["replace"])
    import_file(page, editor, b'\xff')
    expect(editor.get_by_role("status")).to_contain_text("导入失败")
    duplicate = {"version": 1, "rules": [RULES[0], {**RULES[0], "replace": ""}]}
    import_file(page, editor, json.dumps(duplicate).encode())
    expect(editor.get_by_role("status")).to_contain_text("第 2 条与第 1 条匹配条件重复或冲突")
    import_file(page, editor, b'{"version":2,"rules":[]}')
    expect(editor.get_by_role("status")).to_contain_text("version")
    import_file(page, editor, b'{"version":1,"rules":[]}')
    button(editor, "保留草稿").press("Enter")
    expect(editor.get_by_label("查找文字")).to_have_value(RULES[0]["find"])
    page.route(rules_url, lambda route: route.fulfill(status=503, json={"error": "暂时无法写入"}), times=1)
    button(editor, "保存规则").click()
    expect(editor.get_by_role("status")).to_contain_text("暂时无法写入")
    expect(editor.get_by_label("替换文字")).to_have_value(RULES[0]["replace"])
    page.once("dialog", lambda d: d.dismiss())
    page.keyboard.press("Escape")
    expect(editor).to_be_visible()
    # An actual save from a sibling book makes this editor stale.
    sibling = base + "/api/books/second/reclean/rules"
    def sibling_save(rules):
        revision = page.request.get(sibling).json()["revision"]
        assert page.request.post(sibling, data={"version": 1, "rules": rules, "revision": revision}).ok
    sibling_save([RULES[1]])
    with page.expect_response(rules_url) as conflict:
        button(editor, "保存规则").click()
    assert conflict.value.status == 409
    expect(button(editor, "保存规则")).to_be_disabled()
    expect(editor.get_by_label("查找文字")).to_have_value(RULES[0]["find"])
    button(editor, "读取已保存版本").click()
    expect(editor.get_by_role("listitem")).to_contain_text(RULES[1]["find"])
    button(editor, "按此版本继续编辑草稿").click()
    button(editor, "保存规则").click()
    expect(editor.get_by_role("status")).to_contain_text("规则已保存")
    assert page.request.get(sibling).json()["rules"] == [RULES[0]]

    page.route("**/reclean?dry_run=1", lambda r: r.fulfill(status=503, json={"error": "扫描中断"}), times=1)
    button(editor, "返回本书预览").click()
    expect(preview.get_by_role("status")).to_contain_text("扫描中断")
    expect(checks.last).to_be_checked()
    expect(button(preview, "确认清洗（1 章）")).to_be_disabled()
    button(preview, "重新预览本书").click()
    expect(button(preview, "确认清洗（1 章）")).to_be_enabled()
    expect(checks.last).to_be_checked()
    # Stale diff and stale confirmation both require a fresh preview.
    sibling_save(RULES[:2])
    button(preview, "查看差异").first.click()
    expect(preview.get_by_role("status")).to_contain_text("无法读取差异")
    expect(checks.last).to_be_checked()
    expect(button(preview, "确认清洗（1 章）")).to_be_disabled()
    button(preview, "重新预览本书").click()
    expect(button(preview, "确认清洗（1 章）")).to_be_enabled()
    sibling_save(RULES)
    button(preview, "确认清洗（1 章）").click()
    expect(preview.get_by_role("status")).to_contain_text("清洗未确认")
    expect(checks.last).to_be_checked()
    assert first.read_text() == second.read_text() == original
    button(preview, "重新预览本书").click()
    button(preview, "确认清洗（1 章）").click()
    expect(preview.get_by_role("status")).to_contain_text("已清洗 1 章")
    assert first.read_text() == AFTER and second.read_text() == original
