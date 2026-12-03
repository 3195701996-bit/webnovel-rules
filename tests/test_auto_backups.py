"""Only synthetic data/source directories. Exercise real ZIP, storage, API and restore journal."""
from datetime import datetime, timedelta
import errno
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import zipfile

import pytest

from engine import config
from server import auto_backups as backups, backup_archive, backup_restore
from test_book_transfer import libraries as libraries


@pytest.fixture
def library(libraries, tmp_path, monkeypatch):
    client, use = libraries
    data = use("synthetic")
    sources = tmp_path / "installed-sources"
    sources.mkdir()
    monkeypatch.setattr(config, "SOURCES_DIR", str(sources))
    (sources / "chart.json").write_text('{"bookSourceName":"合成海图","enabled":true}')
    group = client.post("/api/shelves", json=dict(op="create", name="海图书架")).json["id"]
    text = "第1章 航路\n沿岸测量。\n第2章 泊位\n测量水深。"
    key = client.post("/api/books/import?filename=航路.txt", data=text.encode()).json["key"]
    assert client.post("/api/shelves", json=dict(op="add", id=group,
                       item=dict(kind="novel", key=key, title="航路"))).json["ok"]
    progress = "/api/books/" + key + "/progress"
    set_progress(client, progress, 1, 37)
    return client, data, sources, group, progress


def confirmation(client, ident):
    preview = client.get(f"/api/backups/{ident}/preview")
    assert preview.status_code == 200, preview.data
    return {"confirm": ident, "revision": preview.json["revision"]}


def set_progress(client, progress, index, pct):
    chapter = client.get(progress.removesuffix("/progress")).json["chapters"][index-1]
    assert client.post(progress, json=dict(idx=index, pct=pct, name=chapter["name"], chapter_url=chapter["url"])).json["ok"]


def change_library(client, group, progress):
    revision = client.get("/api/shelves/" + group).json["group"]["revision"]
    assert client.post("/api/shelves", json=dict(op="rename", id=group, revision=revision, name="变更后书架")).json["ok"]
    set_progress(client, progress, 2, 82)


def verify_library(client, group, progress, restored):
    row = client.get("/api/shelves/" + group).json
    assert row["group"]["name"] == ("海图书架" if restored else "变更后书架")
    assert row["total"] == 1
    pos = client.get(progress).json
    assert (pos["idx"], pos["pct"]) == ((1, 37) if restored else (2, 82))


def disk_full(monkeypatch, sources):
    # Force SQLite to report real SQLITE_FULL during publication of the next ZIP.
    original = backups.create
    def with_limit(db, *args, **kwargs):
        pages = db.execute("PRAGMA page_count").fetchone()[0]
        db.execute(f"PRAGMA max_page_count={pages}")
        return original(db, *args, **kwargs)
    monkeypatch.setattr(backups, "create", with_limit)
    (sources / "chart.json").write_text(json.dumps(dict(bookSourceName="合成海图", comment=os.urandom(250000).hex())))


def test_full_then_restore_verified_archive(library, monkeypatch, tmp_path):
    client, data, sources, group, progress = library
    assert client.get("/api/backups").json["config"]["enabled"] is False
    assert not backups.folder().exists()
    state = client.post("/api/backups").json
    ident = state["last_success"]["id"]
    point = "/api/backups/" + ident
    raw = client.get(point + "/file").data
    (tmp_path / "android-v1-synthetic.zip").write_bytes(raw)
    payload = backup_archive.unpack(raw)
    assert set(payload) == {"sources/chart.json", "book_progress.json", "personal_shelves.json"}
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        m = json.loads(z.read("manifest.json"))
        assert m["app"] == "com.webnovel.mobile" and m["format"] == 1
        assert all(hashlib.sha256(z.read(e["path"])).hexdigest() == e["sha256"] for e in m["entries"])
    change_library(client, group, progress)
    with monkeypatch.context() as patch:
        disk_full(patch, sources)
        failed = client.post("/api/backups")
        assert failed.status_code == 503 and "空间不足" in failed.json["error"]
    current = client.get("/api/backups").json
    assert current["last_success"] == state["last_success"] and "空间不足" in current["last_failure"]["reason"]
    assert raw == client.get(point + "/file").data
    assert client.post(point + "/restore", json={}).status_code == 400
    verify_library(client, group, progress, False)
    assert client.post(point + "/restore", json=confirmation(client, ident)).json["restored"] == 3
    verify_library(client, group, progress, True)
    assert (sources / "chart.json").read_bytes() == payload["sources/chart.json"]


