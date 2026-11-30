"""#019 downloader handoff. Catalogs, images and task generations are all local fixtures."""
import copy
import io
import json
import os
import subprocess
import sys
import threading
from types import SimpleNamespace

import pytest

from engine.manga import download_manager as dm
from engine.manga import downloader
from engine.manga.base import Chapter, ComicDetails, MangaAdapter

SOURCE = "survey"
COMIC = "estuary"
KEY = f"{SOURCE}:{COMIC}"
TITLE = "河口测绘图册"


class Survey(MangaAdapter):
    key = SOURCE
    name = "测绘室"

    def comic_info(self, comic_id):
        return ComicDetails(comic_id, TITLE, chapters=[
            Chapter("old", "第一章 水准点"), Chapter("new", "第二章 泊位"),
            Chapter("extra", "番外 潮位图"), Chapter("later", "第三章 岸线"),
        ])

    def images(self, comic_id, chapter_id):
        return [f"https://survey.invalid/{chapter_id}.jpg"]


@pytest.fixture
def manager(tmp_path, monkeypatch):
    m = dm.DownloadManager(str(tmp_path / "tasks.json")).configure(
        cache_root=str(tmp_path / "cache"), state_dir=str(tmp_path / "state"),
        downloads_root=str(tmp_path / "downloads"), library_file=str(tmp_path / "library.json"))
    m._adapter_pool = {SOURCE: Survey()}
    monkeypatch.setattr(dm, "_ensure_adapters", lambda: None)
    monkeypatch.setattr(dm, "library_change_hook", None)
    monkeypatch.setattr(dm, "images_resolver", None)
    return m


def deliver(manager, chapters, source=SOURCE, comic=COMIC):
    return manager.start_new_chapters(source, comic, TITLE, chapters)


def no_kick():
    pytest.fail("rejected or repeated delivery started a worker")


@pytest.mark.parametrize("selection", [None, [], {}, "new", [""], [{}], ["new", None], ["../old"]])
def test_empty_or_invalid_selection_cannot_start_a_book(manager, selection, monkeypatch):
    monkeypatch.setattr(manager, "_kick_workers", no_kick)
    assert deliver(manager, selection) == (KEY, "unavailable")
    assert not manager.all_tasks()


@pytest.mark.parametrize("source", ["local_cbz", "peppercarrot", "unregistered-survey"])
def test_unavailable_source(manager, source, monkeypatch):
    monkeypatch.setattr(manager, "_kick_workers", no_kick)
    assert deliver(manager, ["new"], source) == (f"{source}:{COMIC}", "unavailable")
    assert not manager.all_tasks()


@pytest.mark.parametrize("status,paused,alive", [
    ("queued", False, False), ("running", False, True), ("running", True, True),
    ("paused", True, False), ("error", False, False), ("stopped", False, False),
    ("cancel", False, True), ("done", False, True), (None, False, True),
])
@pytest.mark.parametrize("source,comic,other", [
    (SOURCE, COMIC, KEY), ("copymanga", COMIC, "copymanga_web:" + COMIC),
    ("copymanga_web", COMIC, "copymanga:" + COMIC), ("jm", "195", "jm:jM 195"),
])
def test_preserves_existing_selection_across_aliases(
        manager, status, paused, alive, source, comic, other, monkeypatch):
    manager._adapter_pool[source] = Survey()
    if status:
        manager._tasks[other] = {"status": status, "paused": paused, "chapters": [],
                                 "images_done": 3}
    if alive:
        manager._worker_alive.add(other)
    before = copy.deepcopy(manager.all_tasks())
    monkeypatch.setattr(manager, "_kick_workers", no_kick)
    assert deliver(manager, ["new"], source, comic) == (f"{source}:{comic}", "busy")
    assert manager.all_tasks() == before


@pytest.mark.parametrize("source,comic,other", [
    ("copymanga_web", COMIC, "copymanga:" + COMIC), ("jm", "195", "jm:JM195"),
])
def test_alias_delete_reservation_excludes_dispatch_in_either_order(
        manager, source, comic, other, monkeypatch):
    manager._adapter_pool[source] = Survey()
    monkeypatch.setattr(manager, "_kick_workers", lambda: None)
    assert manager.begin_media_delete(other)
    key = f"{source}:{comic}"
    assert deliver(manager, ["extra"], source, comic) == (key, "unavailable")
    manager.end_media_delete(other)
    assert deliver(manager, ["extra"], source, comic) == (key, "accepted")
    assert not manager.begin_media_delete(other)
    assert set(manager.all_tasks()) == {key}
    assert manager.status(key)["chapters"] == ["extra"]


