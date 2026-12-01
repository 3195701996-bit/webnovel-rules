"""Restore a position between genuine library editions from their rendered details."""

import json
import os
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import test_book_transfer
from manga_detail_web_actions import open_manga_tools
from novel_detail_web_actions import open_novel_tools
from test_cbz_import import archive
from test_cbz_spreads_web import chart, settings_choice

expect = pytest.importorskip("playwright.sync_api").expect
libraries = test_book_transfer.libraries
TITLE = "潮汐观测札记"
API = "/api/reading-position/"


@pytest.fixture
def library(libraries, reader_browser):
    client, use = libraries
    root = use("position")
    base, page = reader_browser
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(7000)
    yield client, root, base, page
    assert not errors
    assert not page.locator("vite-error-overlay, nextjs-portal").count()


def upload(base, page, kind, revised, extra_chapters=0):
    if kind == "novel":
        names = ["第一章 出发", "第二章 测深", "第三章 航标", "第四章 返航"]
        if revised:
            names.insert(0, "第零章 前言")
        names.extend(f"第{n}章 潮表{n}" for n in range(5, 5 + extra_chapters))
        lines = []
        for name in names:
            lines.append(name)
            lines.extend(f"{p}号记录，{'修订' if revised else '初版'}的{name}观测正文。" for p in range(120))
        raw, ext, mime = "\n".join(lines).encode(), "txt", "text/plain"
    else:
        names = ["01 出发", "02 测深", "03 航标", "04 返航"]
        if revised:
            names.insert(0, "00 前言")
        raw = archive(
            [
                (f"{name}/{p}.png", chart(p + int(revised)))
                for name in names
                for p in range(1, 2 if name == "00 前言" else 5)
            ]
        )
        ext, mime = "cbz", "application/vnd.comicbook+zip"
    page.goto(base + "/library?tab=downloaded")
    with page.expect_response(lambda r: "/import?filename=" in r.url) as imported:
        page.get_by_label("导入 TXT、EPUB 或 CBZ").set_input_files(
            {"name": f"{TITLE}.{ext}", "mimeType": mime, "buffer": raw}
        )
    assert imported.value.status == 201, imported.value.text()
    key = imported.value.json()["key"]
    page.get_by_role("link", name="打开作品", exact=True).click()
    expect(page.locator("#title")).to_have_text(TITLE)
    work = {"kind": kind, "key": key}
    if kind == "manga":
        work["source"] = "local_cbz"
    return work, page.url


def read_chapter(page, work, name, advance=False):
    marker = "/api/manga/history" if work["kind"] == "manga" else f"/api/books/{work['key']}/progress"

    def writes(response):
        return response.request.method == "POST" and response.url.endswith(marker)

    with page.expect_response(writes) as saved:
        page.locator(".chap-item").filter(has_text=name).click()
    assert saved.value.ok
    if work["kind"] == "novel":
        expect(page.locator("#toolbar-chapter")).to_contain_text(name)
        if advance:
            with page.expect_response(lambda r: writes(r) and r.request.post_data_json["pct"] > 0):
                page.mouse.wheel(0, 1400)
    else:
        page.wait_for_function("[...document.querySelectorAll('#stage img')].some(i => i.naturalWidth > 0)")
        if advance:
            settings_choice(page, "单页")
            with page.expect_response(lambda r: writes(r) and r.request.post_data_json["pos"].endswith("P2")):
                page.locator("#reader-next-page").click()
            expect(page.locator("#reader-page-label")).to_contain_text("2 / 4")


def record(client, work):
    if work["kind"] == "novel":
        return client.get(f"/api/books/{work['key']}/progress").json
    return client.get(
        "/api/manga/history", query_string={"source": work["source"], "comic_id": work["key"]}
    ).json["history"][0]


def open_recovery(page, kind):
    (open_novel_tools if kind == "novel" else open_manga_tools)(page)
    page.get_by_role("button", name="找回其他版本的阅读位置", exact=True).press("Enter")
    dialog = page.get_by_role("dialog", name="找回其他版本的阅读位置")
    expect(dialog).to_be_visible()
    return dialog


def button(scope, label):
    return scope.get_by_role("button", name=label, exact=True)


def api_response(page, action):
    return page.expect_response(lambda r: urlsplit(r.url).path == API + action)


