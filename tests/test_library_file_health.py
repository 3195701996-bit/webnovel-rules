import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

import pytest
from playwright.sync_api import expect

from test_cbz_import import archive, png

ROOT = "/api/library/file-health"


@pytest.fixture
def shelf(isolated_comic_library, monkeypatch):
    from server import state, manga_api
    from engine.manga import downloader

    client, root = isolated_comic_library
    for module in [state, manga_api]:
        monkeypatch.setattr(module, "MANGA_STATE_DIR", str(root / "state"))
    monkeypatch.setattr(state, "MANGA_LIBRARY_STATS_FILE", str(root / "stats.json"))
    monkeypatch.setattr(state, "_manga_lib_stats", {})
    monkeypatch.setattr(state, "_manga_stats_pending", set())
    monkeypatch.setattr(state, "_manga_lib_rev", 0)
    red, green, blue = (png(c) for c in ("red", "green", "blue"))
    raw = archive([("1.png", red), ("2.png", green), ("3.png", blue)])
    cid = client.post("/api/manga/import?filename=灯船.cbz", data=raw).json["key"]
    api = "/api/manga/local_cbz/" + cid
    (chapter,) = client.get(api).json["chapters"]
    ch = chapter["id"]
    assert client.post(
        api + "/bookmarks", json={"chapter_id": ch, "page": 3, "label": "紫灯"}
    ).status_code in (200, 201)
    assert (
        client.post(
            "/api/manga/history",
            json={
                "source": "local_cbz",
                "comic_id": cid,
                "chapter_id": ch,
                "idx": 0,
                "pos": "P2",
                "title": "灯船",
                "chapter_label": "正文",
            },
        ).status_code
        == 200
    )
    original = root / "downloads/local_cbz" / cid / "original.cbz"
    original.write_bytes(b"interrupted archive")
    library = root / "library.json"
    books = json.loads(library.read_text())
    for key, title in [("fjord", "潮汐页册"), ("bay", "封面样册"), ("cape", "无封面记录的好书")]:
        path = root / "downloads/ownerfixture" / key
        folder = path / "ch1"
        folder.mkdir(parents=True)
        (path / "_info.json").write_text(
            json.dumps(
                {"title": title, "chapters": [{"id": "ch1", "name": "第一话", "download_page_count": 3}]}
            )
        )
        for i, data in enumerate([red, green, blue]):
            if key != "fjord" or i != 1:
                (folder / f"{i:04d}.png").write_bytes(data)
        books.append({"source": "ownerfixture", "comic_id": key, "title": title, "chapters": 1, "images": 3})
    library.write_text(json.dumps(books))
    denied = root / "downloads/ownerfixture/bay"
    if os.geteuid() != 0:
        denied.chmod(0o555)
        try:
            assert state._save_cover_bytes("ownerfixture", "bay", blue) is None
        finally:
            denied.chmod(0o755)
    else:
        with patch.object(downloader, "atomic_write_image", side_effect=PermissionError()):
            assert state._save_cover_bytes("ownerfixture", "bay", blue) is None
    return client, root, cid, ch, raw, green


def first(client, source, cid):
    res = client.get(f"{ROOT}/{source}/{cid}")
    assert res.status_code == 200, res.data
    return res.json["issues"][0]


def stage(client, source, cid, issue, data):
    return client.post(f"{ROOT}/{source}/{cid}/stage?issue={issue['id']}", data=data)


def test_three_causes_preserve_bytes_and_scope(shelf):
    client, root, cid, ch, book, page = shelf
    a = first(client, "local_cbz", cid)
    m = first(client, "ownerfixture", "fjord")
    c = first(client, "ownerfixture", "bay")
    assert (a["kind"], m["kind"], m["page"], c["kind"]) == ("archive", "missing_page", 2, "cover_write")
    assert client.get(ROOT + "/ownerfixture/cape").json["issues"] == []
    original = root / "downloads/local_cbz" / cid / "original.cbz"
    assert stage(client, "local_cbz", cid, a, archive([("1.png", page)])).status_code == 400
    assert original.read_bytes() == b"interrupted archive"
    assert stage(client, "ownerfixture", "fjord", m, b"broken").status_code == 400
    for source, key, issue, data in [
        ("local_cbz", cid, a, book),
        ("ownerfixture", "fjord", m, page),
        ("ownerfixture", "bay", c, png("blue")),
    ]:
        res = stage(client, source, key, issue, data)
        assert res.status_code == 201, res.json
        assert client.post(f"{ROOT}/pending/{res.json['job']}/apply").status_code == 200
        assert not client.get(f"{ROOT}/{source}/{key}").json["issues"]
    assert original.read_bytes() == book
    assert (root / "downloads/ownerfixture/fjord/ch1/0001.png").read_bytes() == page
    assert client.get(ROOT).json["pending"] == []