@pytest.mark.parametrize("interrupted", [False, True])
def test_restore_partial_write_rolls_back_or_recovers_on_start(library, monkeypatch, interrupted):
    client, data, sources, group, progress = library
    ident = client.post("/api/backups").json["last_success"]["id"]
    change_library(client, group, progress)
    # Also simulate restoring a file that no longer exists.
    (sources / "chart.json").unlink()
    before = {name:(data / name).read_bytes() for name in ("book_progress.json", "personal_shelves.json")}
    class ProcessExit(BaseException):
        pass
    write = backup_restore.replace_target
    calls = []
    def fail(new, target):
        write(new, target)
        calls.append(target.name)
        if len(calls) == 3:
            if interrupted:
                raise ProcessExit()
            raise OSError(errno.ENOSPC, "synthetic")
    monkeypatch.setattr(backup_restore, "replace_target", fail)
    def restore():
        return client.post(f"/api/backups/{ident}/restore", json=confirmation(client, ident))
    if interrupted:
        with pytest.raises(ProcessExit):
            restore()
        assert backup_restore.journal_path(data).exists()
        backups.startup()
        backups.startup()
    else:
        failure = restore()
        assert failure.status_code == 503 and "已回滚" in failure.json["error"]
    assert len(calls) == 3 and not backup_restore.journal_path(data).exists()
    assert not (sources / "chart.json").exists() and not list(sources.glob(".reader-restore-*"))
    assert all((data / name).read_bytes() == old for name, old in before.items())
    verify_library(client, group, progress, False)


def test_clock_retention_and_repeated_ticks(library):
    client, data, _, _, _ = library
    assert not backups.tick() and not backups.folder().exists()
    plan = dict(enabled=True, time="03:00", keep=2)
    assert client.put("/api/backups/config", json=plan).json["config"] == plan
    slot = (datetime.now() + timedelta(days=1)).replace(hour=3, minute=0, second=0, microsecond=0)
    assert not backups.tick(slot.timestamp()-1)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = list(pool.map(backups.tick, [slot.timestamp()] * 2))
    assert sorted(attempts) == [False, True]
    first = backups.status()["points"][0]
    assert not backups.tick(slot.timestamp()+1)
    for days in (1, 4):
        assert backups.tick((slot+timedelta(days=days)).timestamp()+120)
    points = backups.status()["points"]
    assert len(points) == 2 and all(p["id"] != first["id"] for p in points)
    assert client.get("/api/backups/"+first["id"]+"/file").status_code == 404
    assert client.put("/api/backups/config", json=dict(plan, enabled=False)).json["ok"]
    assert not backups.tick((slot+timedelta(days=5)).timestamp())


def test_corrupt_point_and_symlink_leave_other_files_untouched(library):
    client, data, sources, group, progress = library
    ident = client.post("/api/backups").json["last_success"]["id"]
    confirmed = confirmation(client, ident)
    with sqlite3.connect(backups.folder()/"catalog.sqlite3") as db:
        db.execute("UPDATE points SET zip=? WHERE id=?", (b"damaged", ident))
    change_library(client, group, progress)
    assert client.post(f"/api/backups/{ident}/restore", json=confirmed).status_code == 400
    outside = sources.parent/"outside.json"
    outside.write_text('{"private":"outside"}')
    (sources/"link.json").symlink_to(outside)
    assert client.post("/api/backups").status_code == 400
    assert outside.read_text() == '{"private":"outside"}'
    verify_library(client, group, progress, False)



def test_process_death_and_next_engine_initialization(library):
    import subprocess
    import sys
    client, data, sources, group, progress = library
    ident = client.post("/api/backups").json["last_success"]["id"]
    change_library(client, group, progress)
    env = dict(os.environ, WR_DATA_DIR=str(data), WR_SOURCES_DIR=str(sources),
               WR_DISABLE_BACKGROUND="1", WR_PROFILE="desktop", POINT=ident)
    killed = subprocess.run([sys.executable, "-c", """
import os
import app
from server import backup_restore
replace = backup_restore.replace_target
def crash(new, destination):
    replace(new, destination)
    os._exit(83)
backup_restore.replace_target = crash
ident = os.environ["POINT"]
client = app.app.test_client()
revision = client.get("/api/backups/"+ident+"/preview").json["revision"]
client.post("/api/backups/"+ident+"/restore", json={"confirm":ident,"revision":revision})
"""], env=env, timeout=20)
    assert killed.returncode == 83
    assert backup_restore.journal_path(data).is_dir()
    key = progress.split("/")[-2]
    assert json.loads((data / "book_progress.json").read_bytes())[key]["pct"] == 37
    subprocess.run([sys.executable, "-c", """
import app
result = app._RUNTIME.initialize()
assert result["hooks"]["restore_configuration_backup"]["ok"], result
"""], env=env, timeout=20, check=True)
    verify_library(client, group, progress, False)
    assert not backup_restore.journal_path(data).exists()


