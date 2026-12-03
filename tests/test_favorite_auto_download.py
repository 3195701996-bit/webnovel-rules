"""#019. Exercise Flask, the favorite checker, disk scans and the persistent queue offline."""

import io
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from engine.manga.base import Chapter, ComicDetails, MangaAdapter

SOURCE = "baozi"
BOOK = "survey-atlas"
OTHER = "survey-notebook"
FAVORITES = "/api/manga/favorites"
CHECK = FAVORITES + "/check-updates"
SCHEMA = {"enabled": bool, "available": bool, "baseline_pending": bool, "pending_count": int, "last_error": str}


def json_ok(response):
    assert response.status_code == 200, (response.request.path, response.status_code, response.get_json())
    return response.get_json()


def setting_path(book=BOOK, source=SOURCE):
    return f"{FAVORITES}/{source}/{book}/auto-download"


def assert_state(body, **expected):
    for key, kind in SCHEMA.items():
        assert type(body[key]) is kind, (key, body)
    assert body["pending_count"] >= 0
    for key, value in expected.items():
        assert body[key] == value, (key, body)
    return body


def save_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class SurveyCatalog(MangaAdapter):
    """A self-authored source with controllable chapter identity and response timing."""
    key = SOURCE
    name = "测绘手记"

    def __init__(self):
        super().__init__()
        self.books = {
            BOOK: [Chapter("origin", "第1话 原点"), Chapter("ridge", "第2话 山脊")],
            OTHER: [Chapter("index", "材料索引")],
        }
        self.requests = []

    def comic_info(self, cid):
        self.requests.append(cid)
        return ComicDetails(cid, self.name, chapters=list(self.books[cid]))

    def images(self, cid, chapter_id):
        return [f"https://survey.invalid/{cid}/{chapter_id}.png"]


class Shelf:
    def __init__(self, client, catalog, manager, root):
        self.client = client
        self.catalog = catalog
        self.manager = manager
        self.root = root
        self.rows = catalog.books[BOOK]

    def follow(self, book=BOOK):
        assert json_ok(self.client.post(FAVORITES, json={
            "source": SOURCE, "comic_id": book, "title": "测绘手记"}))["ok"]

    def state(self, book=BOOK, source=SOURCE, **expected):
        return assert_state(json_ok(self.client.get(setting_path(book, source))), **expected)

    def toggle(self, enabled, book=BOOK, **expected):
        return assert_state(json_ok(self.client.post(setting_path(book), json={"enabled": enabled})),
                            available=True, enabled=enabled, **expected)

    def wait(self):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            status = json_ok(self.client.get(CHECK + "/status"))
            if not status["running"]:
                return status
            time.sleep(.005)
        pytest.fail("收藏检查未结束")

    def check(self, book=BOOK, *, count=1, failed=0):
        path = CHECK if book is None else f"{CHECK}/{SOURCE}/{book}"
        assert json_ok(self.client.post(path))["started"] == count
        status = self.wait()
        assert (status["checked"], status["succeeded"], status["failed"]) == (count, count - failed, failed), status

    def baseline(self):
        self.follow()
        self.toggle(True, baseline_pending=True, pending_count=0)
        self.check()
        self.state(enabled=True, baseline_pending=False, pending_count=0)
        assert not self.manager.all_tasks()

    def task(self, book=BOOK):
        return json_ok(self.client.get("/api/manga/download/status",
                                       query_string={"source": SOURCE, "cid": book}))

    def selected(self, *ids):
        task = self.task()
        assert task["status"] == "queued", task
        assert task["chapters"] == list(ids), task
        assert not task.get("pending_chapters"), task

    def manual_task(self, *, pause=False):
        assert json_ok(self.client.post(f"/api/manga/{SOURCE}/{BOOK}/download", json={"chapters": ["origin"]}))["ok"]
        if pause:
            assert json_ok(self.client.post("/api/manga/download/pause",
                                            query_string={"source": SOURCE, "cid": BOOK}))["ok"]
        task = self.task()
        assert task["status"] == ("paused" if pause else "queued")
        return task

    def drop_task(self):
        assert json_ok(self.client.delete(f"/api/tasks/manga_{SOURCE}:{BOOK}"))["ok"]
        assert self.task()["status"] == "idle"


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    from app import app
    from engine.manga import download_manager as dm
    from server import manga_api, novel_api, state

    root = tmp_path / "manga"
    root.mkdir()
    paths = {"MANGA_DIR": root, "MANGA_FAV_FILE": root / "_favorites.json",
                 "MANGA_LIBRARY_FILE": root / "_library.json", "MANGA_HISTORY_FILE": root / "_history.json",
                 "MANGA_CACHE_DIR": root / "_cache", "MANGA_STATE_DIR": root / "_state",
                 "MANGA_DOWNLOADS_DIR": root / "downloads"}
    manager = dm.DownloadManager(state_file=str(root / "_tasks.json"))
    manager.configure(cache_root=str(paths["MANGA_CACHE_DIR"]), state_dir=str(paths["MANGA_STATE_DIR"]),
                      library_file=str(paths["MANGA_LIBRARY_FILE"]), downloads_root=str(paths["MANGA_DOWNLOADS_DIR"]))
    for module in (manga_api, state):
        for name, path in paths.items():
            if hasattr(module, name):
                monkeypatch.setattr(module, name, str(path))
        monkeypatch.setattr(module, "_manga_dl", manager)
    monkeypatch.setattr(novel_api, "_manga_dl", manager)
    # Leave start/save/pause and the checker thread real. Zero slots keeps tasks observable.
    monkeypatch.setattr(dm, "MAX_PARALLEL", 0)
    catalog = SurveyCatalog()
    manager._adapter_pool = {SOURCE: catalog}
    monkeypatch.setattr(state, "_manga_adapter_instances", {SOURCE: catalog})
    monkeypatch.setattr(state, "_manga_chapters_cache", {})
    return Shelf(app.test_client(), catalog, manager, root)