@pytest.mark.parametrize("kind,width", [("novel", 1100), ("manga", 360)])
def test_import_read_move_old_file_restore_and_resume(library, kind, width):
    client, root, base, page = library
    console = []
    page.on("console", lambda m: console.append(m.text) if m.type in ("warning", "error") else None)
    page.set_viewport_size({"width": width, "height": 820})
    old, _ = upload(base, page, kind, False)
    read_chapter(page, old, "航标", advance=True)
    target, detail = upload(base, page, kind, True)
    assert target != old
    read_chapter(page, target, "前言")
    page.goto(detail)
    old_pos = record(client, old)
    current = record(client, target)
    if kind == "novel":
        assert old_pos["pct"] > 0 and old_pos["idx"] == 3 and current["idx"] == 1
        directory = root / "books" / old["key"]
    else:
        assert old_pos["pos"].endswith("P2") and old_pos["idx"] == 2 and current["idx"] == 0
        directory = root / "manga/downloads/local_cbz" / old["key"]
    directory.rename(root / "removed-edition")
    applies = []
    page.on("request", lambda r: applies.append(r.post_data_json) if r.url.endswith(API + "apply") else None)
    with api_response(page, "history") as history:
        dialog = open_recovery(page, kind)
    assert history.value.ok, history.value.text()
    assert history.value.request.post_data_json["work"] == target
    old_row = dialog.locator("article").filter(has_text=old["key"])
    expect(old_row).to_contain_text("航标")
    with api_response(page, "preview") as preview:
        button(old_row, "选择此旧版本").press("Enter")
    data = preview.value.json()
    assert preview.value.ok and data["old"]["work"]["key"] == old["key"]
    assert data["current"]["work"]["key"] == target["key"]
    expect(dialog.locator("[data-old]")).to_contain_text("航标")
    expect(dialog.locator("[data-current]")).to_contain_text("前言")
    expected = next(c for c in data["chapters"] if "航标" in c["name"])
    assert expected["index"] == 4
    if kind == "manga":
        button(dialog.locator("article").filter(has_text="前言"), "选择此章").click()
        expect(dialog.get_by_label("旧章内位置")).to_be_disabled()
        expect(dialog.locator("[data-unavailable]")).to_be_visible()
        button(dialog, "重选目标章节").press("Enter")
    row = dialog.locator("article").filter(has_text=expected["name"])
    button(row, "选择此章").click()
    expect(button(dialog, "确认使用此位置")).to_be_disabled()
    # Closing after both selections still leaves the edition and its read history intact.
    dialog.get_by_label("所选章开头").check()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    assert not applies and record(client, target) == current

    button(page, "找回其他版本的阅读位置").press("Enter")
    button(dialog.locator("article").filter(has_text=old["key"]), "选择此旧版本").click()
    button(dialog.locator("article").filter(has_text=expected["name"]), "选择此章").click()
    old_position = dialog.get_by_label("旧章内位置")
    assert expected["can_keep_position"] is True
    old_position.check()
    assert not applies
    if evidence := os.environ.get("WR_POSITION_EVIDENCE"):
        page.screenshot(path=str(Path(evidence) / f"{kind}-confirm.png"))
    assert dialog.evaluate("e=>e.scrollWidth<=e.clientWidth && e.offsetWidth<=innerWidth")
    with api_response(page, "apply") as reply:
        button(dialog, "确认使用此位置").press("Enter")
    assert reply.value.ok, reply.value.text()
    assert applies == [
        {
            "work": target,
            "previous": data["old"]["work"],
            "revision": data["revision"],
            "chapter_id": expected["id"],
            "position": "previous",
        }
    ]
    expect(dialog.get_by_role("status")).to_contain_text(expected["name"])
    after = record(client, target)
    if kind == "novel":
        assert after["idx"] == 4 and after["pct"] == old_pos["pct"]
    else:
        assert after["chapter_id"] == expected["id"]
        assert after["pos"].endswith("P2")
        assert set(after["read_chapter_ids"]) == set(current["read_chapter_ids"])
    button(dialog, "关闭").press("Enter")
    if kind == "manga":
        page.get_by_role("dialog", name="更多操作").get_by_role("button", name="关闭", exact=True).click()
    page.locator("#read-btn" if kind == "novel" else "#continue-btn").click()
    if kind == "novel":
        expect(page.locator("#toolbar-chapter")).to_contain_text(expected["name"])
        page.wait_for_function("window.scrollY > innerHeight / 2")
        expect(
            page.get_by_text(f"0号记录，修订的{expected['name']}观测正文。", exact=True).first
        ).to_be_attached()
    else:
        expect(page.locator("#reader-chapter-label")).to_contain_text(expected["name"])
        page.wait_for_function(
            "id=>[...document.querySelectorAll('#stage img')].some(i=>i.src.includes(id)&&i.naturalWidth)",
            arg=expected["id"],
        )
        expect(page.locator("#reader-page-label")).to_contain_text("2 / 4")
    assert not console


