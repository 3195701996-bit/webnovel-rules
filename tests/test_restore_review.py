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
    original = snapshot(data / "manga")
    assert apply(revision).status_code == 409
    review = client.get(path + "/preview").json
    row, = [item for item in review["rows"] if item["path"] == "manga/_history.json"]
    assert "第31话 P2" in row["before"] and "第12话 P2" in row["after"]
    readback = client.post(path + "/trial", json=dict(revision=review["revision"])).json
    assert any("第12话 P2" in entry for entry in readback["records"])
    assert snapshot(data / "manga") == original
    assert apply(review["revision"]).status_code == 200
    history = data / "manga" / "_history.json"
    restored = json.loads(history.read_bytes())["jm:123"]
    assert (restored["read_chapter_ids"], restored["pos"]) == (["12"], "第12话 P2")
    assert not list(pending.iterdir())


def test_same_cursor_and_count_show_different_actually_read_chapters(library, reader_browser):
    client, data, _, _, _ = library
    path = data / "manga/_history.json"
    path.parent.mkdir(exist_ok=True)
    def history(ids):
        return json.dumps({"jm:42": {
            "title": "潮汐", "pos": "第9话 P4", "chapter_id": "ch9", "chapter_label": "第9话",
            "read_chapters": [dict(id=f"ch{i}", label=f"第{i}话") for i in ids],
            "read_chapter_ids": [f"ch{i}" for i in ids],
        }}, ensure_ascii=False)
    path.write_text(history([1, 3, 5, 7, 9]))
    ident = client.post("/api/backups").json["last_success"]["id"]
    path.write_text(history([2, 4, 6, 8, 9]))
    base, page = reader_browser
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="自动备份与恢复").click()
    page.get_by_label("选择恢复点").select_option(ident)
    page.get_by_role("button", name="恢复所选备份").click()
    page.locator("summary").filter(has_text="替换").first.click()
    review = page.locator("#review")
    expect(review).to_contain_text("本机：潮汐 · 第9话 P4 · 已记录 5 话 · 独有已读 第2话、第4话、第6话等 4 话")
    expect(review).to_contain_text("备份：潮汐 · 第9话 P4 · 已记录 5 话 · 独有已读 第1话、第3话、第5话等 4 话")
    page.get_by_role("button", name="取消").click()
    assert path.read_text() == history([2, 4, 6, 8, 9])


def test_claimed_cursor_without_an_observed_page_does_not_count_as_read():
    from engine.restore_review import compare
    path = "manga/_history.json"
    cursor = {"idx": 8, "chapter_id": "nine", "pos": "第9话 P2", "chapter_label": "第9话"}
    def store(record):
        return {path: json.dumps({"jm:42": record}).encode()}
    row, = compare(store(dict(cursor, position_claimed=True)), store(cursor), "test")["rows"]
    assert "独有已读 第9话" in row["before"]
    assert "已记录" not in row["after"] and "第9话 P2" in row["after"]