def test_logical_annotation_and_exact_scope(library):
    from test_annotation_archives import create
    from server import manga_metadata
    client, data, _, _, _ = library
    key, _, mark, _ = create(client)
    manga = data / "manga"
    record = {"source":"xkcd", "comic_id":"survey", "revision":1, "title":"海图",
              "description":"合成资料", "cover_b64":""}
    meta = manga / "_personal_metadata" / manga_metadata.record_path("xkcd","survey").name
    meta.parent.mkdir(parents=True)
    meta.write_text(json.dumps(record))
    sub = manga / "_subscriptions" / ("a"*64 + ".json")
    sub.parent.mkdir()
    sub.write_text('{"subscription":"synthetic","chapters":[],"added":{}}')
    (data / "auth.json").write_text('{"password":"exclude-this-marker"}')
    ident = client.post("/api/backups").json["last_success"]["id"]
    raw = client.get("/api/backups/"+ident+"/file").data
    payload = backup_archive.unpack(raw)
    assert not any(name.startswith("books/") or name == "auth.json" for name in payload)
    assert payload[str(meta.relative_to(data))] == meta.read_bytes() and payload[str(sub.relative_to(data))] == sub.read_bytes()
    bundle, = [json.loads(raw) for name, raw in payload.items() if name.startswith("novel_annotations/")]
    assert bundle["key"] == key and bundle["items"][0]["id"] == mark["id"]
    assert client.post(f"/api/backups/{ident}/restore", json=confirmation(client, ident)).json["ok"]
    assert json.loads((data / "novel_annotations" / (bundle["edition"] + ".json")).read_bytes()) == bundle


def test_two_selectable_revisions_restore_source_group_shelf_and_progress(library):
    client, data, sources, group, progress = library
    path = data / "source_groups.json"
    def source_group(name):
        return {"g": {"name": name, "revision": 1, "members": [{"kind":"novel", "key":"survey", "name":"海图"}]}}
    path.write_text(json.dumps(source_group("沿岸书源")))
    first = client.post("/api/backups").json["last_success"]["id"]
    change_library(client, group, progress)
    path.write_text(json.dumps(source_group("群岛书源")))
    latest = client.post("/api/backups").json["last_success"]["id"]
    assert first != latest
    for ident, name in [(first, "沿岸书源"), (latest, "群岛书源")]:
        assert client.post(f"/api/backups/{ident}/restore", json=confirmation(client, ident)).json["ok"]
        verify_library(client, group, progress, ident == first)
        assert json.loads(path.read_bytes()) == source_group(name)
    assert len(client.get("/api/backups").json["points"]) == 2


def test_failed_scheduled_point_keeps_previous_success_and_skips_duplicate(library, monkeypatch):
    client, _, sources, group, progress = library
    backups.configure(dict(enabled=True, time="06:15", keep=1))
    first = (datetime.now() + timedelta(days=1)).replace(hour=6, minute=15, second=0, microsecond=0)
    assert backups.tick(first.timestamp())
    old = backups.status()["last_success"]
    change_library(client, group, progress)
    next_slot = (first + timedelta(days=1)).timestamp()
    with monkeypatch.context() as patch:
        disk_full(patch, sources)
        with pytest.raises(sqlite3.OperationalError) as error:
            backups.tick(next_slot)
        assert error.value.sqlite_errorcode == sqlite3.SQLITE_FULL
        assert not backups.tick(next_slot + 30)
    current = client.get("/api/backups").json
    assert current["points"] == [old] and "空间不足" in current["last_failure"]["reason"]
    ident = old["id"]
    assert client.post(f"/api/backups/{ident}/restore", json=confirmation(client, ident)).json["ok"]
    verify_library(client, group, progress, True)


def test_full_during_commit_marker_restores_original(library, monkeypatch):
    client, data, _, group, progress = library
    ident = client.post("/api/backups").json["last_success"]["id"]
    change_library(client, group, progress)
    write = backup_restore.write_new
    def incomplete_marker(path, content):
        if path.name == "commit.tmp":
            path.touch()
            raise OSError(errno.ENOSPC, "synthetic full disk")
        write(path, content)
    monkeypatch.setattr(backup_restore, "write_new", incomplete_marker)
    response = client.post(f"/api/backups/{ident}/restore", json=confirmation(client, ident))
    assert response.status_code == 503 and "已回滚" in response.json["error"]
    verify_library(client, group, progress, False)
    assert not backup_restore.journal_path(data).exists()


def test_restore_mangadex_preferences_without_a_favorite(library):
    from server import manga_releases
    client, data, *_ = library
    favorites = data / "manga" / "_favorites.json"
    pref = {"language": "zh", "group_id": "preferred", "allow_fallback": True}
    first = manga_releases.write(favorites, "atlas", pref)
    backup_id = client.post("/api/backups").json["last_success"]["id"]
    backup = backup_archive.unpack(client.get(f"/api/backups/{backup_id}/file").data)
    assert json.loads(backup["manga/_release_preferences.json"])["atlas"]["revision"] == first
    manga_releases.write(favorites, "atlas", manga_releases.defaults())
    assert client.post(f"/api/backups/{backup_id}/restore", json=confirmation(client, backup_id)).json["ok"]
    assert manga_releases.read(favorites, "mangadex", "atlas") == (pref, first)
