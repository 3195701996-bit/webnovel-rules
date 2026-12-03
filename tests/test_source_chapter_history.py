import errno
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from engine import source_chapter_history as history
from engine.app_utils import cache_key_of
from engine.crawler import CrawlTask, SourceCrawler
from server import novel_api, state


@pytest.fixture
def book(tmp_path, monkeypatch):
    from app import app
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path))
    directory = tmp_path / "tide"
    directory.mkdir()
    url = "https://tide.example/1"
    source = dict(uid="tide", bookSourceUrl="https://tide.example/", bookSourceName="潮汐")
    entry = dict(name="水位", url=url)
    data = dict(book=dict(source_uid="tide", name="潮汐", book_url=source["bookSourceUrl"]),
                chapters=[entry], completed=[url], failed={})
    (directory / "_state.json").write_text(json.dumps(data))
    path = directory / (cache_key_of(url) + ".cache")
    path.write_text("水位\n\n甲")
    monkeypatch.setattr(novel_api, "get_by_uid", lambda uid: source)
    monkeypatch.setattr(SourceCrawler, "get_content", lambda *args, **kwargs: "乙")
    client = app.test_client()
    base = "/api/books/tide"
    edition = history.perform(directory, {})["edition"]
    def run(action, **body):
        return history.perform(directory, dict(edition=edition, url=url, action=action, **body))
    return client, directory, source, url, path, base, run


@pytest.mark.parametrize("point", ["snapshot", "catalog", "cache", "finalize"])
def test_publication_failure_and_reopen(book, monkeypatch, point):
    c, directory, _, url, cache, base, run = book
    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "out of space")
    with monkeypatch.context() as m:
        obj, name = {"snapshot": (history, "stage"), "catalog": (novel_api, "atomic_write"),
                     "cache": (novel_api, "atomic_write_text"), "finalize": (history, "finish")}[point]
        m.setattr(obj, name, full)
        assert c.post(base + "/chapter/1").status_code == 500
    result = run("versions")
    if point == "finalize":
        assert cache.read_text().endswith("乙")
        assert len(result["versions"]) == 2
        assert result["versions"][0]["rev"] == result["current"]
    else:
        assert cache.read_text().endswith("甲")
        assert not result["versions"]
    assert c.post(base + "/chapter/1").status_code == 200
    assert len(run("versions")["versions"]) == 2


def test_restore_failure_revision_guard_and_pins(book, monkeypatch):
    c, _, _, _, cache, base, run = book
    assert c.post(base + "/chapter/1").status_code == 200
    rows = run("versions")
    b, a = [r["rev"] for r in rows["versions"]]
    plan = run("preview", keep=0)
    run("pin", rev=a, pin=True)
    with pytest.raises(history.Conflict):
        run("retain", keep=0, token=plan["token"])
    plan = run("preview", keep=0)
    assert plan["count"] == 0
    run("retain", keep=0, token=plan["token"])
    with monkeypatch.context() as m:
        def deny(*args, **kwargs):
            raise PermissionError("read-only cache")
        m.setattr(history, "atomic_write_text", deny)
        with pytest.raises(PermissionError):
            run("restore", current=b, rev=a)
    assert run("versions")["current"] == b
    old = cache.read_bytes()
    cache.write_text("独立手动编辑")
    with pytest.raises(history.Conflict):
        run("restore", current=b, rev=a)
    assert cache.read_text() == "独立手动编辑"
    cache.write_bytes(old)
    run("restore", current=b, rev=a)
    assert run("versions")["versions"][0]["pin"] == 1


def test_late_chapter_fetch_cannot_overwrite_offline_restore(book, monkeypatch):
    c, directory, _, url, cache, base, run = book
    assert c.post(base + "/chapter/1").status_code == 200
    b, a = [r["rev"] for r in run("versions")["versions"]]
    inside, proceed = threading.Event(), threading.Event()
    def delayed(*args, **kwargs):
        inside.set()
        assert proceed.wait(5)
        return "迟到的丙版本"
    monkeypatch.setattr(SourceCrawler, "get_content", delayed)
    with ThreadPoolExecutor() as pool:
        future = pool.submit(c.post, base + "/chapter/1")
        try:
            assert inside.wait(5)
            run("restore", rev=a, current=b)
        finally:
            proceed.set()
        assert future.result().status_code == 409
    assert cache.read_text().endswith("甲")
    assert len(run("versions")["versions"]) == 2
    state_path = directory / "_state.json"
    data = json.loads(state_path.read_bytes())
    data["book"]["source_uid"] = "replacement"
    state_path.write_text(json.dumps(data))
    with pytest.raises(history.Conflict):
        run("restore", current=a, rev=b)
    assert c.post(base + "/chapter/1", query_string={"chapter_url":url + "-moved"}).status_code == 409