def test_legacy_favorite_requires_a_successful_post_enable_baseline(shelf):
    fav = shelf.root / "_favorites.json"
    save_json(fav, {f"{SOURCE}:{BOOK}": {"title": "旧版测绘册", "ts": 123, "unread_count": 17}})
    shelf.check()
    shelf.rows.append(Chapter("backlog", "旧版增页"))
    shelf.check()
    assert shelf.catalog.requests == [BOOK, BOOK]
    assert not shelf.manager.all_tasks()
    shelf.state(available=True, enabled=False, baseline_pending=False, pending_count=0)
    shelf.toggle(True, baseline_pending=True, pending_count=0)
    # Even a complete pre-existing catalog and a positive inbox delta cannot satisfy this baseline.
    saved = list(shelf.rows)
    shelf.rows.clear()
    shelf.check(failed=1)
    shelf.state(enabled=True, baseline_pending=True, pending_count=0)
    assert not shelf.manager.all_tasks()
    shelf.rows.extend([*saved, Chapter("between", "启用后首次见到的底图")])
    shelf.check()
    shelf.state(baseline_pending=False, pending_count=0)
    shelf.toggle(True, baseline_pending=False, pending_count=0)
    assert not shelf.manager.all_tasks()
    shelf.rows.append(Chapter("new-sheet", "新测图幅"))
    shelf.check()
    shelf.selected("new-sheet")


def test_only_first_unambiguous_ids_including_extras_enter_the_queue(shelf, monkeypatch):
    calls = []
    dispatch = shelf.manager.start_new_chapters

    def observe(source, comic_id, title, chapters, cover=""):
        assert isinstance(chapters, list) and all(isinstance(ch, str) for ch in chapters)
        calls.append((source, comic_id, chapters.copy()))
        return dispatch(source, comic_id, title, chapters, cover)

    monkeypatch.setattr(shelf.manager, "start_new_chapters", observe)
    shelf.baseline()
    shelf.rows[:] = [
        Chapter("origin", "更名的原点"), Chapter("ridge-v2", "第2话 山脊"),
        Chapter("bonus", "夏季补测", "番外"), Chapter("next", "第4话 水准"), Chapter("main", "第3话 界桩"),
        Chapter("a", "同号附图"), Chapter("b", "同号附图"),
    ]
    shelf.check()
    shelf.selected("main", "next", "bonus")
    assert calls == [(SOURCE, BOOK, ["main", "next", "bonus"])]
    shelf.state(pending_count=0, last_error="")
    shelf.drop_task()
    shelf.check()
    assert not shelf.manager.all_tasks(), "移除已入队任务后，重复检查又提交了相同章节"
    # The missing ID returns, even after its entire group disappeared for a round.
    shelf.rows[:] = [Chapter("origin", "更名的原点")]
    shelf.check()
    shelf.rows.extend([Chapter("ridge", "第2话 山脊"), Chapter("main", "界桩修订"),
                       Chapter("bonus", "夏季补测", "番外"), Chapter("a", "同号附图")])
    shelf.check()
    assert not shelf.manager.all_tasks()


