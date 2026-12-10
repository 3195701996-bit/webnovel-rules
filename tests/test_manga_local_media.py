"""Management inventories must not weaken the complete-only local reader."""
import json
import threading

import pytest


@pytest.fixture
def media_env(tmp_path, monkeypatch):
    import app
    import server.manga_api as api
    import server.state as state
    downloads, cache = tmp_path / "downloads", tmp_path / "cache"
    for module in (api, state):
        monkeypatch.setattr(module, "MANGA_DOWNLOADS_DIR", str(downloads))
        monkeypatch.setattr(module, "MANGA_CACHE_DIR", str(cache))
    def no_adapter(*args, **kwargs):
        raise AssertionError("local media management must not call adapters")
    monkeypatch.setattr(api, "_manga_adapter", no_adapter)
    monkeypatch.setattr(api, "_manga_stats_request", lambda *args: None)
    from engine.manga.download_manager import DownloadManager
    monkeypatch.setattr(api, "_manga_dl", DownloadManager())
    return app.app.test_client(), downloads, cache


def page(path):
    path.mkdir(parents=True)
    (path / "0000.jpg").write_bytes(b"\xff\xd8\xff" + b"x" * 2048)


def test_inventory_includes_partial_volume_without_promoting_it(media_env):
    client, downloads, _ = media_env
    base = downloads / "mangadex" / "local-inventory"
    page(base / "partial-volume")
    page(base / "complete-chapter")
    manifest = base / "_info.json"
    manifest.write_text(json.dumps({"chapters": [
        {"id": "complete-chapter", "name": "第02话", "download_page_count": 1},
        {"id": "partial-volume", "name": "第01卷", "download_page_count": 3},
        {"id": "not-downloaded", "name": "第03话"},
    ]}), encoding="utf-8")
    before = {p: p.read_bytes() for p in base.rglob("*") if p.is_file()}
    response = client.get("/api/manga/mangadex/local-inventory/local-media")
    assert response.status_code == 200
    result = response.get_json()
    assert result["ok"] and result["local_only"] and result["count"] == 2
    assert result["media"] == [
        {"id": "partial-volume", "name": "第01卷", "group": "", "downloaded": False, "partial": True},
        {"id": "complete-chapter", "name": "第02话", "group": "", "downloaded": True, "partial": False},
    ]
    assert {p: p.read_bytes() for p in base.rglob("*") if p.is_file()} == before
    import server.state as state
    assert "partial-volume" not in state._scan_downloaded_chapters("mangadex", "local-inventory")


def test_inventory_excludes_read_only_cache_and_preserves_same_name_ids(media_env):
    client, downloads, cache = media_env
    base = downloads / "copymanga" / "same-name"
    for chapter_id in ("old-id", "new-id"):
        page(base / chapter_id)
    (base / "_info.json").write_text(json.dumps({"chapters": [
        {"id": "old-id", "name": "第41話", "local_archive": True},
        {"id": "new-id", "name": "第41話"},
    ]}), encoding="utf-8")
    page(cache / "copymanga" / "same-name" / "read-only-cache")
    result = client.get("/api/manga/copymanga/same-name/local-media").get_json()
    assert {row["id"] for row in result["media"]} == {"old-id", "new-id"}
    assert all(row["downloaded"] and not row["partial"] for row in result["media"])


def test_empty_inventory_stays_empty_without_network(media_env):
    client, _, _ = media_env
    result = client.get("/api/manga/mangadex/no-media/local-media")
    assert result.status_code == 200
    assert result.get_json()["media"] == []
    assert result.get_json()["count"] == 0


def test_local_detail_without_adapter_or_downloads_is_an_empty_offline_catalog(media_env, monkeypatch):
    client, _, _ = media_env
    import server.manga_api as api
    monkeypatch.setattr(api, "_manga_adapter", lambda source: None)
    response = client.get("/api/manga/copymanga/removed-local?catalog=local")
    assert response.status_code == 200
    result = response.get_json()
    assert result["local_only"] is True
    assert result["chapters"] == result["volumes"] == result["downloaded"] == []
    assert result["source"] == "copymanga" and result["comic_id"] == "removed-local"
    assert result["source_name"]
    assert client.get("/api/manga/copymanga/removed-local").status_code == 404