def test_failed_primary_write_keeps_previous_task_and_delivery_retryable(
        manager, monkeypatch, tmp_path):
    key = KEY
    manager._tasks[key] = {"status": "done", "cover": "survey-cover", "chapters": ["old"]}
    manager.save()
    state = tmp_path / "tasks.json"
    previous = state.read_bytes()
    write = dm.atomic_write

    def fail_primary(path, data):
        if path == str(state):
            raise OSError("simulated read-only volume")
        write(path, data)

    with monkeypatch.context() as patch:
        patch.setattr(dm, "atomic_write", fail_primary)
        patch.setattr(manager, "_kick_workers", no_kick)
        assert deliver(manager, ["new"]) == (key, "unavailable")
        assert state.read_bytes() == previous
        assert manager.all_tasks() == json.loads(previous)

    monkeypatch.setattr(manager, "_kick_workers", lambda: None)
    assert deliver(manager, ["new"]) == (key, "accepted")
    assert manager.status(key)["cover"] == "survey-cover"
    assert json.loads(state.read_text())[key]["chapters"] == ["new"]
    assert deliver(dm.DownloadManager(), ["new"]) == (key, "unavailable")


def test_concurrent_redeliveries_publish_one_durable_selection(manager, tmp_path, monkeypatch):
    kicks, results = [], []
    state = tmp_path / "tasks.json"
    gate = threading.Barrier(6)

    def kick():
        kicks.append(json.loads(state.read_bytes())[KEY]["chapters"])

    def submit():
        gate.wait(timeout=4)
        results.append(deliver(manager, ["extra", {"id": "new"}, "new"]))

    monkeypatch.setattr(manager, "_kick_workers", kick)
    threads = [threading.Thread(target=submit, daemon=True) for _ in range(6)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive(), "download manager locks did not drain"
    assert results == [(KEY, "accepted")] * 6
    assert kicks == [["extra", "new"]]


def test_process_exit_after_commit_before_ack_and_worker_launch(manager, tmp_path, monkeypatch):
    # Exit at the handoff boundary, without normal shutdown, final save or a caller ACK.
    program = """
import os, sys
from engine.manga.download_manager import DownloadManager
m = DownloadManager(sys.argv[1])
m._adapter_pool = {"survey": object()}
m._kick_workers = lambda: os._exit(19)
m.start_new_chapters("survey", "estuary", "图册", ["new"])
"""
    state = tmp_path / "tasks.json"
    child = subprocess.run([sys.executable, "-c", program, str(state)], timeout=10, check=False,
                           env=dict(os.environ, WR_DATA_DIR=str(tmp_path / "data"),
                                    WR_SOURCES_DIR=str(tmp_path / "sources")))
    assert child.returncode == 19
    manager.load()
    monkeypatch.setattr(manager, "_kick_workers", no_kick)
    assert manager.status(KEY)["status"] == "stopped"
    assert manager.status(KEY)["chapters"] == ["new"]
    assert deliver(manager, ["new"]) == (KEY, "accepted")
    assert deliver(manager, ["new", "extra"]) == (KEY, "busy")
    assert manager.status(KEY)["status"] == "stopped"


def test_crash_while_stopping_keeps_selection_and_download_page_controls(manager, tmp_path):
    state = tmp_path / "tasks.json"
    state.write_text(json.dumps({KEY: {"status": "cancel", "chapters": ["old"],
                                       "stop_kind": dm.STOP_KIND_USER_STOP}}))
    manager.load()
    assert manager.paused_keys() == [KEY]
    assert deliver(manager, ["new"]) == (KEY, "busy")
    restored = json.loads(state.read_bytes())[KEY]
    assert (restored["status"], restored["stop_kind"], restored["chapters"]) == (
        "stopped", dm.STOP_KIND_USER_STOP, ["old"])


def test_receipts_survive_delete_reload_and_transport_change(manager, tmp_path, monkeypatch):
    monkeypatch.setattr(manager, "_kick_workers", lambda: None)
    manager._adapter_pool["copymanga_web"] = Survey()
    old_key, result = deliver(manager, ["shore-a"], "copymanga_web")
    assert result == "accepted"
    manager.delete(old_key)
    restored = dm.DownloadManager(str(tmp_path / "tasks.json"))
    restored.load()
    restored._adapter_pool = {"copymanga": Survey()}
    monkeypatch.setattr(restored, "_kick_workers", lambda: None)
    key = f"copymanga:{COMIC}"
    assert deliver(restored, ["shore-a"], "copymanga") == (key, "accepted")
    assert not restored.all_tasks()
    # Same label, different directory ID. Only the caller classifies ambiguity.
    assert deliver(restored, ["shore-a", {"id": "shore-b", "name": "岸线"}],
                   "copymanga") == (key, "accepted")
    assert restored.status(key)["chapters"] == ["shore-b"]


def test_real_worker_only_fetches_selected_chapters_including_extra(manager, tmp_path, monkeypatch):
    from PIL import Image, ImageDraw
    sheet = Image.new("RGB", (360, 240), "#e2eeeb")
    ImageDraw.Draw(sheet).line([(0, 180), (100, 85), (173, 104), (300, 29)], fill="#345", width=4)
    stream = io.BytesIO()
    sheet.save(stream, format="JPEG")
    content = stream.getvalue()
    requests = []

    def fetch(url, *args, **kwargs):
        requests.append(url)
        return SimpleNamespace(status_code=200, headers={"Content-Type": "image/jpeg"}, content=content)

    monkeypatch.setattr(downloader, "fetch_image_checked", fetch)
    # Capture real worker threads before their normal finally removes them.
    launch = dm.DownloadManager._worker
    completed = threading.Event()

    def worker(key):
        try:
            return launch(manager, key)
        finally:
            completed.set()

    monkeypatch.setattr(manager, "_worker", worker)
    for selection in (["new", "extra"], ["extra", "later"]):
        completed.clear()
        assert deliver(manager, selection) == (KEY, "accepted")
        assert completed.wait(8)
        assert manager.status(KEY)["status"] == "done"
    assert manager.status(KEY)["chapters"] == ["later"]
    assert sorted(requests) == sorted(f"https://survey.invalid/{cid}.jpg"
                                      for cid in ("new", "extra", "later"))
    root = tmp_path / "downloads" / SOURCE / COMIC
    assert {p.parent.name for p in root.glob("*/0000.jpg") if p.read_bytes() == content} == {
        "new", "extra", "later"}
    assert not (root / "old").exists()


@pytest.mark.parametrize("control,expected", [("pause", "paused"), ("cancel", "stopped")])
def test_user_control_during_final_library_write_protects_next_alias_delivery(
        manager, monkeypatch, control, expected):
    manager._adapter_pool = {"copymanga": Survey(), "copymanga_web": Survey()}
    # Hold the worker just before it commits its terminal state. All media
    # work before this point still uses the normal catalog and page selection.
    reached, finish = threading.Event(), threading.Event()
    original = manager._write_library

    def wait_for_control(*args):
        reached.set()
        assert finish.wait(5)
        return original(*args)

    monkeypatch.setattr(manager, "_write_library", wait_for_control)
    monkeypatch.setattr(downloader.ImageDownloader, "get", lambda *args, **kwargs: None)
    key, result = deliver(manager, ["new"], "copymanga_web")
    assert result == "accepted"
    try:
        assert reached.wait(4)
        worker = manager._threads[key]
        assert deliver(manager, ["extra"], "copymanga")[1] == "busy"
        assert getattr(manager, control)(key)
        assert deliver(manager, ["new"], "copymanga")[1] == "accepted"
        assert deliver(manager, ["extra"], "copymanga")[1] == "busy"
    finally:
        finish.set()
    worker.join(5)
    assert not worker.is_alive()
    assert manager.status(key)["status"] == expected
    assert manager.status(key)["chapters"] == ["new"]
    assert deliver(manager, ["extra"], "copymanga")[1] == "busy"


def test_stale_progress_writer_cannot_erase_committed_delivery(manager, monkeypatch, tmp_path):
    # Pause an ordinary save between releasing the task lock and acquiring
    # the I/O lock, so its older generation attempts to write *after* dispatch.
    waiting, release = threading.Event(), threading.Event()
    io_lock = manager._save_io_lock
    stale = threading.Thread(target=manager.save, daemon=True)

    class GatedLock:
        def __enter__(self):
            if threading.current_thread() is stale:
                waiting.set()
                assert release.wait(5)
            io_lock.acquire()

        def __exit__(self, *_args):
            io_lock.release()

    monkeypatch.setattr(manager, "_save_io_lock", GatedLock())
    monkeypatch.setattr(manager, "_kick_workers", lambda: None)
    stale.start()
    try:
        assert waiting.wait(4)
        assert deliver(manager, ["extra"]) == (KEY, "accepted")
    finally:
        release.set()
    stale.join(5)
    assert not stale.is_alive()
    assert json.loads((tmp_path / "tasks.json").read_bytes())[KEY]["chapters"] == ["extra"]
    manager.load()
    assert deliver(manager, ["extra"]) == (KEY, "accepted")


def test_failed_thread_launch_keeps_committed_task_resumable_without_leaking_slot(
        manager, monkeypatch, tmp_path):
    def no_thread(_thread):
        raise RuntimeError("simulated worker capacity failure")

    monkeypatch.setattr(threading.Thread, "start", no_thread)
    assert deliver(manager, ["extra"]) == (KEY, "accepted")
    assert not manager._worker_alive and manager._active == 0
    assert manager.paused_keys() == [KEY]
    saved = json.loads((tmp_path / "tasks.json").read_bytes())[KEY]
    assert saved["status"] == "error" and saved["chapters"] == ["extra"]
    assert deliver(manager, ["extra"]) == (KEY, "accepted")
    assert deliver(manager, ["later"]) == (KEY, "busy")


@pytest.mark.parametrize("bad", [
    None, {"ab": "old"}, ["ab"], [[KEY, "new"]], [[KEY, [["new"]]]],
    [[KEY, ["new"]], [KEY, ["extra"]]], [["missing-source-separator", ["new"]]],
], ids=["null", "object", "two-character-row", "string-ids", "nested-id",
        "duplicate-work", "invalid-work"])
def test_bad_receipts_preserve_manual_tasks_and_block_replay_across_saves(
        manager, monkeypatch, tmp_path, bad):
    state = tmp_path / "tasks.json"
    manual = "survey:field-notes"
    original = json.dumps({
        manual: {"status": "running", "chapters": ["contour"], "images_done": 7},
        dm._AUTO_RECEIPTS: bad,
    }, indent=3).encode()
    state.write_bytes(original)
    # The previous generation cannot prove which deliveries the primary acknowledged.
    backup = tmp_path / "tasks.json.bak"
    backup.write_text(json.dumps({dm._AUTO_RECEIPTS: [[KEY, ["old"]]]}))

    for current in (manager, dm.DownloadManager(str(state))):
        current._adapter_pool = {SOURCE: Survey()}
        monkeypatch.setattr(current, "_kick_workers", no_kick)
        current.load()
        assert current.status(manual)["status"] == "stopped"
        assert current.status(manual)["images_done"] == 7
        assert current.status(manual)["chapters"] == ["contour"]
        for cid in ("n", "new", "old", "extra"):
            assert deliver(current, [cid]) == (KEY, "unavailable")
        assert set(current.all_tasks()) == {manual}
        current.save()
        assert json.loads(state.read_bytes())[dm._AUTO_RECEIPTS] == bad
        assert json.loads(backup.read_bytes())[dm._AUTO_RECEIPTS] == bad
    assert (tmp_path / "tasks.json.corrupt-receipts").read_bytes() == original


def test_bad_backup_receipts_preserve_loaded_generation_and_allow_verified_repair(
        manager, monkeypatch, tmp_path):
    state = tmp_path / "tasks.json"
    state.write_bytes(b"{")
    manual = {"survey:other": {"status": "paused", "chapters": ["map"]}}
    backup_bytes = json.dumps({**manual, dm._AUTO_RECEIPTS: [[KEY, "extra"]]}).encode()
    (tmp_path / "tasks.json.bak").write_bytes(backup_bytes)
    monkeypatch.setattr(manager, "_kick_workers", no_kick)
    manager.load()
    assert manager.all_tasks() == manual
    assert deliver(manager, ["extra"]) == (KEY, "unavailable")
    assert (tmp_path / "tasks.json.corrupt-receipts").read_bytes() == backup_bytes

    # Restore a known ledger; a diagnostic copy alone must never disable dispatch.
    state.write_text(json.dumps({**manual, dm._AUTO_RECEIPTS: [[KEY, ["extra"]]]}))
    manager.load()
    assert deliver(manager, ["extra"]) == (KEY, "accepted")
    assert manager.all_tasks() == manual
    monkeypatch.setattr(manager, "_kick_workers", lambda: None)
    assert deliver(manager, ["extra", "new"]) == (KEY, "accepted")
    assert manager.status(KEY)["chapters"] == ["new"]
