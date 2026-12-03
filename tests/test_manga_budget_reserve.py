"""#164 project-owned estuary survey plates; the budget path reads real HTTP bodies."""

from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from time import monotonic, sleep
from types import SimpleNamespace

import pytest
import test_offline_reserve as sample
from test_offline_reserve import ADVANCE, PATH, SETTING, SOURCE, WORK, cid, window

from engine.manga import downloader
from server import state

book = sample.book
survey = sample.survey
BUDGET = SETTING + "/budget"
ASSETS = Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets/favorite_auto_download"
NAMES = ("soundings", "benchmark", "handover")


@pytest.fixture
def plates(book, isolated_comic_library, monkeypatch, tmp_path):
    client, _ = isolated_comic_library
    monkeypatch.setattr(state, "_CHAPTER_IMAGES_CACHE", {})
    bodies = [(ASSETS / (name + ".png")).read_bytes() for name in NAMES]
    hits = []
    online = [True]

    class Origin(BaseHTTPRequestHandler):
        def do_GET(self):
            if not online[0]:
                self.send_error(503)
                return
            chapter, index = self.path.strip("/").split("/")
            hits.append((chapter, int(index[:-4])))
            body = bodies[int(index[:-4])]
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            if chapter != cid(22):
                self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    origin = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    thread = Thread(target=origin.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{origin.server_port}"
    adapter = book.manager._adapter_pool[SOURCE]
    monkeypatch.setattr(adapter, "images", lambda work, ch: [f"{base}/{ch}/{i}.png" for i in range(3)])
    monkeypatch.setattr(
        downloader, "url_is_public_resolved", lambda url: (url.startswith(base + "/"), "fixture")
    )
    monkeypatch.setattr(
        downloader, "pin_requests_session", lambda session, url, **kwargs: url.startswith(base + "/")
    )
    monkeypatch.setattr(downloader._netproxy, "current_proxy", lambda: "")
    # Ordinary queue uses the same in-process origin as the bounded requests path.
    import requests

    monkeypatch.setattr(downloader, "fetch_image_checked", lambda url, *a, **kw: requests.get(url, timeout=3))
    client.get(PATH)
    root = book.root / "downloads" / SOURCE / WORK

    def wait():
        until = monotonic() + 15
        while monotonic() < until:
            task = book.manager.status(SOURCE + ":" + WORK)
            if task["status"] in ("done", "error", "stopped") and not book.manager.running_keys():
                with book.manager._lock:
                    worker = book.manager._threads.get(SOURCE + ":" + WORK)
                if worker:
                    worker.join(5)
                return task
            sleep(0.03)
        pytest.fail(str(task))

    result = client.post(PATH + "/download", json={"title": "河口图志", "chapters": [cid(20), cid(21)]})
    assert result.status_code == 200 and wait()["status"] == "done"
    folder = root / cid(21)
    (folder / "0001.png").rename(tmp_path / "authorized-middle.png")
    hits.clear()

    def summary():
        response = client.get(BUDGET + "?first=20&last=22")
        assert response.status_code == 200, response.json
        return response.json

    def payload(cap, floor=0):
        return {
            "first": 20,
            "last": 22,
            "limit_bytes": cap,
            "reserve_bytes": floor,
            "revision": summary()["revision"],
        }

    try:
        yield SimpleNamespace(**locals())
    finally:
        origin.shutdown()
        origin.server_close()
        thread.join()


def test_budget_boundaries_and_disk_reserve(plates):
    p = plates
    sizes = [len(b) for b in p.bodies]
    occupied = sum(sizes) * 2 - sizes[1]

    def start(cap, floor=0):
        r = p.client.post(BUDGET, json=p.payload(cap, floor))
        assert r.status_code == 200, r.json
        p.wait()
        return p.summary()

    old = {file: (file.read_bytes(), file.stat().st_mtime_ns) for file in p.root.glob("*/*.png")}
    first = p.summary()
    assert first["continuous"] == 1 and first["occupied_bytes"] == occupied
    assert first["known_missing_bytes"] == sizes[1] and first["unknown_chapters"] == 1
    assert p.client.post(BUDGET, json=dict(p.payload(occupied), revision="old")).status_code == 409
    assert (
        p.client.post(BUDGET, json=p.payload(occupied), headers={"X-Reader-Private": "1"}).status_code == 403
    )
    assert "保留量" in start(occupied + sum(sizes) * 3, 2**53 - 1)["reason"]
    assert "预算" in start(occupied + sizes[1] - 1)["reason"] and p.hits == []
    partial = start(occupied + sizes[1] + 777)
    assert partial["continuous"] == 2 and partial["complete"] == [cid(20), cid(21)], partial
    assert partial["transferred_bytes"] == sizes[1] + 777
    assert p.hits == [(cid(21), 1), (cid(22), 0)] and not list((p.root / cid(22)).glob("*.png"))
    assert partial["unknown_pages"] == 3 and partial["occupied_bytes"] == sum(sizes) * 2
    p.hits.clear()
    ready = start(sum(sizes) * 3 + 1)
    assert ready["continuous"] == 3 and ready["transferred_bytes"] == sum(sizes)
    assert p.hits == [(cid(22), i) for i in range(3)]
    assert all(file.read_bytes() == b and file.stat().st_mtime_ns == t for file, (b, t) in old.items())
    p.hits.clear()
    assert start(sum(sizes) * 3)["complete"] == [cid(n) for n in (20, 21, 22)] and p.hits == []


def test_ordinary_two_chapter_comparison(plates):
    p = plates
    p.client.post(SETTING, json={"enabled": True})
    assert p.client.post(ADVANCE, json=window(20)).status_code == 200
    assert p.wait()["status"] == "done"
    expected = [(cid(21), 1)] + [(cid(22), i) for i in range(3)]
    assert Counter(p.hits) == Counter(expected)
    assert sum(len(p.bodies[i]) for _, i in p.hits) == sum(map(len, p.bodies)) + len(p.bodies[1])
    assert p.summary()["continuous"] == 3


def test_existing_unique_damaged_page_is_preserved(plates):
    p = plates
    only = p.root / cid(20) / "0000.png"
    evidence = b"unique incomplete survey image"
    only.write_bytes(evidence)
    assert p.summary()["continuous"] == 0
    assert p.client.post(BUDGET, json=p.payload(1000000)).status_code == 200
    task = p.wait()
    assert "保留原文件" in task["budget_reason"] and p.summary()["continuous"] == 0
    assert only.read_bytes() == evidence and p.hits == []


def test_sufficient_budget_never_refetches_a_saved_page(plates):
    p = plates
    size = sum(map(len, p.bodies))
    response = p.client.post(BUDGET, json=p.payload(3 * size + 1))
    assert response.status_code == 200
    assert p.wait()["status"] == "done"
    assert p.summary()["continuous"] == 3
    assert p.summary()["transferred_bytes"] == size + len(p.bodies[1]) == 25040
    assert p.hits == [(cid(21), 1)] + [(cid(22), i) for i in range(3)]
    (p.root / cid(21) / "0001.png").rename(p.tmp_path / "saved-after-read.png")
    assert p.summary()["state"] == "partial" and p.summary()["continuous"] == 1


def test_manual_queue_cannot_be_replaced_by_budget(plates, monkeypatch):
    p = plates
    monkeypatch.setattr(p.book.manager, "_kick_workers", lambda: None)
    p.book.manager.start(SOURCE, WORK, "手动选择", [cid(24)])
    assert p.client.post(BUDGET, json=p.payload(1000000)).status_code == 409
    assert p.book.manager.status(SOURCE + ":" + WORK)["chapters"] == [cid(24)]


def test_legacy_download_directory_and_incomplete_competing_replicas(plates):
    import json

    p = plates
    legacy = p.book.root / "cache" / SOURCE / WORK
    legacy.mkdir(parents=True, exist_ok=True)
    (legacy / "_info.json").write_text(
        json.dumps({"chapters": [{"id": cid(n), "download_page_count": 3} for n in (20, 21)]})
    )
    (p.root / cid(20)).rename(legacy / cid(20))
    (legacy / cid(21)).mkdir()
    # Both copies of 21 contain page zero, neither contains the missing middle.
    unique = legacy / cid(21) / "0000.png"
    unique.write_bytes(p.bodies[0])
    snapshot = {f: (f.read_bytes(), f.stat().st_mtime_ns) for f in legacy.rglob("*.png")}
    preview = p.summary()
    assert preview["complete"] == [cid(20)]
    assert preview["occupied_bytes"] == 2 * sum(map(len, p.bodies)) - len(p.bodies[1]) + len(p.bodies[0])
    assert p.client.post(BUDGET, json=p.payload(1000000)).status_code == 200
    assert "多个副本" in p.wait()["budget_reason"]
    assert p.hits == [] and not (p.root / cid(20)).exists()
    for f, (original, mtime) in snapshot.items():
        assert f.read_bytes() == original and f.stat().st_mtime_ns == mtime


def test_partially_stored_unknown_chapter_and_explicit_ordinary_window(plates):
    p = plates
    size = sum(map(len, p.bodies))
    assert p.client.post(BUDGET, json=p.payload(2 * size + len(p.bodies[0]) + 777)).status_code == 200
    assert p.wait()["status"] == "stopped"
    summary = p.summary()
    assert summary["continuous"] == 2 and cid(22) not in summary["complete"]
    assert summary["transferred_bytes"] == len(p.bodies[1]) + len(p.bodies[0]) + 777
    first = p.root / cid(22) / "0000.png"
    mtime = first.stat().st_mtime_ns
    p.hits.clear()
    assert p.client.post(SETTING, json={"enabled": True}).json["enabled"]
    assert p.client.post(ADVANCE, json=window(20)).json["state"] == "queued"
    assert p.wait()["status"] == "done"
    assert Counter(p.hits) == Counter([(cid(22), 1), (cid(22), 2)])
    assert first.read_bytes() == p.bodies[0] and first.stat().st_mtime_ns == mtime


def test_publication_refuses_a_concurrently_created_original(tmp_path):
    from engine.manga.reserve_budget import publish_new

    partial = tmp_path / ".survey.part"
    final = tmp_path / "0000.png"
    partial.write_bytes(b"new page")
    final.write_bytes(b"existing only copy")
    with pytest.raises(FileExistsError):
        publish_new(partial, final)
    assert final.read_bytes() == b"existing only copy"


def test_disk_floor_accounts_for_the_allocation_of_a_whole_page(plates, monkeypatch):
    import os

    from engine.manga import reserve_budget

    p = plates
    floor = 100000
    size = len(p.bodies[1])
    block = os.statvfs(p.root).f_frsize
    allocated = (size + block - 1) // block * block
    if allocated == size:
        pytest.skip("样本恰好占满当前文件系统的块")
    monkeypatch.setattr(reserve_budget, "free_bytes", lambda _: floor + allocated - 1)
    assert p.client.post(BUDGET, json=p.payload(1000000, floor)).status_code == 200
    assert "磁盘保留量" in p.wait()["budget_reason"]
    assert p.summary()["continuous"] == 1
    assert p.summary()["transferred_bytes"] == size
    assert not (p.root / cid(21) / "0001.png").exists()


def test_app_storage_alias_counts_the_same_original_once(plates):
    from engine.manga.reserve_budget import Locations, inspect

    p = plates
    alias = p.tmp_path / "app-files-alias"
    alias.symlink_to(p.root.parent, target_is_directory=True)
    real = p.root.resolve() / cid(20)
    report = inspect(alias / WORK, [cid(20)], p.adapter, lambda _: Locations((real,), (real,), real))
    assert report["complete"] == [cid(20)] and report["occupied_bytes"] == sum(map(len, p.bodies))
