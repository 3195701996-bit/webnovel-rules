import pytest
from playwright.sync_api import expect

from test_auto_backups import change_library, disk_full, library as library, verify_library
from test_book_transfer import libraries as libraries


@pytest.mark.parametrize("width", [390, 1280])
def test_setting_to_failed_backup_cancel_and_restore(library, reader_browser, monkeypatch, tmp_path, width):
    client, _, sources, group, progress = library
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 850})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="自动备份与恢复").click()
    expect(page.get_by_role("heading", level=1)).to_have_text("自动备份与恢复")
    page.get_by_label("启用自动备份").check()
    page.get_by_label("每天").fill("16:20")
    page.get_by_label("保留份数").fill("2")
    page.get_by_role("button", name="保存计划").click()
    expect(page.get_by_role("status")).to_have_text("计划已保存")
    page.reload()
    expect(page.get_by_label("每天")).to_have_value("16:20")
    page.get_by_role("button", name="立即备份").click()
    expect(page.get_by_role("status")).to_have_text("备份已保存")
    point = client.get("/api/backups").json["last_success"]
    change_library(client, group, progress)
    with monkeypatch.context() as patch:
        disk_full(patch, sources)
        page.get_by_role("button", name="立即备份").click()
        expect(page.locator("#failure")).to_contain_text("空间不足")
    expect(page.locator("#success")).to_contain_text("书架分组")
    page.reload()
    expect(page.get_by_role("button", name="恢复所选备份")).to_be_disabled()
    page.get_by_label("选择恢复点").select_option(point["id"])
    expect(page.locator("#inventory")).to_contain_text("小说进度")
    with page.expect_download() as download:
        page.get_by_role("link", name="下载备份 ZIP").click()
    assert download.value.path().read_bytes() == client.get(f"/api/backups/{point['id']}/file").data
    page.get_by_role("button", name="恢复所选备份").click()
    page.get_by_role("button", name="取消").click()
    verify_library(client, group, progress, False)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path/f"records-{width}.png", full_page=True)
    page.get_by_role("button", name="恢复所选备份").click()
    expect(page.get_by_role("dialog")).to_contain_text(point["id"][:8])
    page.get_by_role("button", name="确认恢复这个版本").click()
    expect(page.get_by_role("status")).to_have_text("已恢复 3 个文件")
    verify_library(client, group, progress, True)
    assert not errors, errors


def test_live_backup_records_preserve_unsaved_settings(library, reader_browser):
    client, *_ = library
    base, page = reader_browser
    page.clock.install()
    page.goto(base + "/settings/backups")
    expect(page.locator("#success")).to_contain_text("暂无")
    page.get_by_label("保留份数").fill("19")
    assert client.post("/api/backups").status_code == 201
    with page.expect_response(lambda r: r.url.endswith("/api/backups") and r.request.method == "GET"):
        page.clock.fast_forward(16000)
    expect(page.locator("#success")).to_contain_text("小说进度")
    expect(page.get_by_label("保留份数")).to_have_value("19")
    assert client.get("/api/backups").json["config"]["keep"] == 7