def test_large_local_detail_reuses_verified_media_without_reopening_images(media_env, monkeypatch):
    client, downloads, _ = media_env
    import server.state as state
    base = downloads / "mangadex" / "long-local-detail"
    rows = []
    for index in range(300):
        chapter_id = f"chapter-{index:04d}"
        page(base / chapter_id)
        rows.append({"id": chapter_id, "name": f"第{index + 1}话", "download_page_count": 1})
    (base / "_info.json").write_text(json.dumps({"title": "长本地目录", "chapters": rows}))
    original = state._is_manga_image_file
    checks = []
    def check(path):
        checks.append(str(path))
        return original(path)
    monkeypatch.setattr(state, "_is_manga_image_file", check)
    url = "/api/manga/mangadex/long-local-detail?catalog=local"
    first = client.get(url)
    assert first.status_code == 200
    assert len(first.get_json()["chapters"]) == 300
    assert len(checks) == 300
    checks.clear()
    second = client.get(url)
    assert second.status_code == 200
    assert second.get_json()["chapters"] == first.get_json()["chapters"]
    assert len(second.get_json()["downloaded"]) == 300
    assert checks == []  # 详情装饰/续读/部分下载计算均不得再次逐页核验


def test_legacy_alias_media_is_visible_with_exact_disk_identity(media_env):
    client, downloads, _ = media_env
    base = downloads / "copymanga_web" / "legacy-local"
    page(base / "legacy-uuid")
    (base / "_info.json").write_text(json.dumps({"chapters": [
        {"id": "legacy-uuid", "name": "第09话"},
    ]}), encoding="utf-8")
    result = client.get("/api/manga/copymanga/legacy-local/local-media").get_json()
    assert result["media"] == [
        {"id": "legacy-uuid", "name": "第09话", "group": "", "downloaded": True, "partial": False},
    ]


def test_broken_manifest_does_not_hide_proven_download_files(media_env):
    client, downloads, _ = media_env
    base = downloads / "mangadex" / "broken-manifest"
    page(base / "known-disk-id")
    (base / "_info.json").write_text("{broken", encoding="utf-8")
    result = client.get("/api/manga/mangadex/broken-manifest/local-media").get_json()
    assert result["media"][0]["id"] == "known-disk-id"
    assert result["media"][0]["name"] == "known-disk-id"
    assert result["media"][0]["downloaded"]
    assert "path" not in result["media"][0]


@pytest.mark.parametrize("selected,kept", [("old-id", "new-id"), ("new-id", "old-id")])
def test_exact_disk_delete_never_expands_by_same_name_across_alias_roots(media_env, selected, kept):
    client, downloads, _ = media_env
    paths = {}
    for source, chapter_id in (("copymanga", "old-id"), ("copymanga_web", "new-id")):
        base = downloads / source / "twins"
        paths[chapter_id] = base / chapter_id
        page(paths[chapter_id])
        (base / "_info.json").write_text(json.dumps({"chapters": [
            {"id": chapter_id, "name": "第41話", "local_archive": chapter_id == "old-id"},
        ]}), encoding="utf-8")
    kept_page = paths[kept] / "0000.jpg"
    before = kept_page.read_bytes()
    response = client.post("/api/manga/copymanga/twins/chapters/delete",
                           json={"chapter_ids": [selected], "identity_mode": "disk"})
    assert response.status_code == 200
    assert response.get_json()["identity_mode"] == "disk"
    assert response.get_json()["deleted"] == 1
    assert response.get_json()["missing"] == 0
    assert not paths[selected].exists()
    assert kept_page.read_bytes() == before


@pytest.mark.parametrize("body", [
    {"chapter_ids": ["one"], "identity_mode": "typo"},
    {"chapter_ids": "one", "identity_mode": "disk"},
    {"chapter_ids": [123], "identity_mode": "disk"},
    ["one"],
])
def test_invalid_exact_delete_parameters_preserve_media(media_env, body):
    client, downloads, _ = media_env
    directory = downloads / "mangadex" / "invalid-delete" / "one"
    page(directory)
    before = (directory / "0000.jpg").read_bytes()
    response = client.post("/api/manga/mangadex/invalid-delete/chapters/delete", json=body)
    assert response.status_code == 400
    assert (directory / "0000.jpg").read_bytes() == before


@pytest.mark.parametrize("withdrawn,group,deleted", [
    (False, "其他系列", 0), (True, "默認", 0), (False, "默認", 1),
])
def test_delete_uses_latest_checked_group_and_preserves_withdrawn_media(media_env, withdrawn, group, deleted):
    client, downloads, cache = media_env
    base = downloads / "copymanga_web" / "latest-group"
    image = base / "saved" / "0000.jpg"
    page(image.parent)
    before = image.read_bytes()
    (base / "_info.json").write_text(json.dumps({"chapters": [
        {"id": "saved", "name": "第42話", "group": group, "local_archive": withdrawn}]}))
    current = cache / "copymanga" / "latest-group"
    current.mkdir(parents=True)
    for filename, label, ts in [("_info_full.json", "其他系列", 1), ("_favorites_catalog.json", "默认", 2)]:
        (current / filename).write_text(json.dumps({"ts": ts, "data": {"chapters": [
            {"id": "current", "name": "第42話", "group": label}]}}))
    response = client.post("/api/manga/copymanga/latest-group/chapters/delete",
                           json={"chapter_ids": ["current"]})
    assert response.status_code == 200
    assert response.get_json()["deleted"] == deleted
    if deleted:
        assert not image.exists()
    else:
        assert image.read_bytes() == before