def test_engine_refetch_and_concurrent_cache_completion(book, monkeypatch):
    _, directory, source, url, cache, _, run = book
    def crawl(content, raced=False):
        def publisher(*args, **kwargs):
            if raced:
                front = run("versions")
                run("restore", current=front["current"], rev=front["versions"][-1]["rev"])
            return content
        monkeypatch.setattr(SourceCrawler, "get_content", publisher)
        task = CrawlTask(source, source["bookSourceUrl"], str(directory))
        task.crawl()
        assert url in task.completed
    for text in ("甲", "乙", "丙", "丙"):
        cache.unlink()
        crawl(text)
        assert cache.read_text() == "水位\n\n" + text
    rows = run("versions")["versions"]
    assert len(rows) == 3 and all(r["origin"] == "来源获取" for r in rows)
    cache.unlink()
    crawl("过期响应", raced=True)
    assert cache.read_text() == "水位\n\n甲"
    assert len(run("versions")["versions"]) == 3


def test_cleaning_output_is_not_a_source_revision(book):
    from engine.text_recovery import save_cleaned_cache
    c, directory, _, _, cache, base, run = book
    assert c.post(base + "/chapter/1").status_code == 200
    save_cleaned_cache(str(directory), cache.name, cache.read_text(), "用户清洗的正文")
    assert c.post(base + "/chapter/1").status_code == 200
    assert len(run("versions")["versions"]) == 2
    assert cache.read_text().endswith("乙")
    assert len(list((directory / ".reclean-originals").glob("*.json"))) == 1


def test_interrupted_image_catalog_swap_recovers_old_mapping(book, monkeypatch):
    c, directory, _, _, cache, base, run = book
    monkeypatch.setattr("engine.online_illustrations.collect_assets", lambda *args: {"unavailable_images":["图二"]})
    with monkeypatch.context() as m:
        def killed(*args, **kwargs):
            raise SystemExit("power loss after catalog rename")
        m.setattr(novel_api, "atomic_write_text", killed)
        with pytest.raises(SystemExit):
            c.post(base + "/chapter/1")
    assert json.loads((directory / "_state.json").read_bytes())["chapters"][0]["unavailable_images"] == ["图二"]
    assert cache.read_text().endswith("甲")
    assert not run("versions")["versions"]
    assert "unavailable_images" not in json.loads((directory / "_state.json").read_bytes())["chapters"][0]
    assert c.post(base + "/chapter/1").status_code == 200
    b, a = [row["rev"] for row in run("versions")["versions"]]
    run("restore", rev=a, current=b)
    assert "unavailable_images" not in json.loads((directory / "_state.json").read_bytes())["chapters"][0]


def test_corrupt_archive_read_does_not_replace_current_body(book):
    import sqlite3
    c, directory, _, _, cache, base, run = book
    assert c.post(base + "/chapter/1").status_code == 200
    b, a = [row["rev"] for row in run("versions")["versions"]]
    path, = (directory / ".source-revisions").glob("*.sqlite3")
    from contextlib import closing
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("update versions set packed=x'0001' where rev=?", (a,))
    with pytest.raises(history.Conflict, match="校验"):
        run("restore", rev=a, current=b)
    assert cache.read_text() == "水位\n\n乙"


def test_replaced_edition_during_crawl_cannot_be_revived_by_final_checkpoint(book, monkeypatch):
    _, directory, source, _, cache, _, _ = book
    cache.unlink()
    catalog = directory / "_state.json"
    def replaced(*args):
        data = json.loads(catalog.read_bytes())
        data["book"]["source_uid"] = "another-edition"
        catalog.write_text(json.dumps(data))
        return "迟到的书源"
    monkeypatch.setattr(SourceCrawler, "get_content", replaced)
    with pytest.raises(history.Conflict):
        CrawlTask(source, source["bookSourceUrl"], str(directory)).crawl()
    assert not cache.exists()
    assert json.loads(catalog.read_bytes())["book"]["source_uid"] == "another-edition"