def test_changed_target_and_failed_publish_are_recoverable(shelf, monkeypatch):
    from server import library_file_health as health

    client, root, cid, _, raw, _ = shelf
    original = root / "downloads/local_cbz" / cid / "original.cbz"
    a = first(client, "local_cbz", cid)
    record = stage(client, "local_cbz", cid, a, raw).json
    job = ROOT + "/pending/" + record["job"]
    with monkeypatch.context() as patcher:
        real_replace = os.replace

        def full_disk(src, dst):
            if Path(dst) == original:
                raise OSError("test disk full")
            return real_replace(src, dst)

        patcher.setattr(health.os, "replace", full_disk)
        assert client.post(job + "/apply").status_code == 503
    assert original.read_bytes() == b"interrupted archive" and client.get(ROOT).json["pending"]
    original.write_bytes(b"different version")
    assert client.post(job + "/apply").status_code == 409
    assert original.read_bytes() == b"different version"
    assert client.delete(job).status_code == 200 and not client.get(ROOT).json["pending"]


def test_chrome_shelf_upload_leave_return_and_read_original_position(shelf, reader_browser, tmp_path):
    client, root, cid, ch, raw, image = shelf
    base, tab = reader_browser
    errors = []
    tab.on("pageerror", lambda exc: errors.append(str(exc)))
    tab.add_init_script(
        "localStorage.manga_reader_settings ??= JSON.stringify({mode:'paged',prefetchPages:0})"
    )
    tab.goto(base + "/library?tab=downloaded")
    tab.get_by_role("link", name="检查漫画文件").click()
    expect(tab).to_have_title("检查漫画文件 · 书架")
    tab.get_by_role("button", name="检查整座漫画书架").click()
    expect(tab.locator("#health-status")).to_contain_text("发现 3 项问题")
    issues = tab.locator("#file-issues")
    for title, kind in [
        ("灯船", "原包损坏"),
        ("潮汐页册", "缺页 · 第一话 · 第 2 页"),
        ("封面样册", "封面缓存写入失败"),
    ]:
        expect(issues.locator("li").filter(has_text=title)).to_contain_text(kind)
    expect(issues).not_to_contain_text("无封面记录的好书")
    tab.screenshot(path=tmp_path / "desktop-issues.png")

    def choose(title, filename, data):
        p = tmp_path / filename
        p.write_bytes(data)
        with tab.expect_file_chooser() as chooser:
            issues.locator("li").filter(has_text=title).get_by_role("button", name="选择自己的副本").click()
        chooser.value.set_files(str(p))

    choose("灯船", "错版.cbz", archive([("different.png", image)]))
    expect(tab.locator("#health-status")).to_contain_text("摘要不符")
    choose("灯船", "灯船.cbz", raw)
    expect(tab.locator("#pending-files")).to_contain_text("副本已校验")
    tab.get_by_role("link", name="← 已下载书架").click()
    tab.get_by_role("link", name="检查漫画文件").click()
    expect(tab.locator("#pending-files")).to_contain_text("灯船")
    tab.get_by_role("button", name="确认替换").click()
    expect(tab.locator("#health-status")).to_contain_text("发现 2 项问题")
    choose("潮汐页册", "潮汐第2页.png", image)
    tab.get_by_role("button", name="确认替换").click()
    expect(tab.locator("#health-status")).to_contain_text("发现 1 项问题")
    assert (root / "downloads/ownerfixture/fjord/ch1/0001.png").read_bytes() == image
    choose("封面样册", "样册封面.png", png("blue"))
    expect(tab.locator("#pending-files")).to_contain_text("样册封面.png")
    tab.locator("#pending-files img").evaluate("img => img.decode()")
    tab.get_by_role("button", name="确认替换").click()
    expect(tab.locator("#health-status")).to_contain_text("发现 0 项问题")
    tab.locator("#repaired-files li").filter(has_text="灯船").get_by_role("link", name="打开作品").click()
    tab.get_by_text("继续阅读", exact=False).first.click()
    expect(tab.locator("#reader-page-label")).to_contain_text("2 / 3")
    marks = client.get("/api/manga/local_cbz/" + cid + "/bookmarks").json["items"]
    assert any(m["page"] == 3 and m["chapter_id"] == ch for m in marks)
    tab.wait_for_function("() => document.querySelector('#stage img')?.naturalWidth > 0")
    if tab.locator(".toc-btn").evaluate("b => !!b.closest('.hidden')"):
        tab.mouse.click(590, 385)
    tab.locator(".toc-btn").click()
    tab.locator("#open-page-marks").click()
    tab.locator("#manga-page-marks li").filter(has_text="紫灯").get_by_text("从这里阅读").click()
    expect(tab.locator("#reader-page-label")).to_contain_text("3 / 3")
    tab.wait_for_function(
        "() => [...document.querySelectorAll('#stage img')].some(i => i.src.includes('/img/2?') && i.naturalWidth > 0)"
    )
    tab.screenshot(path=tmp_path / "restored-bookmark.png")
    assert not errors