@pytest.mark.parametrize("mode,deleted", [("disk", 0), ("compatible", 1)])
def test_missing_disk_id_does_not_fall_back_but_legacy_mode_remains_compatible(media_env, mode, deleted):
    client, downloads, cache = media_env
    base = downloads / "copymanga_web" / "renamed-id"
    page(base / "legacy-id")
    (base / "_info.json").write_text(json.dumps({"chapters": [
        {"id": "legacy-id", "name": "第42話"},
    ]}), encoding="utf-8")
    current = cache / "copymanga" / "renamed-id"
    current.mkdir(parents=True)
    (current / "_info_full.json").write_text(json.dumps({"data": {"chapters": [
        {"id": "new-id", "name": "第42話"},
    ]}}), encoding="utf-8")
    response = client.post("/api/manga/copymanga/renamed-id/chapters/delete",
                           json={"chapter_ids": ["new-id"], "identity_mode": mode})
    assert response.status_code == 200
    assert response.get_json()["deleted"] == deleted
    assert response.get_json()["missing"] == (1 if mode == "disk" else 0)
    assert (base / "legacy-id").exists() == (mode == "disk")


@pytest.mark.parametrize("status,alive", [("running", False), ("queued", False), ("cancel", False), ("paused", True)])
def test_chapter_delete_rejects_active_or_stopping_alias_and_releases_reservations(media_env, status, alive):
    client, downloads, _ = media_env
    import server.manga_api as api
    directory = downloads / "copymanga" / "busy-alias" / "one"
    page(directory)
    key = "copymanga_web:busy-alias"
    api._manga_dl._tasks[key] = {"status": status}
    if alive:
        api._manga_dl._worker_alive.add(key)
    response = client.post("/api/manga/copymanga/busy-alias/chapters/delete",
                           json={"chapter_ids": ["one"], "identity_mode": "disk"})
    assert response.status_code == 409
    assert (directory / "0000.jpg").exists()
    assert not api._manga_dl._media_deleting


def test_inflight_chapter_delete_blocks_start_resume_and_second_delete_for_all_aliases(media_env, monkeypatch):
    client, downloads, _ = media_env
    import app
    import shutil
    import server.manga_api as api
    directory = downloads / "copymanga" / "delete-reservation" / "one"
    page(directory)
    entered, release = threading.Event(), threading.Event()
    result = {}
    original = shutil.rmtree
    def blocked_rmtree(path, *args, **kwargs):
        if str(path) == str(directory):
            entered.set()
            assert release.wait(10), "test did not release filesystem gate"
        return original(path, *args, **kwargs)
    monkeypatch.setattr(shutil, "rmtree", blocked_rmtree)
    def deleting_request():
        try:
            with app.app.test_client() as worker_client:
                result["response"] = worker_client.post(
                    "/api/manga/copymanga/delete-reservation/chapters/delete",
                    json={"chapter_ids": ["one"], "identity_mode": "disk"})
        except Exception as error:
            result["error"] = error
    worker = threading.Thread(target=deleting_request)
    worker.start()
    try:
        assert entered.wait(5), result
        for source in ("copymanga", "copymanga_web"):
            key = source + ":delete-reservation"
            assert api._manga_dl.is_media_deleting(key)
            assert api._manga_dl.start(source, "delete-reservation", "fixture", chapters=["one"])[1] == "deleting"
            assert api._manga_dl.resume_result(key) == "deleting"
        duplicate = client.post("/api/manga/copymanga_web/delete-reservation/chapters/delete",
                                json={"chapter_ids": ["one"], "identity_mode": "disk"})
        assert duplicate.status_code == 409
        assert api._manga_dl.is_media_deleting("copymanga:delete-reservation")
    finally:
        release.set()
        worker.join(5)
    assert not worker.is_alive()
    assert "error" not in result, result
    assert result["response"].status_code == 200
    assert result["response"].get_json()["deleted"] == 1
    assert not api._manga_dl._media_deleting