def test_committed_cache_is_reconciled_after_writer_process_exits(book):
    import subprocess
    import sys
    from pathlib import Path
    _, directory, source, url, cache, _, run = book
    script = """
import json, os, sys
from engine import source_chapter_history as history
from engine.crawler import CrawlTask
source = json.loads(sys.argv[2])
task = CrawlTask(source, source["bookSourceUrl"], sys.argv[1])
assert task._load_state()
history.finish = lambda *args: os._exit(73)
task._save_cache(sys.argv[3], "水位\\n\\n进程退出前落盘")
"""
    result = subprocess.run([sys.executable, "-c", script, str(directory), json.dumps(source), url],
                            cwd=Path(__file__).resolve().parents[1], timeout=20)
    assert result.returncode == 73
    assert cache.read_text() == "水位\n\n进程退出前落盘"
    newest, baseline = run("versions")["versions"]
    run("restore", rev=baseline["rev"], current=newest["rev"])
    assert cache.read_text() == "水位\n\n甲"


def test_retention_is_per_book_and_pinned_old_versions_survive_rotation(book, monkeypatch):
    import shutil
    c, directory, _, _, _, base, run = book
    sibling = directory.with_name("another")
    shutil.copytree(directory, sibling)
    before = history.perform(sibling, {})
    assert c.post(base + "/chapter/1").status_code == 200
    b, a = [r["rev"] for r in run("versions")["versions"]]
    run("pin", rev=a, pin=True)
    plan = run("preview", keep=0)
    run("retain", keep=0, token=plan["token"])
    monkeypatch.setattr(SourceCrawler, "get_content", lambda *args, **kw: "丙")
    assert c.post(base + "/chapter/1").status_code == 200
    rows = run("versions")["versions"]
    assert len(rows) == 2 and rows[-1]["rev"] == a and rows[-1]["pin"]
    assert b not in [row["rev"] for row in rows]
    assert history.perform(sibling, {}) == before


def test_first_tracked_fetch_excludes_a_known_cleaning_output(book):
    from engine.text_recovery import save_cleaned_cache
    c, directory, _, _, cache, base, run = book
    save_cleaned_cache(str(directory), cache.name, cache.read_text(), "用户清洗的版本")
    assert c.post(base + "/chapter/1").status_code == 200
    only, = run("versions")["versions"]
    assert only["origin"] == "来源获取"


def test_interrupted_retry_preserves_failed_chapter_and_can_retry(book, monkeypatch):
    c, directory, _, url, cache, base, run = book
    cache.unlink()
    catalog = directory / "_state.json"
    state = json.loads(catalog.read_bytes())
    catalog.write_text(json.dumps(dict(state, completed=[], failed={url:"源站断开"})))
    def stopped(*args, **kwargs):
        raise SystemExit("interrupted")
    with monkeypatch.context() as m:
        m.setattr(novel_api, "atomic_write_text", stopped)
        with pytest.raises(SystemExit):
            c.post(base + "/chapter/1")
    assert not run("versions")["versions"]
    state = json.loads(catalog.read_bytes())
    assert state["completed"] == [] and state["failed"] == {url:"源站断开"}
    assert c.post(base + "/chapter/1").status_code == 200
    assert len(run("versions")["versions"]) == 1


def test_restore_checks_original_illustration_and_only_updates_its_chapter(book):
    import hashlib
    from io import BytesIO
    from PIL import Image

    c, directory, _, _, cache, base, run = book
    png = BytesIO()
    Image.new("RGB", (3, 2), "blue").save(png, format="PNG")
    name = hashlib.sha256(png.getvalue()).hexdigest() + ".png"
    (directory / "assets").mkdir()
    image = directory / "assets" / name
    image.write_bytes(png.getvalue())
    catalog = directory / "_state.json"
    data = json.loads(catalog.read_bytes())
    origin = {"水尺图": dict(file=name, width=3, height=2)}
    data["chapters"][0]["images"] = origin
    catalog.write_text(json.dumps(data))
    assert c.post(base + "/chapter/1").status_code == 200
    b, a = [row["rev"] for row in run("versions")["versions"]]
    image.unlink()
    with pytest.raises(history.Conflict, match="插图"):
        run("restore", current=b, rev=a)
    assert cache.read_text() == "水位\n\n乙"
    image.write_bytes(png.getvalue())
    run("restore", current=b, rev=a)
    assert c.get(base + "/chapter/1").json["images"] == origin