def test_on_disk_and_other_favorites_are_excluded(shelf):
    shelf.follow(OTHER)
    shelf.baseline()
    shelf.catalog.books[OTHER].append(Chapter("other-new", "另册附图"))
    shelf.rows.extend([Chapter("printed", "已印图页"), Chapter("needed", "待印图页")])
    book_dir = shelf.root / "downloads" / SOURCE / BOOK
    page = book_dir / "printed" / "0000.png"
    page.parent.mkdir(parents=True)
    Image.new("RGB", (32, 32), (18, 94, 47)).save(page, compress_level=0)
    save_json(book_dir / "_info.json", {"chapters": [{"id": "printed", "name": "已印图页", "download_page_count": 1}]})
    shelf.check(None, count=2)
    shelf.selected("needed")
    assert shelf.task(OTHER)["status"] == "idle"
    shelf.state(OTHER, available=True, enabled=False, pending_count=0)
    shelf.drop_task()
    page.unlink()
    shelf.check()
    assert not shelf.manager.all_tasks(), "删除本地媒体或任务记录不能将已见章节变为新章"


@pytest.mark.parametrize("pause", [True, False], ids=["paused", "busy"])
def test_existing_download_is_owned_by_download_page_and_retry_waits_for_check(shelf, pause):
    shelf.baseline()
    before = shelf.manual_task(pause=pause)
    shelf.rows.append(Chapter("later", "界址草图"))
    shelf.check()
    shelf.state(enabled=True, pending_count=1)
    assert shelf.task() == before
    shelf.check()
    shelf.state(pending_count=1)
    assert shelf.task() == before
    shelf.drop_task()
    shelf.state(pending_count=1)
    assert shelf.task()["status"] == "idle"
    shelf.check()
    shelf.selected("later")
    shelf.state(pending_count=0, last_error="")


def test_switch_off_keeps_existing_task_and_reselect_does_not_backfill(shelf):
    shelf.baseline()
    shelf.rows.append(Chapter("queued", "已排图幅"))
    shelf.check()
    shelf.selected("queued")
    before = shelf.task()
    shelf.toggle(False, baseline_pending=False, pending_count=0)
    assert shelf.task() == before
    shelf.rows.append(Chapter("while-off", "停用期间增补"))
    shelf.check()
    assert shelf.task() == before
    shelf.drop_task()
    shelf.toggle(True, baseline_pending=True)
    shelf.rows.append(Chapter("baseline-only", "重选时已有图幅"))
    shelf.check()
    assert not shelf.manager.all_tasks()
    shelf.rows.append(Chapter("after", "复测新图"))
    shelf.check()
    shelf.selected("after")


@pytest.mark.parametrize("source,book", [
    (SOURCE, OTHER), ("peppercarrot", "survey-retired"),
    (SOURCE, "mankexingqitian-zhiyinmanke"), ("survey-removed-source", "orphaned-atlas"),
    ("local_cbz", "survey-import"),
], ids=["unfollowed", "retired-source", "retired-work", "unregistered-source", "local-import"])
def test_unavailable_editions_cannot_be_armed(shelf, source, book):
    if book == OTHER:
        # A library entry and a history entry still do not confer favorite membership.
        row = {"source": source, "comic_id": book, "title": "离线测绘集"}
        save_json(shelf.root / "_library.json", [row])
        save_json(shelf.root / "_history.json", {f"{source}:{book}": dict(row, chapter_id="index")})
    else:
        save_json(shelf.root / "_favorites.json", {f"{source}:{book}": {"title": "归档测绘集", "ts": 12}})
    shelf.state(book, source, available=False, enabled=False, pending_count=0)
    response = shelf.client.post(setting_path(book, source), json={"enabled": True})
    assert response.status_code == 409, response.get_json()
    shelf.state(book, source, available=False, enabled=False, pending_count=0)
    json_ok(shelf.client.post(CHECK))
    shelf.wait()
    assert not shelf.catalog.requests and not shelf.manager.all_tasks()