def test_delete_exception_always_releases_alias_reservations(media_env, monkeypatch):
    client, _, _ = media_env
    import server.manga_api as api
    def broken(*args):
        raise OSError("fixture failure")
    monkeypatch.setattr(api, "_delete_manga_chapters_reserved", broken)
    response = client.post("/api/manga/copymanga/exception-release/chapters/delete",
                           json={"chapter_ids": ["one"], "identity_mode": "disk"})
    assert response.status_code == 500  # App's existing global error handler.
    assert not api._manga_dl._media_deleting


def test_partial_removal_reports_remaining_bytes_and_retries(media_env, monkeypatch):
    import shutil
    client, downloads, _ = media_env
    folder = downloads / "mangadex" / "measured-removal" / "one"
    page(folder)
    kept = folder / "remaining.jpg"
    kept.write_bytes(b"remains")
    picture = folder / "0000.jpg"
    size = picture.stat().st_size
    remove = shutil.rmtree

    def interrupted(path, *args, **kwargs):
        if str(path) == str(folder):
            picture.unlink()
            raise PermissionError("document still open")
        return remove(path, *args, **kwargs)

    api = "/api/manga/mangadex/measured-removal/chapters/delete"
    body = {"chapter_ids": ["one"], "identity_mode": "disk"}
    with monkeypatch.context() as patch:
        patch.setattr(shutil, "rmtree", interrupted)
        reply = client.post(api, json=body)
    assert reply.status_code == 500
    assert reply.json["freed_bytes"] == size and reply.json["failed_ids"] == ["one"]
    assert kept.read_bytes() == b"remains"
    retry = client.post(api, json=body)
    assert retry.json["freed_bytes"] == 7 and retry.json["missing"] == 0
    assert client.post(api, json=body).json["freed_bytes"] == 0


def test_bulk_disk_selection_preserves_linked_chapters(media_env):
    client, downloads, cache = media_env
    book = downloads / "copymanga" / "two-editions"
    sibling = cache / "copymanga_web" / "two-editions"
    page(book / "chosen")
    page(sibling / "retained")
    (sibling / "chosen").symlink_to(sibling / "retained", target_is_directory=True)
    response = client.post("/api/manga/copymanga/two-editions/chapters/delete",
                           json={"chapter_ids": ["chosen"], "identity_mode": "disk"})
    assert response.status_code == 409
    assert (book / "chosen/0000.jpg").is_file() and (sibling / "retained/0000.jpg").is_file()


@pytest.mark.parametrize("damaged", [False, True])
def test_local_detail_recovers_downloads_when_the_download_manifest_is_unavailable(media_env, damaged, monkeypatch):
    client, downloads, cache = media_env
    source, comic = "mangadex", "recovered-atlas"
    base = downloads / source / comic
    page(base / "v1")
    page(base / "c2")
    if damaged:
        (base / "_info.json").write_text("{", encoding="utf-8")
    page(cache / source / comic / "read-online")
    metadata = {"title": "海岸图志", "volumes": [{"id": "v1", "name": "上册", "download_page_count": 3}],
                "chapters": [{"id": "c2", "name": "第02话", "download_page_count": 1},
                             {"id": "read-online", "name": "第03话"}, {"id": "new", "name": "第04话"}]}
    (cache / source / comic / "_info_full.json").write_text(json.dumps({"data": metadata}), encoding="utf-8")
    url = f"/api/manga/{source}/{comic}"
    response = client.get(url + "?catalog=local")
    assert response.status_code == 200
    catalog = response.json
    assert catalog["title"] == "海岸图志" and catalog["local_only"]
    assert [(r["id"], r["name"]) for r in catalog["volumes"]] == [("v1", "上册")]
    assert [(r["id"], r["name"]) for r in catalog["chapters"]] == [("c2", "第02话")]
    assert catalog["downloaded"] == ["c2"] and catalog["partial_downloaded"] == ["v1"]
    for chapter in ("v1", "c2"):
        result = client.get(f"{url}/chapter/{chapter}/urls?catalog=local&prefetch=0")
        assert result.status_code == 200 and result.json["count"] == 1
        assert client.get(result.json["images"][0]["url"]).data == (base / chapter / "0000.jpg").read_bytes()
    from server import manga_api
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda _: None)
    offline = client.get(url)
    assert offline.status_code == 200 and offline.json["offline"] and offline.json["local_only"]
    assert offline.json["volumes"] == catalog["volumes"] and offline.json["chapters"] == catalog["chapters"]
    if damaged:
        assert (base / "_info.json").read_text() == "{"
    else:
        assert not (base / "_info.json").exists()


