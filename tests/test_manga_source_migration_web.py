"""Real Chrome migrates between ordinary cached online source catalogs."""

import os
from pathlib import Path

import pytest
import test_manga_source_migration as service
from manga_detail_web_actions import open_manga_tools
from test_cbz_import import png

migration_library = service.migration_library
libraries = service.libraries
expect = pytest.importorskip("playwright.sync_api").expect


def open_dialog(base, page):
    page.set_default_timeout(6000)
    page.goto(base + "/manga_detail?source=mangadex&id=estuary")
    expect(page.locator("#title")).to_have_text("河口图册（新源）")
    open_manga_tools(page)
    expect(page.locator("#recover-position-open")).to_be_hidden()
    page.get_by_role("button", name="从其他来源迁入阅读记录", exact=True).press("Enter")
    dialog = page.get_by_role("dialog", name="从其他来源迁入阅读记录", exact=True)
    entry = dialog.locator("article").filter(has_text="baozi")
    entry.get_by_role("button", name="选择原作").press("Enter")
    expect(dialog.locator("[data-editions]")).to_contain_text("baozi / estuary")
    return dialog


def apply_reply(page):
    return page.expect_response(lambda r: r.url.endswith(service.API + "apply"))


def choose(dialog, chapter, target):
    group = dialog.get_by_role("group", name=chapter, exact=True)
    group.get_by_role("combobox", name="目标话", exact=True).select_option(target)
    return group


def test_online_target_without_downloads_review_subset_and_open_confirmed_page(
    migration_library, reader_browser
):
    client, root, path, fav = migration_library
    base, page = reader_browser
    page.set_viewport_size({"width": 360, "height": 820})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    service.read(client, service.TARGET, "n5", "第5话 返航", 1, 7)
    old = service.stored()["baozi:estuary"]
    favorite = fav.read_bytes()
    # The provider's previously obtained image index proves P3. Transient reader
    # images allow actual offline rendering, without any downloaded library copy.
    from server import state

    state._chapter_images_disk_save("mangadex", "estuary", "n3", ["https://pages.invalid/p"] * 3)
    dialog = open_dialog(base, page)
    expect(dialog.get_by_role("button", name="核对所选记录")).to_be_disabled()
    expect(dialog.get_by_role("group", name="路线附图")).to_contain_text("没有可核对的目标话")
    one = choose(dialog, "第1话 海堤", "n1")
    one.get_by_label("迁入这条已读记录").check()
    field = dialog.get_by_label("查找原话")
    field.fill("潮位")
    field.press("Enter")
    current = choose(dialog, "第03話 潮位 · 原续读话", "n3")
    expect(current.locator("option:checked").first).to_contain_text("同号异名")
    assert current.locator("select").first.locator("option").count() == 3
    current.get_by_label("续读位置").select_option("previous")
    dialog.get_by_role("button", name="核对所选记录").press("Enter")
    expect(dialog.locator("li")).to_have_count(2)
    expect(dialog.locator("li").filter(has_text="河口")).to_contain_text("续读原页码")
    assert set(service.stored()["mangadex:estuary"]["read_chapter_ids"]) == {"n5"}
    dialog.get_by_role("button", name="返回选择").click()
    expect(dialog.get_by_label("续读位置")).to_have_value("previous")
    dialog.get_by_role("button", name="核对所选记录").press("Enter")
    assert dialog.evaluate("e=>e.scrollWidth<=e.clientWidth && e.offsetWidth<=innerWidth")
    if directory := os.environ.get("WR_MIGRATION_EVIDENCE"):
        page.screenshot(path=str(Path(directory) / "review.png"))
    with apply_reply(page) as applied:
        dialog.get_by_role("button", name="确认迁入").press("Enter")
    assert applied.value.ok, applied.value.text()
    body = applied.value.request.post_data_json
    assert body["selected"] == [service.select("a", "n1")]
    assert body["cursor"] == dict(service.select("c", "n3"), position="previous")
    expect(dialog.get_by_role("status")).to_contain_text("续读位置已更新")
    new = service.stored()["mangadex:estuary"]
    assert set(new["read_chapter_ids"]) == {"n1", "n5"}
    assert new["chapter_id"] == "n3" and new["pos"].endswith("P3")
    assert service.stored()["baozi:estuary"] == old and fav.read_bytes() == favorite
    assert not (root / "manga/downloads/mangadex/estuary").exists()
    dialog.get_by_role("button", name="关闭", exact=True).press("Enter")
    page.get_by_role("dialog", name="更多操作").get_by_role("button", name="关闭").click()
    expect(page.locator("#chapters .chap-item.read")).to_have_count(2)
    cache = path.parent / "n3"
    cache.mkdir()
    for i in range(3):
        (cache / f"{i:04}.png").write_bytes(png(("#123456", "#31546b", "#aa3322")[i]))
    page.locator("#continue-btn").click()
    page.wait_for_url("**/manga_reader?**")
    expect(page.locator("#reader-chapter-label")).to_have_text("第3话 河口")
    expect(page.locator("#reader-page-label")).to_contain_text("3 / 3")
    page.wait_for_function(
        "[...document.querySelectorAll('#stage img')].some(i=>i.naturalWidth && i.src.includes('/n3/img/2'))"
    )
    assert not errors