def test_corrupt_favorite_store_is_preserved_and_cannot_enqueue(shelf):
    shelf.baseline()
    path = shelf.root / "_favorites.json"
    good = path.read_bytes()
    damaged = b'{"incomplete":'
    path.write_bytes(damaged)
    shelf.rows.append(Chapter("recovered", "修复后增页"))
    assert shelf.client.post(CHECK).status_code == 503
    for response in (shelf.client.get(setting_path()),
                     shelf.client.post(setting_path(), json={"enabled": False})):
        assert response.status_code == 503, response.get_json()
    assert path.read_bytes() == damaged
    assert not shelf.manager.all_tasks()
    path.write_bytes(good)
    shelf.check()
    shelf.selected("recovered")


@pytest.mark.parametrize("refollow", [True, False], ids=["remove-and-refollow", "switch-off"])
def test_inflight_check_cannot_enqueue_after_consent_is_revoked(shelf, monkeypatch, refollow):
    shelf.baseline()
    shelf.rows.append(Chapter("inflight", "途中增图"))
    entered, release = threading.Event(), threading.Event()
    original = shelf.catalog.comic_info

    def delayed(cid):
        detail = original(cid)
        entered.set()
        assert release.wait(6)
        return detail

    monkeypatch.setattr(shelf.catalog, "comic_info", delayed)
    assert json_ok(shelf.client.post(CHECK))["started"] == 1
    try:
        assert entered.wait(5), "检查线程未到达自制目录"
        assert json_ok(shelf.client.post(CHECK))["already_running"]
        if refollow:
            assert json_ok(shelf.client.delete(f"{FAVORITES}/{SOURCE}/{BOOK}"))["ok"]
            shelf.follow()
        else:
            shelf.toggle(False)
    finally:
        release.set()
        shelf.wait()
    shelf.state(enabled=False, pending_count=0)
    assert not shelf.manager.all_tasks()
    shelf.toggle(True, baseline_pending=True)
    shelf.check()
    assert not shelf.manager.all_tasks()
    shelf.rows.append(Chapter("valid", "重选后的新图"))
    shelf.check()
    shelf.selected("valid")


def _verify_cold_retry():
    """Run in a fresh interpreter against the pytest case's temporary WR_DATA_DIR."""
    from app import app
    from engine.manga import download_manager as dm
    from server import state

    dm.MAX_PARALLEL = 0
    catalog = SurveyCatalog()
    catalog.books[BOOK].append(Chapter("survive", "跨进程图幅"))
    state._manga_adapter_instances = {SOURCE: catalog}
    state._manga_dl.load()
    shelf = Shelf(app.test_client(), catalog, state._manga_dl, Path(state.MANGA_DIR))
    shelf.state(enabled=True, available=True, baseline_pending=False, pending_count=1)
    assert shelf.task()["status"] == "paused"
    shelf.drop_task()
    shelf.check()
    shelf.selected("survive")
    shelf.state(pending_count=0)
    shelf.drop_task()
    shelf.check()
    assert not shelf.manager.all_tasks()


def test_preference_baseline_and_deferred_id_survive_a_process_restart(shelf):
    shelf.baseline()
    shelf.manual_task(pause=True)
    shelf.rows.append(Chapter("survive", "跨进程图幅"))
    shelf.check()
    shelf.state(pending_count=1)
    cold_process(shelf.root.parent, "_verify_cold_retry")


def cold_process(data, function, *args, profile="desktop"):
    sources = data / "empty-sources"
    sources.mkdir(parents=True)
    env = dict(os.environ, WR_DATA_DIR=str(data), WR_SOURCES_DIR=str(sources), WR_PROFILE=profile,
               WR_DISABLE_BACKGROUND="1", WR_DEFER_INIT="1")
    child = subprocess.run(
        [sys.executable, "-c", "import runpy, sys; runpy.run_path(sys.argv[1])[sys.argv[2]](*sys.argv[3:])",
         str(Path(__file__).resolve()), function, *args],
        cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=20, check=False)
    assert child.returncode == 0, child.stdout + child.stderr


