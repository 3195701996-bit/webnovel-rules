from collections import OrderedDict
import errno
import json
import time
from threading import Event

import pytest
from playwright.sync_api import expect

from server import auto_backups, background_operations, backup_restore, manga_api, state
from test_auto_backups import change_library, library as library, verify_library
from test_book_transfer import libraries as libraries


@pytest.fixture(autouse=True)
def independent_status(monkeypatch):
    monkeypatch.setattr(background_operations, "_restores", OrderedDict())
    book_state = {"running": False, "batch_id": "", "results": [], "total": 0}
    for module in (state, manga_api):
        monkeypatch.setattr(module, "_manga_check_state", book_state)
    monkeypatch.setattr(state, "_manga_check_current", {})
    monkeypatch.setattr(manga_api, "_manga_favorites_check_state", dict(
        manga_api._manga_favorites_check_state, started_at=0, running=False))
    monkeypatch.setattr(manga_api, "_manga_favorites_check_generation", 0)


def test_web_parallel_checks_and_restore_across_navigation(library, reader_browser, monkeypatch, tmp_path):
    client, data, _, group, progress = library
    base, page = reader_browser
    ident = client.post("/api/backups").json["last_success"]["id"]
    change_library(client, group, progress)
    books = [{"source": "chart", "comic_id": str(i), "title": title, "status": "done"}
             for i, title in enumerate(["海峡", "潮汐", "港口"])]
    (data / "manga").mkdir(exist_ok=True)
    (data / "manga/_library.json").write_text(json.dumps(books))
    release_books, release_file, entered_file = Event(), Event(), Event()

    def catalog(src, cid, force_refresh):
        if cid == "0":
            return {"error": "合成目录不可用"}
        assert release_books.wait(40)
        return {"ok": True, "missing": []}

    write = backup_restore.replace_target
    writes = []

    def write_file(new, target):
        if len(writes) == 1:
            entered_file.set()
            assert release_file.wait(40)
        write(new, target)
        writes.append(target)

    monkeypatch.setattr(state, "_manga_check_one", catalog)
    monkeypatch.setattr(backup_restore, "replace_target", write_file)
    try:
        assert client.post("/api/manga/library/check-updates").json["total"] == 3
        page.goto(base + "/settings/backups")
        page.get_by_label("选择恢复点").select_option(ident)
        page.get_by_role("button", name="恢复所选备份").click()
        page.get_by_role("button", name="确认恢复这个版本").click()
        assert entered_file.wait(6)
        assert client.get("/api/shelves").status_code == 503
        page.goto(base + "/tasks_page")
        panel = page.locator("#background-operations")
        expect(panel).to_contain_text("进行中 2 项")
        expect(panel).to_contain_text("已处理 1 / 3 个文件")
        expect(panel).to_contain_text("已处理 1 / 3 部 · 1 部失败", timeout=12000)
        expect(panel).to_contain_text("潮汐")
        expect(panel).to_contain_text("港口")
        page.goto("about:blank")
        page.go_back()
        expect(panel).to_contain_text("已处理 1 / 3 个文件")
        expect(panel).to_contain_text("潮汐")
        panel.screenshot(path=tmp_path / "parallel.png")
    finally:
        release_books.set()
        release_file.set()
    expect(panel).to_contain_text("漫画书库刷新 · 有失败", timeout=12000)
    expect(panel).to_contain_text("已处理 3 / 3 部 · 1 部失败")
    expect(panel).to_contain_text("备份恢复 · 已完成")
    expect(panel).to_contain_text("已处理 3 / 3 个文件")
    verify_library(client, group, progress, True)
    page.reload()
    expect(panel).to_contain_text("进行中 0 项")
    panel.screenshot(path=tmp_path / "finished.png")


def test_restore_unknown_total_and_rollback(library, monkeypatch):
    client, _, _, group, progress = library
    ident = client.post("/api/backups").json["last_success"]["id"]
    change_library(client, group, progress)
    revision = client.get(f"/api/backups/{ident}/preview").json["revision"]
    observed = []
    original = auto_backups.archive.unpack

    def validate(raw):
        row = client.get("/api/background-operations").json["operations"][-1]
        observed.append((row["state"], row["total"], row["step"]))
        return original(raw)

    def disk_full(new, target):
        raise OSError(errno.ENOSPC, "synthetic")

    monkeypatch.setattr(auto_backups.archive, "unpack", validate)
    monkeypatch.setattr(backup_restore, "replace_target", disk_full)
    assert client.post(f"/api/backups/{ident}/restore", json={"confirm": ident, "revision": revision}).status_code >= 400
    assert observed == [("running", None, "正在校验恢复点")]
    row = client.get("/api/background-operations").json["operations"][-1]
    assert row["state"] == "failed" and row["total"] is None
    assert "回滚" in row["step"] and "空间不足" in row["step"]
    verify_library(client, group, progress, False)


def test_empty_and_unreadable_shelf(library):
    client, data, *_ = library
    assert client.post("/api/manga/library/check-updates").json["total"] == 0
    ready = client.get("/api/background-operations").json["operations"][0]
    assert (ready["state"], ready["done"], ready["total"]) == ("completed", 0, 0)
    (data / "manga").mkdir(exist_ok=True)
    (data / "manga/_library.json").write_text("{")
    assert client.post("/api/manga/library/check-updates").status_code == 500
    failed = client.get("/api/background-operations").json["operations"][0]
    assert failed["state"] == "failed" and failed["total"] is None and failed["id"] != ready["id"]


def test_favorite_check_tracks_current_book(library, monkeypatch):
    client, data, *_ = library
    fav = data / "manga/_favorites.json"
    fav.parent.mkdir(exist_ok=True)
    fav.write_text(json.dumps({"chart:west": {"title": "西岸潮差"}, "chart:east": {"title": "东岸潮差"}}))
    entered, release = Event(), Event()

    def catalog(src, cid, force_refresh):
        if cid == "east":
            entered.set()
            assert release.wait(8)
            return {"ok": False, "error": "合成目录缺失"}
        return {"ok": True, "all_chapters": [{"id": "1"}], "latest": "第一话", "latest_chapter_id": "1"}

    monkeypatch.setattr(manga_api, "_manga_check_one", catalog)
    assert client.post("/api/manga/favorites/check-updates").json["started"] == 2
    try:
        assert entered.wait(4)
        row = client.get("/api/background-operations").json["operations"][0]
        assert (row["state"], row["done"], row["total"], row["current"]) == ("running", 1, 2, ["东岸潮差"])
    finally:
        release.set()
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        row = client.get("/api/background-operations").json["operations"][0]
        if row["state"] != "running":
            break
        time.sleep(.02)
    assert (row["state"], row["done"], row["failed"], row["current"]) == ("failed", 2, 1, [])
