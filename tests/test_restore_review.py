import hashlib
import json
import os
import subprocess
import sys
import sqlite3

from playwright.sync_api import expect

from test_annotation_archives import create, put
from test_auto_backups import change_library, library as library, verify_library
from test_book_transfer import libraries as libraries


def snapshot(*roots):
    return {(i, str(p.relative_to(root))): hashlib.sha256(p.read_bytes()).hexdigest()
            for i, root in enumerate(roots) for p in root.rglob("*") if p.is_file()}


def test_review_trial_cancel_stale_and_confirm(library, reader_browser, tmp_path, monkeypatch):
    from engine import restore_review
    client, data, sources, group, progress = library
    _, api, mark, _ = create(client)
    ident = client.post("/api/backups").json["last_success"]["id"]
    change_library(client, group, progress)
    newer = put(client, api + "/" + mark["id"], dict(revision=mark["revision"], color="rose", note="今天的勘误"))
    (sources / "chart.json").unlink()
    (sources / "later.json").write_text('{"bookSourceName":"后加书源"}')
    before = snapshot(data, sources)

    base, page = reader_browser
    page.set_viewport_size({"width":390, "height":830})
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="自动备份与恢复").click()
    page.get_by_label("选择恢复点").select_option(ident)
    def open_preview():
        page.get_by_role("button", name="恢复所选备份").click()
        expect(page.get_by_role("button", name="隔离试恢复")).to_be_enabled()

    open_preview()
    for text in ("新增", "包外保留", "保留本地编辑", "替换"):
        page.locator("summary").filter(has_text=text).first.click()
    expect(page.locator("#review")).to_contain_text("今天的勘误")
    expect(page.locator("#review")).to_contain_text("later.json")
    read_trial = restore_review.read_trial
    proof = []
    def check_normal_routes(root):
        # Boot a separate application with this restored directory, leaving the live request untouched.
        script = """
import json, sys
from app import app
with app.test_client() as client:
    results = [client.get(path) for path in sys.argv[1:]]
    assert all(r.status_code == 200 for r in results), [r.status_code for r in results]
    print("RESULT " + json.dumps([r.json for r in results]))
"""
        records = read_trial(root)
        result = subprocess.run([sys.executable, "-c", script, "/api/shelves/" + group, progress, api],
                                env=dict(os.environ, WR_DATA_DIR=str(root), WR_SOURCES_DIR=str(root / "sources"),
                                         WR_PROFILE="desktop", WR_DISABLE_BACKGROUND="1"),
                                capture_output=True, text=True, timeout=30, check=True)
        proof.append(json.loads(next(line[7:] for line in result.stdout.splitlines() if line.startswith("RESULT "))))
        return records
    monkeypatch.setattr(restore_review, "read_trial", check_normal_routes)
    page.get_by_role("button", name="隔离试恢复").click()
    read = page.locator("#trial-result")
    for text in ("隔离库已读回", "海图书架", "37%", "今天的勘误"):
        expect(read).to_contain_text(text)
    [(shelf, pos, marks)] = proof
    assert (shelf["group"]["name"], pos["pct"], marks["items"]) == ("海图书架", 37, [newer])
    page.screenshot(path=tmp_path / "web-trial.png")
    page.get_by_role("button", name="取消").click()
    assert snapshot(data, sources) == before
    verify_library(client, group, progress, False)

    open_preview()
    latest = put(client, api + "/" + mark["id"], dict(revision=newer["revision"], color="blue", note="确认前再次改动"))
    page.get_by_role("button", name="确认恢复这个版本").click()
    expect(page.get_by_role("status")).to_contain_text("请重新预览")
    verify_library(client, group, progress, False)
    open_preview()
    page.get_by_role("button", name="确认恢复这个版本").click()
    expect(page.get_by_role("status")).to_contain_text("已恢复")
    verify_library(client, group, progress, True)
    assert client.get(api).json["items"] == [latest]
    assert (sources / "chart.json").is_file() and (sources / "later.json").is_file()


def test_corrupt_or_expired_point_and_unreviewed_apply(library):
    from server import auto_backups
    client, data, sources, *_ = library
    ident = client.post("/api/backups").json["last_success"]["id"]
    path = f"/api/backups/{ident}"
    assert client.post(path + "/restore", json={"confirm":ident}).status_code == 409
    revision = client.get(path + "/preview").json["revision"]
    with sqlite3.connect(auto_backups.folder() / "catalog.sqlite3") as db:
        db.execute("UPDATE points SET zip=? WHERE id=?", (b"broken", ident))
    before = snapshot(data, sources)
    assert client.get(path + "/preview").status_code == 400
    assert client.post(path + "/trial", json={"revision":revision}).status_code == 400
    assert client.post(path + "/restore", json={"confirm":ident, "revision":revision}).status_code == 400
    assert snapshot(data, sources) == before
    with sqlite3.connect(auto_backups.folder() / "catalog.sqlite3") as db:
        db.execute("DELETE FROM points WHERE id=?", (ident,))
    assert client.post(path + "/restore", json={"confirm":ident, "revision":revision}).status_code == 404