def test_download_worker_writes_only_new_survey_pages(shelf, monkeypatch):
    from engine.manga import download_manager as dm
    from engine.manga import downloader
    from server import state

    buf = io.BytesIO()
    Image.new("RGB", (48, 48), (71, 162, 104)).save(buf, format="PNG", compress_level=0)
    png = buf.getvalue()
    requested = []

    def local_image(url, headers, timeout, **kwargs):
        requested.append(url)
        return SimpleNamespace(status_code=200, headers={"Content-Type": "image/png"}, content=png)

    monkeypatch.setattr(downloader, "fetch_image_checked", local_image)
    monkeypatch.setattr(dm, "library_change_hook", None)
    monkeypatch.setattr(state, "_CHAPTER_IMAGES_CACHE", {})
    shelf.baseline()
    shelf.rows.extend([Chapter("contour", "第3话 等高线"), Chapter("inset", "附测小图", "番外")])
    monkeypatch.setattr(dm, "MAX_PARALLEL", 1)
    shelf.check()
    deadline = time.monotonic() + 6
    task = shelf.task()
    while task["status"] in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(.01)
        task = shelf.task()
    assert task["status"] == "done", task
    monkeypatch.setattr(dm, "MAX_PARALLEL", 0)
    chapter_ids = ["contour", "inset"]
    assert sorted(requested) == [f"https://survey.invalid/{BOOK}/{cid}.png" for cid in chapter_ids]
    base = shelf.root / "downloads" / SOURCE / BOOK
    assert sorted(p.name for p in base.iterdir() if p.is_dir()) == chapter_ids
    for cid in chapter_ids:
        assert (base / cid / "0000.png").read_bytes() == png
    shelf.check()
    assert shelf.task() == task
    assert len(requested) == len(chapter_ids)


def test_concurrent_switches_preserve_both_favorites(shelf):
    shelf.follow()
    shelf.follow(OTHER)
    gate = threading.Barrier(2)

    def enable(book):
        client = shelf.client.application.test_client()
        gate.wait(timeout=5)
        body = json_ok(client.post(setting_path(book), json={"enabled": True}))
        assert_state(body, available=True, enabled=True, baseline_pending=True)

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(enable, (BOOK, OTHER)))
    shelf.check(None, count=2)
    assert not shelf.manager.all_tasks()
    for book in (BOOK, OTHER):
        shelf.state(book, available=True, enabled=True, baseline_pending=False)
        shelf.catalog.books[book].append(Chapter("parallel", "各册的新图幅"))
    shelf.check(None, count=2)
    for book in (BOOK, OTHER):
        task = shelf.task(book)
        assert task["status"] == "queued"
        assert task["chapters"] == ["parallel"]


def test_disable_discards_pending_even_after_download_page_removes_blocker(shelf):
    shelf.baseline()
    before = shelf.manual_task(pause=True)
    shelf.rows.append(Chapter("deferred", "暂停期间新图"))
    shelf.check()
    shelf.state(pending_count=1)
    shelf.toggle(False, pending_count=0, baseline_pending=False)
    assert shelf.task() == before
    shelf.drop_task()
    shelf.check()
    assert not shelf.manager.all_tasks()
    shelf.toggle(True, baseline_pending=True)
    shelf.check()
    shelf.check()
    shelf.state(pending_count=0, baseline_pending=False)
    assert not shelf.manager.all_tasks()


