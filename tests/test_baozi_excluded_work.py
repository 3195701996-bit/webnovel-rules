import json
import subprocess
import sys
import time
from pathlib import Path

import pytest
from PIL import Image

from engine.manga import baozi
from engine.manga.base import MangaError
from engine.manga.manager import RETIRED_SOURCE_KEYS, local_only_work


CID = "mankexingqitian-zhiyinmanke"
TITLE = "漫客·星期天"


def test_manager_import_does_not_load_adapters_or_site_packages():
    code = ("import sys\n"
            "from engine.manga.manager import local_only_work\n"
            "assert local_only_work('baozi', 'mankexingqitian-zhiyinmanke.html')\n"
            "assert sys.modules.keys().isdisjoint({'engine.manga.baozi', 'lxml', "
            "'engine.manga.source_packages', 'engine.opds', 'requests', 'opencc'})")
    subprocess.run([sys.executable, "-B", "-S", "-c", code], check=True,
                   cwd=Path(__file__).resolve().parents[1])


def test_local_only_work_matches_retired_sources_and_precise_baozi_identity():
    assert all(local_only_work(source, "another") for source in RETIRED_SOURCE_KEYS)
    assert local_only_work("baozi", CID)
    assert local_only_work("baozi", CID + ".html")
    assert not local_only_work("other", CID)
    for key in (CID + "-2", TITLE, "another", None):
        assert not local_only_work("baozi", key)


def test_search_keeps_same_title_and_filters_before_page_limit(monkeypatch):
    ids = [CID, CID + ".html", CID + "-2"] + [f"other-{i}" for i in range(29)]
    page = "".join(f'<div class="comics-card"><a href="/comic/{key}"><h3>{TITLE}</h3></a></div>'
                   for key in ids)
    monkeypatch.setattr(baozi, "_fetch", lambda url: page)
    assert [row.id for row in baozi.Baozi().search(TITLE)] == ids[2:]


@pytest.mark.parametrize("cid", [CID, CID + ".html"])
def test_direct_online_requests_stop_before_fetch(monkeypatch, cid):
    monkeypatch.setattr(baozi, "_fetch", lambda url: pytest.fail(url))
    adapter = baozi.Baozi()
    for operation in (adapter.comic_info, adapter.chapters, lambda key: adapter.images(key, "1")):
        with pytest.raises(MangaError, match="下架"):
            operation(cid)


def test_other_identities_can_still_queue_downloads(monkeypatch):
    from engine.manga.download_manager import DownloadManager

    manager = DownloadManager()
    monkeypatch.setattr(manager, "_kick_workers", lambda: None)
    for source, cid in (("baozi", CID + "-2"), ("other", CID)):
        key, status = manager.start(source, cid, TITLE, chapters=["1"])
        assert status == "queued"
        assert manager.status(key)["chapters"] == ["1"]