def test_search_both_paginated_lists_and_choose_out_of_page_suggestion(library):
    client, root, base, page = library
    page.set_viewport_size({"width": 320, "height": 740})
    work, _ = upload(base, page, "novel", True, extra_chapters=18)
    chapter = "第22章 潮表22"
    # Simulate old installations with records but no remaining source folders.
    history = {
        f"旧版本 Δ + {n}": {"book_title": TITLE, "idx": 1, "name": chapter, "ts": 1700001000 - n}
        for n in range(21)
    }
    (root / "book_progress.json").write_text(json.dumps(history))
    calls = []
    page.on(
        "request", lambda r: calls.append((urlsplit(r.url).path, r.post_data_json)) if API in r.url else None
    )
    page.route("**" + API + "history", lambda r: r.abort(), times=1)
    dialog = open_recovery(page, "novel")
    button(dialog, "重新读取").press("Enter")
    field = dialog.get_by_label("查找旧版本")
    field.fill("空查询")
    field.press("Enter")
    expect(dialog.locator("[data-count]")).to_have_text("没有符合条件的旧阅读记录。")
    field.fill(TITLE)
    field.press("Enter")
    expect(dialog.locator("article")).to_have_count(20)
    button(dialog, "下一页").press("Enter")
    expect(dialog.locator("article")).to_have_count(1)
    button(dialog, "上一页").press("Enter")
    expect(dialog.locator("article")).to_have_count(20)
    button(dialog, "下一页").press("Enter")
    expect(dialog.locator("article")).to_have_count(1)
    dialog.locator("article summary").press("Enter")
    expect(dialog.locator("article details")).to_contain_text("旧版本 Δ + 20")
    button(dialog, "选择此旧版本").press("Enter")
    expect(dialog.locator("[data-current]")).to_have_text("尚无阅读位置")
    suggested = dialog.locator("article").filter(has_text="建议章节")
    expect(suggested).to_contain_text(chapter)
    expect(dialog.locator("[data-confirm]")).to_be_hidden()
    button(dialog, "下一页").press("Enter")
    expect(dialog.locator("[data-count]")).to_contain_text("21–23")
    field = dialog.get_by_label("查找章节")
    field.fill("潮表22")
    field.press("Enter")
    expect(dialog.locator("[data-count]")).to_contain_text("共 1 章")
    button(dialog, "选择此章").press("Enter")
    expect(dialog.get_by_label("旧章内位置")).to_be_disabled()
    expect(button(dialog, "确认使用此位置")).to_be_disabled()
    assert work["key"] not in json.loads((root / "book_progress.json").read_text())
    dialog.get_by_label("所选章开头").check()
    assert not [r for r in calls if r[0] == API + "apply"]
    with api_response(page, "apply") as response:
        button(dialog, "确认使用此位置").press("Enter")
    assert response.value.ok and response.value.json()["index"] == 23
    assert response.value.request.post_data_json["previous"]["key"] == "旧版本 Δ + 20"
    assert record(client, work)["name"] == chapter
    assert any(
        path == API + "history" and data["offset"] == 20 and data["query"] == TITLE for path, data in calls
    )
    assert any(
        path == API + "preview" and data["offset"] == 0 and data["query"] == "潮表22" for path, data in calls
    )


def test_cloud_details_never_offer_position_recovery(library):
    _, _, base, page = library
    calls = []
    page.on("request", lambda r: calls.append(r.url) if API in r.url else None)
    page.route("**/api/search-detail", lambda r: r.fulfill(json={"name": TITLE, "ok": True, "chapters": []}))
    page.route("**/api/search-toc", lambda r: r.fulfill(json={"ok": True, "chapters": []}))
    page.goto(
        base
        + "/novel_detail?source_uid=survey&book_url=https%3A%2F%2Fsurvey.invalid%2Ffield&name=潮汐观测札记"
    )
    open_novel_tools(page)
    expect(page.locator("#recover-position-open")).to_be_hidden()
    page.route(
        "**/api/manga/copymanga/remote",
        lambda r: r.fulfill(json={"title": TITLE, "id": "remote", "chapters": [], "downloaded": []}),
    )
    page.goto(base + "/manga_detail?source=copymanga&id=remote")
    open_manga_tools(page)
    expect(page.locator("#recover-position-open")).to_be_hidden()
    assert not calls


def test_another_reader_changes_target_before_confirm(library):
    client, _, base, page = library
    old, _ = upload(base, page, "novel", False)
    read_chapter(page, old, "航标", advance=True)
    target, detail = upload(base, page, "novel", True)
    dialog = open_recovery(page, "novel")
    button(dialog.locator("article").filter(has_text=old["key"]), "选择此旧版本").click()
    expect(dialog.locator("[data-current]")).to_have_text("尚无阅读位置")
    final_chapter = dialog.locator("article").filter(has_text="返航")
    button(final_chapter, "选择此章").click()
    dialog.get_by_label("所选章开头").check()

    with page.context.browser.new_page() as other:
        other.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
        other.goto(detail)
        read_chapter(other, target, "测深", advance=True)
        other.goto(detail)
    latest = record(client, target)
    assert latest["idx"] == 3 and latest["pct"] > 0
    with api_response(page, "apply") as conflict:
        button(dialog, "确认使用此位置").press("Enter")
    assert conflict.value.status == 409
    assert record(client, target) == latest
    button(dialog, "重新读取").press("Enter")
    expect(dialog.locator("[data-current]")).to_contain_text("测深")
    expect(dialog.locator("[data-confirm]")).to_be_hidden()
    button(final_chapter, "选择此章").click()
    expect(button(dialog, "确认使用此位置")).to_be_disabled()
    dialog.get_by_label("所选章开头").check()
    with api_response(page, "apply") as applied:
        button(dialog, "确认使用此位置").press("Enter")
    assert applied.value.ok
    assert applied.value.request.post_data_json["position"] == "start"
    new = record(client, target)
    assert new["idx"] == 5 and new["pct"] == 0 and "返航" in new["name"]