def test_retry_after_task_write_failure_preserves_exact_chapters(shelf, monkeypatch):
    from engine.manga import download_manager as dm

    shelf.baseline()
    shelf.rows.append(Chapter("write-retry", "断盘后续测"))
    write = dm.atomic_write

    def fail_task_write(path, data, *args, **kwargs):
        if Path(path) == shelf.root / "_tasks.json":
            raise OSError("自制队列写盘失败")
        return write(path, data, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(dm, "atomic_write", fail_task_write)
        shelf.check()
        assert shelf.state(pending_count=1)["last_error"]
        assert not shelf.manager.all_tasks()
    shelf.state(pending_count=1)
    assert not shelf.manager.all_tasks()
    shelf.check()
    shelf.selected("write-retry")
    shelf.state(pending_count=0, last_error="")


def enable_sidefile(shelf, book):
    json_files = set(shelf.root.rglob("*.json"))
    shelf.toggle(True, book, baseline_pending=True)
    path, = set(shelf.root.rglob("*.json")) - json_files
    return path


def test_corrupt_policy_and_per_subscription_cleanup(shelf):
    for book in (BOOK, OTHER):
        shelf.follow(book)
    shelf.check(None, count=2)
    first = enable_sidefile(shelf, BOOK)
    second = enable_sidefile(shelf, OTHER)
    shelf.check(None, count=2)
    first_data, second_data = first.read_bytes(), second.read_bytes()
    first.write_bytes(b'{"damaged":')
    assert shelf.client.get(setting_path()).status_code == 503
    assert shelf.client.post(setting_path(), json={"enabled": True}).status_code == 503
    shelf.rows.append(Chapter("uncertain", "故障期间采样"))
    assert json_ok(shelf.client.post(f"{CHECK}/{SOURCE}/{BOOK}"))["started"] == 1
    shelf.wait()
    assert not shelf.manager.all_tasks()
    assert second.read_bytes() == second_data
    shelf.state(OTHER, enabled=True, baseline_pending=False, pending_count=0)
    first.write_bytes(first_data)
    shelf.toggle(False, pending_count=0)
    assert not first.exists() and second.read_bytes() == second_data
    assert json_ok(shelf.client.delete(f"{FAVORITES}/{SOURCE}/{OTHER}"))["ok"]
    assert not second.exists()
    shelf.state(OTHER, available=False, enabled=False)


def _verify_transport(expected):
    from app import app
    from engine.manga import download_manager as dm
    from server import state

    dm.MAX_PARALLEL = 0
    catalog = SurveyCatalog()
    state._manga_adapter_instances = {"copymanga": catalog, "copymanga_web": catalog}
    client = app.test_client()
    shelf = Shelf(client, catalog, state._manga_dl, Path(state.MANGA_DIR))
    assert json_ok(client.post(FAVORITES, json={"source": "copymanga_web", "comic_id": BOOK, "title": catalog.name}))["ok"]
    assert_state(json_ok(client.post(setting_path(BOOK, "copymanga"), json={"enabled": True})), baseline_pending=True)
    shelf.check(None)
    shelf.rows.append(Chapter("channel", "第3话 渠道勘测"))
    shelf.check(None)
    tasks = shelf.manager.all_tasks()
    assert list(tasks) == [f"{expected}:{BOOK}"], tasks
    assert tasks[f"{expected}:{BOOK}"]["chapters"] == ["channel"]


@pytest.mark.parametrize("profile,expected", [("desktop", "copymanga_web"), ("mobile", "copymanga")])
def test_handoff_uses_favorites_transport_for_current_profile(tmp_path, profile, expected):
    cold_process(tmp_path, "_verify_transport", expected, profile=profile)


def _verify_import_without_policy(bundle):
    from app import app

    client = app.test_client()
    preview = json_ok(client.post("/api/transfer/import", data=Path(bundle).read_bytes()))
    assert "favorite" in preview["records"]
    result = client.post("/api/transfer/import/" + preview["token"], json={"revision": preview["revision"]})
    assert json_ok(result)["ok"]
    assert_state(json_ok(client.get(setting_path())), available=True, enabled=False,
                 baseline_pending=False, pending_count=0)


def test_single_book_transfer_restores_favorite_without_local_policy(shelf):
    shelf.baseline()
    root = shelf.root / "downloads" / SOURCE / BOOK
    (root / "origin").mkdir(parents=True)
    save_json(root / "_info.json", {"title": "测绘手记", "chapters": [{"id": "origin", "name": "第1话 原点"}]})
    Image.new("RGB", (32, 32), "green").save(root / "origin" / "0000.png", compress_level=0)
    shelf.manual_task(pause=True)
    shelf.rows.append(Chapter("private", "仅源设备待下载"))
    shelf.check()
    shelf.state(enabled=True, pending_count=1)
    query = {"kind": "manga", "key": BOOK, "source": SOURCE}
    preview = json_ok(shelf.client.get("/api/transfer/preview", query_string=query))
    exported = shelf.client.get("/api/transfer/export", query_string={**query, "revision": preview["revision"]})
    assert exported.status_code == 200, exported.get_json()
    bundle = shelf.root.parent / "survey.wnbook"
    bundle.write_bytes(exported.data)
    exported.close()
    cold_process(shelf.root.parent / "receiver", "_verify_import_without_policy", str(bundle))
    shelf.state(enabled=True, pending_count=1)


def test_disabling_damaged_policy_reports_503_and_preserves_evidence(shelf):
    shelf.follow()
    shelf.check()
    sidefile = enable_sidefile(shelf, BOOK)
    damaged = b'{"baseline_pending":'
    sidefile.write_bytes(damaged)
    response = shelf.client.post(setting_path(), json={"enabled": False})
    assert (response.status_code, sidefile.exists()) == (503, True), response.get_json()
    assert sidefile.read_bytes() == damaged


def test_conflicting_names_for_one_new_id_are_not_an_unambiguous_download(shelf):
    shelf.baseline()
    shelf.rows.extend([Chapter("collision", "第3话 第三测点"), Chapter("collision", "第四测点草图"),
                       Chapter("clear", "第5话 独立附图")])
    shelf.check()
    shelf.selected("clear")


def test_baseline_id_does_not_become_new_after_damaged_snapshot_and_group_recovery(shelf):
    from server import manga_inbox

    shelf.baseline()
    ridge = shelf.rows.pop()
    shelf.check()
    assert not shelf.manager.all_tasks()
    favorites = shelf.root / "_favorites.json"
    token = json.loads(favorites.read_bytes())[f"{SOURCE}:{BOOK}"]["inbox_subscription"]
    snapshot = manga_inbox.snapshot_path(favorites, SOURCE, BOOK, token)
    snapshot.write_bytes(b'{"broken":')
    shelf.check()
    assert not shelf.manager.all_tasks()
    shelf.rows.extend([ridge, Chapter("fresh", "第3话 首测新图")])
    shelf.check()
    shelf.selected("fresh")


def test_retry_rechecks_on_disk_and_same_name_before_enqueuing(shelf):
    shelf.baseline()
    shelf.manual_task(pause=True)
    printed = Chapter("printed", "已印测页")
    uncertain = Chapter("uncertain", "同号测页")
    shelf.rows.extend([printed, uncertain, Chapter("ready", "唯一测页")])
    shelf.check()
    shelf.state(pending_count=3)
    shelf.drop_task()
    base = shelf.root / "downloads" / SOURCE / BOOK
    (base / printed.id).mkdir(parents=True)
    Image.new("RGB", (32, 32), "blue").save(base / printed.id / "0000.png", compress_level=0)
    save_json(base / "_info.json", {"chapters": [{"id": printed.id, "name": printed.name, "download_page_count": 1}]})
    shelf.rows.append(Chapter("different-id", uncertain.name))
    shelf.check()
    shelf.selected("ready")
    shelf.state(pending_count=0)


def test_renaming_then_reissuing_an_old_number_does_not_download_the_duplicate(shelf):
    shelf.rows[:] = [Chapter("first-print", "第041話")]
    shelf.baseline()
    shelf.rows[:] = [Chapter("first-print", "特刊 第41话")]
    shelf.check()
    shelf.rows.extend([Chapter("reprint", "第41话"), Chapter("new-release", "第42话")])
    shelf.check()
    shelf.selected("new-release")


def test_download_completion_preserves_subscription_and_honors_later_unfollow(shelf, monkeypatch):
    from server import state

    monkeypatch.setattr(state, "MANGA_LIBRARY_STATS_FILE", str(shelf.root / "_stats.json"))
    monkeypatch.setattr(state, "_manga_lib_stats", {})
    monkeypatch.setattr(state, "_manga_stats_pending", set())
    monkeypatch.setattr(state, "_manga_lib_rev", 0)
    shelf.baseline()
    path = shelf.root / "_favorites.json"
    prior = path.read_bytes()
    save_json(shelf.root / "_library.json", [{"source": SOURCE, "comic_id": BOOK, "title": "测绘手记"}])
    state._manga_stats_note_change(SOURCE, BOOK)
    assert path.read_bytes() == prior
    shelf.state(enabled=True, baseline_pending=False)
    assert json_ok(shelf.client.delete(f"{FAVORITES}/{SOURCE}/{BOOK}"))["ok"]
    state._manga_stats_note_change(SOURCE, BOOK)
    shelf.state(available=False, enabled=False)