def test_source_cleaning_batch_and_epub_journal_remain_independent(book, monkeypatch, tmp_path):
    from test_cleaning_batches import rewrite
    from test_epub_editions import inspect
    c, _, _, _, cache, base, run = book
    preview = c.get(base + "/epub/preview").json
    original = c.get(base + "/epub", query_string={"revision":preview["revision"]})
    assert original.status_code == 200
    monkeypatch.setattr(SourceCrawler, "get_content", lambda *args, **kw: "港口旧称记在蓝色标尺旁。")
    assert c.post(base + "/chapter/1").status_code == 200
    source = run("versions")["versions"]
    batch = rewrite(c, base + "/reclean", "现称")
    assert cache.read_text().endswith("港口现称记在蓝色标尺旁。")
    row, = c.get(batch).json["items"]
    assert row["status"] == "ready"
    diff = c.get(batch + "/diff/" + row["id"]).json
    assert run("versions")["versions"] == source
    epub = dict(data=original.data, content_type="application/epub+zip")
    change = c.post(base + "/epub/update/preview", **epub).json
    assert change["revised"] == [{"name":"水位", "index":1}]
    update = c.post(base + "/epub/update", query_string={"revision":change["revision"]}, **epub)
    assert update.status_code == 200
    delivered = tmp_path / "潮汐.epub"
    delivered.write_bytes(update.data)
    record, _, journal = inspect(delivered.read_bytes())
    assert len(record["history"]) == 1 and "水位" in journal
    run("restore", rev=source[-1]["rev"], current=run("versions")["current"])
    assert cache.read_text() == "水位\n\n甲"
    assert c.get(batch).json["items"][0]["status"] == "conflict"
    assert c.get(batch + "/diff/" + row["id"]).json == diff
    assert run("versions")["versions"] == source
    assert delivered.read_bytes() == update.data


def test_full_text_and_differences_are_pageable_without_changing_reader(book, monkeypatch):
    c, _, _, _, cache, base, run = book
    body = "\n".join(f"水尺第 {n} 道刻线" for n in range(185))
    monkeypatch.setattr(SourceCrawler, "get_content", lambda *args, **kw: body)
    assert c.post(base + "/chapter/1").status_code == 200
    newest, old = [row["rev"] for row in run("versions")["versions"]]
    for action, expected in (("text","水尺第 184 道刻线"), ("diff","+水尺第 184 道刻线")):
        lines = []
        for page in range(3):
            part = run(action, rev=newest if action == "text" else old, other=newest, page=page)
            assert part["more"] == (page < 2) and len(part["lines"]) <= 80
            lines.extend(part["lines"])
        assert lines[-1] == expected
        assert len(lines) == len(set(lines))
    assert cache.read_text().endswith(body)


def test_note_provenance_names_both_snapshots_when_only_image_mapping_differs(book, monkeypatch):
    c, _, _, url, _, base, run = book
    monkeypatch.setattr(SourceCrawler, "get_content", lambda *a, **kw: "甲")
    assert c.post(base + "/chapter/1").status_code == 200
    ch = c.get(base + "/chapter/1").json
    item = c.post(base + "/annotations", json=dict(url=url, chapter_revision=ch["revision"],
        start=dict(paragraph=0, offset=0), end=dict(paragraph=0, offset=1), quote="甲", color="blue", note="蓝")).json
    assert item["ok"]
    monkeypatch.setattr("engine.online_illustrations.collect_assets", lambda *a: {"unavailable_images":["水尺图"]})
    assert c.post(base + "/chapter/1").status_code == 200
    values = run("versions")
    assert len(values["versions"]) == 2
    note, = values["notes"]
    assert note["source_label"] == "同一正文的 #2、#1" and note["status"] == "可回原文"