def test_fresh_process_recovers_on_either_side_of_atomic_replace(tmp_path):
    """Use a fresh embedded-engine process for each request, including two abrupt exits."""
    archive_path = tmp_path / "original.cbz"
    archive_path.write_bytes(archive([("1.png", png("red")), ("2.png", png("blue"))]))
    env = dict(
        os.environ,
        WR_DATA_DIR=str(tmp_path / "data"),
        WR_SOURCES_DIR=str(tmp_path / "sources"),
        WR_DISABLE_BACKGROUND="1",
        INPUT=str(archive_path),
    )
    common = """
from pathlib import Path
import hashlib, os
from app import app
from server import state, library_file_health as health
c = app.test_client()
raw = Path(os.environ['INPUT']).read_bytes()
cid = hashlib.sha256(raw).hexdigest()
base = '/api/library/file-health'
work = base + '/local_cbz/' + cid
original = Path(state.MANGA_DOWNLOADS_DIR, 'local_cbz', cid, 'original.cbz')
"""

    def boot(code, expected=0):
        result = subprocess.run(
            [sys.executable, "-c", common + code],
            env=env,
            text=True,
            capture_output=True,
            timeout=25,
            cwd=Path(__file__).resolve().parents[1],
        )
        assert result.returncode == expected, result.stdout + result.stderr

    boot(
        """
assert c.post('/api/manga/import?filename=restart.cbz',data=raw).status_code == 201
original.write_bytes(b'bad')
issue, = c.get(work).json['issues']
assert c.post(work+'/stage?issue='+issue['id'],data=raw).status_code == 201
assert original.read_bytes() == b'bad'
os._exit(41)
""",
        41,
    )
    boot(
        """
pending, = c.get(base).json['pending']
assert original.read_bytes() == b'bad'
old = health._publish
def stop_after_replace(*args):
    old(*args)
    os._exit(42)
health._publish = stop_after_replace
c.post(base+'/pending/'+pending['job']+'/apply')
""",
        42,
    )
    boot("""
pending, = c.get(base).json['pending']
assert original.read_bytes() == raw
result = c.post(base+'/pending/'+pending['job']+'/apply')
assert result.status_code == 200 and result.json['status'] == 'already_healthy'
assert c.get(base).json['pending'] == [] and c.get(work).json['issues'] == []
""")


def test_local_page_requires_matching_original_and_skips_busy_work(shelf):
    from server import manga_api

    client, root, cid, ch, raw, page = shelf
    original = root / "downloads/local_cbz" / cid / "original.cbz"
    original.write_bytes(raw)
    target = original.parent / ch / "0001.png"
    target.write_bytes(b"unreadable")
    row = first(client, "local_cbz", cid)
    assert row["kind"] == "damaged_page" and row["page"] == 2
    assert stage(client, "local_cbz", cid, row, png("red")).status_code == 400
    prepared = stage(client, "local_cbz", cid, row, page)
    assert prepared.status_code == 201, prepared.json
    job = ROOT + "/pending/" + prepared.json["job"]
    repeated = stage(client, "local_cbz", cid, row, page)
    assert repeated.status_code == 200 and repeated.json["job"] == prepared.json["job"]
    assert client.get(job + "/image").data == page
    with manga_api._manga_dl.reserve_work_media_delete("local_cbz:" + cid) as lease:
        assert lease and client.post(job + "/apply").status_code == 409
    assert target.read_bytes() == b"unreadable"
    assert client.post(job + "/apply").status_code == 200
    assert target.read_bytes() == page
    urls = client.get(f"/api/manga/local_cbz/{cid}/chapter/{ch}/urls?catalog=local").json["images"]
    assert "repair=" in urls[1]["url"] and client.get(urls[1]["url"]).data == page


def test_original_personal_cbr_recreates_identical_reading_copy(shelf):
    from test_cbr_import import FIXTURE

    client, root, _, _, _, _ = shelf
    raw = FIXTURE.read_bytes()
    key = client.post("/api/manga/import?filename=harbor.cbr", data=raw).json["key"]
    original = root / "downloads/local_cbz" / key / "original.cbz"
    old = original.read_bytes()
    original.write_bytes(b"bad")
    a = first(client, "local_cbz", key)
    url = f"{ROOT}/local_cbz/{key}/stage?issue={a['id']}&filename=harbor.cbr"
    res = client.post(url, data=raw)
    assert res.status_code == 201, res.json
    assert client.post(f"{ROOT}/pending/{res.json['job']}/apply").status_code == 200
    assert original.read_bytes() == old


def test_cover_write_failure_still_reported_when_diagnostic_disk_is_full(shelf, monkeypatch):
    from server import manga_file_receipts as receipts

    client, _, _, _, _, _ = shelf
    with monkeypatch.context() as patcher:

        def disk_full(*args):
            raise OSError("test full")

        patcher.setattr(receipts, "atomic_write", disk_full)
        receipts.cover_result("ownerfixture", "cape", ".png")
    assert first(client, "ownerfixture", "cape")["kind"] == "cover_write"
    receipts.cover_result("ownerfixture", "cape", None)
    assert not client.get(ROOT + "/ownerfixture/cape").json["issues"]