def test_local_detail_includes_chapters_omitted_by_a_readable_manifest(media_env):
    client, downloads, cache = media_env
    book = "copymanga/local-survey-incomplete-index"
    base = downloads / book
    for cid in ("v1", "old", "new", "c42"):
        page(base / cid)
    page(cache / book / "read-online")
    (base / "_info.json").write_text(json.dumps({"title": "测绘图志", "chapters": [
        {"id": "old", "name": "第41话", "group": "初版"},
        {"id": "online-only", "name": "第43话"}]}))
    full = {"volumes": [{"id": "v1", "name": "上册", "download_page_count": 2}],
            "chapters": [{"id": "new", "name": "第41话", "group": "修订版"},
                         {"id": "c42", "name": "第42话"}, {"id": "read-online", "name": "序"}]}
    (cache / book / "_info_full.json").write_text(json.dumps({"data": full}))
    manifest = (base / "_info.json").read_bytes()
    catalog = client.get(f"/api/manga/{book}?catalog=local").get_json()
    assert [(r["id"], r["name"]) for r in catalog["volumes"]] == [("v1", "上册")]
    assert {(r["id"], r.get("group", "")) for r in catalog["chapters"]} == {
        ("new", "修订版"), ("old", "初版"), ("c42", "")}
    assert sorted(catalog["downloaded"]) == ["c42", "new", "old"]
    assert catalog["partial_downloaded"] == ["v1"]
    assert (base / "_info.json").read_bytes() == manifest
    for cid in ("v1", "new", "c42"):
        pages = client.get(f"/api/manga/{book}/chapter/{cid}/urls?catalog=local&prefetch=0").get_json()
        assert client.get(pages["images"][0]["url"]).data == (base / cid / "0000.jpg").read_bytes()


def test_local_detail_without_any_metadata_keeps_disk_ids(media_env):
    client, downloads, cache = media_env
    book = "mangadex/survey-without-labels"
    page(downloads / book / "saved-id")
    page(cache / book / "browsed-id")
    catalog = client.get(f"/api/manga/{book}?catalog=local").get_json()
    assert catalog["title"] == "survey-without-labels"
    assert [(row["id"], row["name"]) for row in catalog["chapters"]] == [("saved-id", "saved-id")]
    assert catalog["downloaded"] == ["saved-id"] and catalog["volumes"] == []


@pytest.mark.parametrize("has_stale_index", [False, True], ids=["missing", "outdated"])
def test_browser_enters_full_catalog_from_recovered_local_book(
        reader_browser, isolated_comic_library, monkeypatch, has_stale_index):
    from io import BytesIO
    from unittest.mock import Mock

    from PIL import Image
    from playwright.sync_api import expect
    from engine.manga import Chapter, ComicDetails, MangaAdapter
    from server import manga_api

    _, root = isolated_comic_library
    base_url, browser = reader_browser
    source, comic = "mangadex", "local-survey-41"
    media = root / "downloads" / source / comic / "c41" / "0000.jpg"
    media.parent.mkdir(parents=True)
    buffer = BytesIO()
    Image.new("RGB", (125, 240), "#726543").save(buffer, "JPEG")
    media.write_bytes(buffer.getvalue())
    if has_stale_index:
        (media.parent.parent / "_info.json").write_text(json.dumps({
            "title": "测绘续集", "chapters": [{"id": "c40", "name": "第40话"}]}))
    cache = root / "cache" / source / comic
    cache.mkdir(parents=True)
    cached = {"title": "测绘续集", "chapters": [{"id": "c41", "name": "第41话", "download_page_count": 1}]}
    (cache / "_info_full.json").write_text(json.dumps({"data": cached}), encoding="utf-8")
    adapter = Mock(spec=MangaAdapter)
    adapter.name = "测试书目"
    adapter.comic_info.return_value = ComicDetails(comic, "测绘续集", chapters=[
        Chapter("c41", "第41话"), Chapter("c42", "第42话")])
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda _: adapter)
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _: adapter)
    url = base_url + f"/manga_detail?source={source}&id={comic}"
    browser.goto(url + "&catalog=local")
    expect(browser.locator('[data-chapter-id="c41"]')).to_contain_text("已下载")
    expect(browser.locator('[data-chapter-id="c42"]')).to_have_count(0)
    adapter.comic_info.assert_not_called()
    browser.locator("#online-catalog-link").click()
    expect(browser.locator('[data-chapter-id="c42"]')).to_contain_text("第42话")
    expect(browser.locator('[data-chapter-id="c41"]')).to_contain_text("已下载")
    expect(browser.locator("#dl-btn")).to_be_visible()
    assert adapter.comic_info.called and media.read_bytes() == buffer.getvalue()