def test_two_points_and_any_changed_configuration_require_their_own_review(library):
    client, data, sources, _, _ = library
    first, second = [client.post("/api/backups").json["last_success"]["id"] for _ in range(2)]
    path = "/api/backups/" + second
    revision = client.get(path + "/preview").json["revision"]
    wrong = client.get("/api/backups/" + first + "/preview").json["revision"]
    assert wrong != revision
    for operation in ("restore", "trial"):
        assert client.post(path + "/" + operation, json=dict(confirm=second, revision=wrong)).status_code == 409
    (sources / "new.json").write_text("{}")
    before = snapshot(data, sources)
    for operation in ("restore", "trial"):
        assert client.post(path + "/" + operation, json=dict(confirm=second, revision=revision)).status_code == 409
    assert snapshot(data, sources) == before


def test_bookmark_changes_identify_the_exact_work_and_mark():
    from engine.restore_review import compare
    name = "novel_bookmarks.json"
    incoming = {"editionA":{"one":{"note":"去年"}, "three":{"note":"补回"}}, "editionB":{"one":{"note":"异版"}}}
    local = {"editionA":{"one":{"note":"今天"}, "two":{"note":"新增的本地书签"}}, "editionB":{"one":{"note":"异版"}}}
    def encoded(rows):
        return {name: json.dumps(rows).encode()}
    rows = compare(encoded(incoming), encoded(local), "test")["rows"]
    assert {row["record"]: (row["action"], row["before"], row["after"]) for row in rows} == {
        "editionA / one": ("替换", "今天", "去年"), "editionA / two": ("随文件替换移除", "新增的本地书签", ""),
        "editionA / three": ("新增", "", "补回"), "editionB / one": ("相同", "异版", "异版"),
    }


def test_cancel_an_inflight_trial_discards_its_result(library, reader_browser, monkeypatch):
    from threading import Event
    from server import backup_restore
    client, data, sources, group, path = library
    ident = client.post("/api/backups").json["last_success"]["id"]
    change_library(client, group, path)
    before = snapshot(data, sources)
    started, resume = Event(), Event()
    isolated = []
    original = backup_restore.restore
    def pause(root, *args, **kwargs):
        assert root != data
        isolated.append(root)
        started.set()
        assert resume.wait(10)
        return original(root, *args, **kwargs)
    monkeypatch.setattr(backup_restore, "restore", pause)
    base, page = reader_browser
    page.goto(base + "/settings/backups")
    page.get_by_label("选择恢复点").select_option(ident)
    select = page.get_by_role("button", name="恢复所选备份")
    select.click()
    try:
        page.get_by_role("button", name="隔离试恢复").click()
        assert started.wait(5)
        page.get_by_role("button", name="取消").click()
        select.click()
        expect(page.get_by_role("button", name="确认恢复这个版本")).to_be_enabled()
        with page.expect_response(lambda r: r.url.endswith("/trial")):
            resume.set()
        expect(page.locator("#trial-result")).to_be_empty()
    finally:
        resume.set()
    page.keyboard.press("Escape")
    assert isolated and not isolated[0].exists()
    assert snapshot(data, sources) == before


def test_configuration_backup_captures_offline_pages_before_engine_history_request(library):
    client, data, _, _, _ = library
    pending = data / "manga" / "_offline_reads"
    pending.mkdir(parents=True, exist_ok=True)
    def observe(chapter):
        event = dict(source="jm", comic_id="JM123", chapter_id=str(chapter), idx=chapter - 1,
                     chapter_label=f"第{chapter}话", pos=f"第{chapter}话 P2", ts=chapter)
        (pending / f"{chapter}.json").write_text(json.dumps(event))
    observe(12)
    ident = client.post("/api/backups").json["last_success"]["id"]
    path = f"/api/backups/{ident}"
    revision = client.get(path + "/preview").json["revision"]
    observe(31)
    def apply(version):
        return client.post(path + "/restore", json=dict(confirm=ident, revision=version))
    assert apply(revision).status_code == 409
    history = data / "manga" / "_history.json"
    assert json.loads(history.read_bytes())["jm:123"]["pos"] == "第31话 P2"
    assert apply(client.get(path + "/preview").json["revision"]).status_code == 200
    restored = json.loads(history.read_bytes())["jm:123"]
    assert (restored["read_chapter_ids"], restored["pos"]) == (["12"], "第12话 P2")
    assert not list(pending.iterdir())