def test_stale_changes_require_new_choices_and_preserve_another_clients_cursor(
    migration_library, reader_browser
):
    client, _, _, _ = migration_library
    base, page = reader_browser
    dialog = open_dialog(base, page)
    group = choose(dialog, "第03話 潮位 · 原续读话", "other3")
    expect(group.get_by_role("option", name="迁到原页码")).to_have_js_property("disabled", True)
    group.get_by_label("迁入这条已读记录").check()
    dialog.get_by_role("button", name="核对所选记录").click()
    service.read(client, service.TARGET, "n2", "第2话", 2, 2)
    before = service.stored()
    with apply_reply(page) as reply:
        dialog.get_by_role("button", name="确认迁入").click()
    assert reply.value.status == 409 and service.stored() == before
    dialog.get_by_role("button", name="重新读取").press("Enter")
    expect(dialog.get_by_role("button", name="核对所选记录")).to_be_disabled()
    expect(dialog.locator("[data-editions]")).to_contain_text("第2话")
    choose(dialog, "第03話 潮位 · 原续读话", "other3").get_by_label("迁入这条已读记录").check()
    dialog.get_by_role("button", name="核对所选记录").click()
    with apply_reply(page) as done:
        dialog.get_by_role("button", name="确认迁入").click()
    assert done.value.ok
    new = service.stored()["mangadex:estuary"]
    assert new["pos"] == "第2话 P2" and set(new["read_chapter_ids"]) == {"n2", "other3"}


def test_first_read_set_without_cursor_and_choices_across_pages(migration_library, reader_browser):
    import json

    from server import manga_api

    _client, _, _, _ = migration_library
    base, page = reader_browser
    records = service.stored()
    old = records["baozi:estuary"]
    old["read_chapter_ids"] += [f"reading-{i}" for i in range(36)]
    old["read_chapters"] += [{"id": f"reading-{i}", "label": f"没有对应的附录 {i}"} for i in range(36)]
    old["read_chapter_ids"].append("last")
    old["read_chapters"].append({"id": "last", "label": "第2话"})
    Path(manga_api.MANGA_HISTORY_FILE).write_text(json.dumps(records))
    dialog = open_dialog(base, page)
    choose(dialog, "第1话 海堤", "n1").get_by_label("迁入这条已读记录").check()
    dialog.get_by_role("button", name="下一页").press("Enter")
    choose(dialog, "第2话", "n2").get_by_label("迁入这条已读记录").check()
    dialog.get_by_role("button", name="核对所选记录").click()
    expect(dialog.locator("li")).to_have_count(2)
    dialog.get_by_role("button", name="关闭", exact=True).click()
    assert service.stored() == records
    page.locator("#source-migration-open").click()
    dialog.get_by_role("button", name="选择原作").click()
    choose(dialog, "第1话 海堤", "n1").get_by_label("迁入这条已读记录").check()
    dialog.get_by_role("button", name="核对所选记录").click()
    with apply_reply(page) as done:
        dialog.get_by_role("button", name="确认迁入").click()
    assert done.value.ok
    dialog.get_by_role("button", name="关闭", exact=True).click()
    page.get_by_role("dialog", name="更多操作").get_by_role("button", name="关闭").click()
    expect(page.locator("#continue-btn")).to_have_text("从头开始")
    expect(page.locator("#history-tip")).to_be_hidden()
    expect(page.locator("#chapters .chap-item.read")).to_have_count(1)
    new = service.stored()["mangadex:estuary"]
    assert new["read_chapter_ids"] == ["n1"] and "idx" not in new and "chapter_id" not in new


def test_local_shelf_with_only_a_same_name_sibling_waits_for_confirmed_id(migration_library, reader_browser):
    import json

    client, root, path, _ = migration_library
    catalog = json.loads(path.read_bytes())
    chapters = catalog["data"]["chapters"]
    for chapter in chapters:
        if chapter["id"] == "other3":
            chapter["name"] = "第3话 河口"
    path.write_text(json.dumps(catalog))
    review = service.post(client, "preview").json
    chosen = service.select("c", "n3")
    assert service.post(client, "apply", revision=review["revision"], selected=[chosen],
                        cursor={**chosen, "position": "start"}).status_code == 200
    directory = root / "manga/downloads/mangadex/estuary"
    sibling = directory / "other3"
    sibling.mkdir(parents=True)
    (directory / "_info.json").write_text(json.dumps(catalog["data"]))
    (sibling / "0000.png").write_bytes(png("green"))
    before = service.stored()
    base, page = reader_browser
    page.goto(base + "/manga_detail?source=mangadex&id=estuary&catalog=local")
    expect(page.locator("#continue-btn")).to_have_text("续读话不在当前目录")
    expect(page.locator("#continue-btn")).to_be_disabled()
    expect(page.locator("#history-pos")).to_contain_text("已确认的续读话不在当前目录")
    expect(page.locator("#chapters .chap-item.read")).to_have_count(0)
    wanted = directory / "n3"
    wanted.mkdir()
    (wanted / "0000.png").write_bytes(png("blue"))
    page.reload()
    expect(page.locator("#continue-btn")).to_have_text("继续阅读")
    expect(page.locator("#chapters .chap-item.read")).to_have_count(1)
    assert service.stored() == before
    page.locator("#continue-btn").click()
    page.wait_for_url("**/manga_reader?**")
    page.wait_for_function("[...document.querySelectorAll('#stage img')].some(i=>i.naturalWidth && i.src.includes('/n3/img/0'))")