def test_old_download_actions_leave_existing_task_and_local_pages_intact(isolated_comic_library, monkeypatch):
    from server import manga_api as api

    client, root = isolated_comic_library
    monkeypatch.setattr(api._manga_dl, "_kick_workers", lambda: pytest.fail("started a worker"))
    path = f"/api/manga/baozi/{CID}"
    base = root / "downloads" / "baozi" / CID
    chapter = base / "1"
    chapter.mkdir(parents=True)
    image = chapter / "0000.png"
    Image.new("RGB", (32, 32), "red").save(image, compress_level=0)
    record = dict(source="baozi", comic_id=CID, title=TITLE, cover="https://old.invalid/cover")
    key = f"baozi:{CID}"
    files = {
        base / "_info.json": dict(record, chapters=[dict(id="1", name="第一话", download_page_count=1),
                                                   dict(id="2", name="第二话")]),
        root / "library.json": [dict(record, status="done", images=1, chapters=1)],
        root / "history.json": {key: dict(title=TITLE, chapter_id="1", idx=0, ts=1)},
        root / "favorites.json": {key: record},
    }
    for file, value in files.items():
        file.write_text(json.dumps(value), encoding="utf-8")
    originals = {file: file.read_bytes() for file in (*files, image)}
    assert client.post(path + "/download", json={"chapters": ["2"]}).status_code == 404
    assert not api._manga_dl.all_tasks()
    task = dict(record, status="paused", chapters=["2"], done=1)
    api._manga_dl._tasks[key] = task.copy()
    assert client.post(path + "/download-new", json={"new_chapters": ["2"]}).status_code == 404
    assert client.post("/api/manga/download/resume", query_string={"source": "baozi", "cid": CID}).status_code == 404
    assert api._manga_dl.status(key) == task
    for query in ("", "?catalog=local"):
        detail = client.get(path + query).get_json()
        assert detail["local_only"] and [row["id"] for row in detail["chapters"]] == ["1"]
        assert not detail["cover"] and not detail["recommend"]
        urls = client.get(path + "/chapter/1/urls" + query).get_json()
        assert urls["count"] == 1 and urls["images"][0]["local"]
        assert client.get(urls["images"][0]["url"]).data == originals[image]
    for endpoint in ("/chapter/2", "/chapter/2/urls", "/chapter/2/img/0",
                     "/chapter/2/proxy?u=https://old.invalid/2", "/cover"):
        assert client.get(path + endpoint).status_code == 404
    assert client.post(path + "/check-update").status_code == 404
    assert client.post("/api/manga/library/check-updates").get_json()["total"] == 0
    assert client.post("/api/manga/favorites/check-updates").get_json()["started"] == 0
    monkeypatch.setattr(api, "_manga_stats_request", lambda *args: None)
    for group, field in (("favorites", "favorites"), ("library", "comics"), ("history", "history")):
        row, = client.get("/api/manga/" + group).get_json()[field]
        assert (row["source"], row["comic_id"]) == ("baozi", CID)
        if group != "history":
            assert not row["cover"]
    assert {file: file.read_bytes() for file in originals} == originals


def test_online_detail_rejects_preexisting_catalog_cache(isolated_comic_library, monkeypatch):
    from server import manga_api as api

    client, root = isolated_comic_library
    monkeypatch.setattr(api, "_manga_adapter", lambda source: baozi.Baozi())
    monkeypatch.setattr(baozi, "_fetch", lambda url: pytest.fail(url))
    cache = root / "_cache" / "baozi" / CID / "_info_full.json"
    cache.parent.mkdir(parents=True)
    cache.write_text(json.dumps(dict(ts=time.time(), data=dict(id=CID, title=TITLE, chapters=[{"id": "7"}]))))
    assert client.get(f"/api/manga/baozi/{CID}").status_code == 404


def test_source_image_rebuild_keeps_local_only_editions(isolated_comic_library, monkeypatch):
    from server import manga_api as api

    client, root = isolated_comic_library
    monkeypatch.setattr(api, "_manga_read_adapter", lambda source: baozi.Baozi())
    images = []
    for cid in (CID, CID + ".html", CID + "-2"):
        path = root / "downloads" / "baozi" / cid / "1" / "0000.png"
        path.parent.mkdir(parents=True)
        Image.new("RGB", (8, 8)).save(path)
        images.append(path)
    data = images[0].read_bytes()
    result = client.post("/api/manga/baozi/rebuild-images?all=1").get_json()
    assert result["removed_files"] == 1 and not images[2].exists()
    assert all(path.read_bytes() == data for path in images[:2])


def test_bulk_download_from_old_update_index_creates_no_task_or_favorite(isolated_comic_library, monkeypatch):
    from server import manga_api as api

    client, root = isolated_comic_library
    old = dict(source="baozi", title=TITLE, ts=time.time(), missing=["7"])
    monkeypatch.setattr(api, "_mcache", {("baozi", CID): old})
    monkeypatch.setattr(api, "_manga_check_state", dict(running=False, batch_id="test", finished_at=time.time()))
    result = client.post("/api/manga/check-updates-download").get_json()
    assert not api._manga_dl.all_tasks()
    assert (result["started"], (root / "favorites.json").exists()) == (0, False)
