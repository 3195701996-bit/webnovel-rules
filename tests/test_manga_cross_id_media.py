"""Download badges and reader pages must agree on a legacy chapter's identity."""
import builtins
import json

import pytest

from server import state


SOURCE = "copymanga_web"
ALIAS = "copymanga"
COMIC = "cross-id"


@pytest.fixture
def roots(tmp_path, monkeypatch):
    downloads, cache = tmp_path / "downloads", tmp_path / "cache"
    monkeypatch.setattr(state, "MANGA_DOWNLOADS_DIR", str(downloads))
    monkeypatch.setattr(state, "MANGA_CACHE_DIR", str(cache))
    monkeypatch.setattr(state, "MANGA_STATE_DIR", str(tmp_path / "state"))
    return downloads, cache


def row(chapter_id, name, **extra):
    return {"id": chapter_id, "name": name, **extra}


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


def save_catalog(cache, chapters, volumes=()):
    path = cache / SOURCE / COMIC / "_info_full.json"
    write_json(path, {"ts": 1, "data": {"chapters": chapters, "volumes": volumes}})
    return path


def page(directory, index, marker):
    directory.mkdir(parents=True, exist_ok=True)
    data = b"\xff\xd8\xff\xe0" + marker * 2048
    (directory / f"{index:04d}.jpg").write_bytes(data)
    return data


@pytest.mark.parametrize("status", ["complete", "partial"])
@pytest.mark.parametrize("conflict", [
    "same-manifest", "other-root", "other-transport", "old-id-still-current",
    "old-id-two-labels", "current-name-repeated",
])
def test_conflicting_identity_does_not_advertise_or_serve_other_chapter(
        roots, status, conflict):
    downloads, cache = roots
    base = downloads / SOURCE / COMIC
    old = row("old", "第４１話", download_page_count=1 if status == "complete" else 2)
    competing = row("unavailable", "第41話")
    target = row("new", "第41話")
    volumes = []
    manifests = {base: [old]}
    if conflict == "same-manifest":
        manifests[base].append(competing)
    elif conflict == "other-root":
        manifests[cache / SOURCE / COMIC] = [competing]
    elif conflict == "other-transport":
        manifests[downloads / ALIAS / COMIC] = [competing]
    elif conflict == "old-id-still-current":
        volumes.append(row("old", "第42話"))
    elif conflict == "old-id-two-labels":
        manifests[cache / ALIAS / COMIC] = [row("old", "第42話")]
    else:
        volumes.append(competing)
    for directory, rows in manifests.items():
        write_json(directory / "_info.json", {"chapters": rows})
    page(base / "old", 0, b"old")
    save_catalog(cache, [target], volumes)
    catalog = [target, *volumes]

    complete = state._downloaded_ids_for_chapters(SOURCE, COMIC, catalog)
    partial = state._partial_downloaded_ids_for_chapters(SOURCE, COMIC, catalog)
    assert complete == ({"old"} if status == "complete" else set())
    assert partial == ({"old"} if status == "partial" and conflict == "old-id-still-current"
                       else set())
    for local_only in (False, True):
        assert state._manga_local_page_dir(SOURCE, COMIC, "new", 0, local_only) is None
        assert state._manga_local_page_dir(SOURCE, COMIC, "old", 0, local_only) == str(base / "old")


def test_aliases_with_identical_opening_pages_serve_distinct_second_pages(roots, monkeypatch):
    import app
    from server import manga_api

    downloads, cache = roots
    for attr in ("MANGA_DOWNLOADS_DIR", "MANGA_CACHE_DIR"):
        monkeypatch.setattr(manga_api, attr, getattr(state, attr))
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _source: None)
    base = cache / ALIAS / COMIC
    old_rows = [row("old41", "第４１話", download_page_count=2),
                row("old42", "第４２話", download_page_count=3)]
    write_json(base / "_info.json", {"chapters": old_rows})
    # Repeated evidence for the same ID across roots is a valid alias.
    write_json(downloads / SOURCE / COMIC / "_info.json", {"chapters": old_rows})
    current = [row("new41", "第41話"), row("new42", "第42話")]
    save_catalog(cache, current)
    expected = {}
    for chapter in ("41", "42"):
        directory = base / ("old" + chapter)
        expected[chapter] = [page(directory, 0, b"shared"), page(directory, 1, chapter.encode())]

    assert state._downloaded_ids_for_chapters(SOURCE, COMIC, current) == {"old41", "new41"}
    assert state._partial_downloaded_ids_for_chapters(SOURCE, COMIC, current) == {"new42"}
    client = app.app.test_client()
    for chapter, pages in expected.items():
        prefix = f"/api/manga/{SOURCE}/{COMIC}/chapter/new{chapter}"
        listing = client.get(prefix + "/urls?catalog=local")
        assert listing.status_code == 200
        images = listing.get_json()["images"]
        assert len(images) == len(pages)
        for image, data in zip(images, pages):
            assert image["local"]
            response = client.get(image["url"])
            assert response.status_code == 200
            assert response.data == data

    # A competing manifest claim must take effect even after warming the reader.
    write_json(downloads / SOURCE / COMIC / "_info.json", {
        "chapters": [*old_rows, row("other41", "第41話")]})
    assert state._downloaded_ids_for_chapters(SOURCE, COMIC, current) == {"old41"}
    assert state._partial_downloaded_ids_for_chapters(SOURCE, COMIC, current) == {"new42"}
    prefix = f"/api/manga/{SOURCE}/{COMIC}/chapter/"
    assert client.get(prefix + "new41/urls?catalog=local").status_code == 404
    assert client.get(prefix + "new41/img/1?catalog=local").status_code == 404
    assert client.get(prefix + "old41/img/1?catalog=local").data == expected["41"][1]
    assert client.get(prefix + "new42/img/1?catalog=local").data == expected["42"][1]


def test_reader_reuses_indexes_and_observes_changed_manifests_and_catalog(roots, monkeypatch):
    downloads, cache = roots
    old = row("old", "第41話")
    base = downloads / ALIAS / COMIC
    manifest = base / "_info.json"
    filler = [row(f"id-{i}", f"other-{i}") for i in range(1000)]
    write_json(manifest, {"chapters": [*filler, old]})
    current = [*filler, row("new", "第41話")]
    detail = save_catalog(cache, current)
    page(base / "old", 0, b"41")
    original_open = builtins.open
    reads = []

    def counted_open(path, *args, **kwargs):
        if str(path) in (str(detail), str(manifest)):
            reads.append(str(path))
        return original_open(path, *args, **kwargs)

    monkeypatch.setattr(builtins, "open", counted_open)
    for _ in range(10):
        assert state._manga_local_media_dirs(SOURCE, COMIC, "new", True) == [str(base / "old")]
    assert reads.count(str(detail)) == reads.count(str(manifest)) == 1
    conflict = cache / SOURCE / COMIC / "_info.json"
    write_json(conflict, {"chapters": [row("second", "第41話")]})
    assert state._manga_local_media_dirs(SOURCE, COMIC, "new") == []
    assert "new" not in state._downloaded_ids_for_chapters(SOURCE, COMIC, current)
    conflict.unlink()
    assert state._manga_local_media_dirs(SOURCE, COMIC, "new") == [str(base / "old")]
    save_catalog(cache, current, [row("old", "第42話")])
    assert state._manga_local_media_dirs(SOURCE, COMIC, "new") == []


def test_reader_and_status_follow_newer_checked_catalog(roots):
    downloads, cache = roots
    base = downloads / ALIAS / COMIC
    old = row("old", "第41話")
    current = [row("new", "第41話")]
    write_json(base / "_info.json", {"chapters": [old]})
    page(base / "old", 0, b"41")
    save_catalog(cache, current)
    assert state._manga_local_page_dir(SOURCE, COMIC, "new", 0) == str(base / "old")
    checked = cache / ALIAS / COMIC / "_favorites_catalog.json"
    updated = [*current, row("old", "第42話")]
    write_json(checked, {"ts": 2, "data": {"chapters": updated}})
    assert state._downloaded_ids_for_chapters(SOURCE, COMIC, updated) == {"old"}
    assert state._manga_local_page_dir(SOURCE, COMIC, "new", 0) is None
    assert state._manga_local_page_dir(SOURCE, COMIC, "old", 0) == str(base / "old")


def test_alias_cache_pages_require_their_own_download_manifest(roots):
    downloads, cache = roots
    base = downloads / ALIAS / COMIC
    old = row("old", "第41話", download_page_count=2)
    write_json(base / "_info.json", {"chapters": [old]})
    page(base / "old", 0, b"41")
    untracked = cache / SOURCE / COMIC / "old"
    page(untracked, 1, b"read-cache")
    current = [row("new", "第41話")]
    save_catalog(cache, current)
    assert state._downloaded_ids_for_chapters(SOURCE, COMIC, current) == set()
    assert state._partial_downloaded_ids_for_chapters(SOURCE, COMIC, current) == {"new"}
    assert state._manga_local_page_dir(SOURCE, COMIC, "new", 1, False) == str(untracked)
    assert state._manga_local_page_dir(SOURCE, COMIC, "new", 1, True) is None


@pytest.mark.parametrize("complete_id,partial_id", [("old", "old"), ("old", "new"), ("new", "old")])
def test_complete_copy_takes_precedence_across_roots_and_ids(roots, complete_id, partial_id):
    downloads, cache = roots
    base = downloads / SOURCE / COMIC
    legacy_base = cache / ALIAS / COMIC
    write_json(legacy_base / "_info.json", {"chapters": [row("old", "第41話", download_page_count=2)]})
    current = [row("new", "第41話")]
    save_catalog(cache, current)
    complete_dir = (legacy_base if complete_id == "old" else base) / complete_id
    partial_dir = (base if complete_id == "old" else legacy_base) / partial_id
    page(complete_dir, 0, b"shared")
    page(complete_dir, 1, b"41")
    page(partial_dir, 1, b"41")

    assert "new" in state._downloaded_ids_for_chapters(SOURCE, COMIC, current)
    assert state._partial_downloaded_ids_for_chapters(SOURCE, COMIC, current) == set()
    assert state._manga_local_page_dir(SOURCE, COMIC, "new", 0, True) == str(complete_dir)


@pytest.fixture
def active_download(monkeypatch):
    # Use the production status lookup, including its check of the other transport.
    manager = state.DownloadManager()
    manager._tasks[f"{ALIAS}:{COMIC}"] = {"status": "running"}
    monkeypatch.setattr(state, "_manga_dl", manager)


def test_independent_partial_sees_filled_gap_during_active_download(roots, active_download):
    import app

    downloads, _ = roots
    base = downloads / ALIAS / COMIC
    write_json(base / "_info.json", {"chapters": [row("old", "第41話", download_page_count=3)]})
    current = [row("new", "第41話")]
    for idx in (0, 2):
        page(base / "old", idx, b"41")
    fingerprint = state._manga_download_scan_fingerprint(SOURCE, COMIC)
    with app.app.test_request_context():
        assert state._scan_downloaded_chapters(SOURCE, COMIC) == []
        page(base / "old", 1, b"filled")
        assert state._manga_download_scan_fingerprint(SOURCE, COMIC) == fingerprint
        # Another request in this same process checks partial first, before any
        # complete-status query could refresh a shared snapshot.
        with app.app.test_request_context():
            assert state._partial_downloaded_ids_for_chapters(SOURCE, COMIC, current) == set()
            assert state._downloaded_ids_for_chapters(SOURCE, COMIC, current) == {"old", "new"}
        assert state._partial_downloaded_ids_for_chapters(SOURCE, COMIC, current) == {"new"}

    assert state._manga_partial_download_snapshot(SOURCE, COMIC) == (("old",), ())
    (base / "old" / "0001.jpg").unlink()
    assert state._scan_partial_downloaded_chapters(SOURCE, COMIC) == ["old"]


def test_local_detail_maps_the_full_manifest_once_and_sorts_each_visible_group_once(roots, monkeypatch):
    import app
    from engine.manga import download_manager
    from server import manga_api

    downloads, _ = roots
    for attr in ("MANGA_DOWNLOADS_DIR", "MANGA_CACHE_DIR"):
        monkeypatch.setattr(manga_api, attr, getattr(state, attr))
    base = downloads / SOURCE / COMIC
    rows = [row("ch42", "第42話"), row("ch41", "第41話"),
            row("missing", "第40話"), row("v2", "第02卷"), row("v1", "第01卷")]
    write_json(base / "_info.json", {"chapters": rows})
    for item in rows:
        if item["id"] != "missing":
            page(base / item["id"], 0, b"page")
    counts = {}
    def track(owner, name, entries):
        original = getattr(owner, name)
        counts[name] = []
        def wrapped(*args):
            counts[name].append(tuple(c["id"] for c in args[entries]))
            return original(*args)
        monkeypatch.setattr(owner, name, wrapped)
    track(manga_api, "_downloaded_ids_for_chapters", 2)
    track(manga_api, "_partial_downloaded_ids_for_chapters", 2)
    track(download_manager, "_sort_chapters", 0)
    result = app.app.test_client().get(f"/api/manga/{SOURCE}/{COMIC}?catalog=local")
    assert result.status_code == 200
    data = result.get_json()
    assert [c["id"] for c in data["volumes"]] == ["v1", "v2"]
    assert [c["id"] for c in data["chapters"]] == ["ch41", "ch42"]
    assert set(data["downloaded"]) == {"v1", "v2", "ch41", "ch42"}
    full_manifest = tuple(c["id"] for c in rows)
    assert counts["_downloaded_ids_for_chapters"] == [full_manifest]
    assert counts["_partial_downloaded_ids_for_chapters"] == [full_manifest]
    assert counts["_sort_chapters"] == [("v2", "v1"), ("ch42", "ch41")]


def test_active_detail_request_scans_once_per_response(roots, active_download, monkeypatch):
    import app
    from server import manga_api

    downloads, _ = roots
    for attr in ("MANGA_DOWNLOADS_DIR", "MANGA_CACHE_DIR"):
        monkeypatch.setattr(manga_api, attr, getattr(state, attr))
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda _: None)
    base = downloads / ALIAS / COMIC
    write_json(base / "_info.json", {"chapters": [row("ch", "第41話", download_page_count=3)]})
    for idx in (0, 2):
        page(base / "ch", idx, b"41")
    strict_scan = state._scan_downloaded_chapters_strict
    scans = []

    def counted_scan(*args, **kwargs):
        scans.append(args[:2])
        return strict_scan(*args, **kwargs)

    monkeypatch.setattr(state, "_scan_downloaded_chapters_strict", counted_scan)
    client = app.app.test_client()
    url = f"/api/manga/{SOURCE}/{COMIC}?catalog=local"
    for completed in (False, True):
        if completed:
            page(base / "ch", 1, b"filled")
        scans.clear()
        response = client.get(url)
        assert response.status_code == 200
        assert response.json["downloaded"] == (["ch"] if completed else [])
        assert response.json["partial_downloaded"] == ([] if completed else ["ch"])
        assert scans == [(SOURCE, COMIC)]


@pytest.mark.parametrize("request_source,detail_source", [(SOURCE, ALIAS), (ALIAS, SOURCE)])
def test_reader_uses_alias_full_catalog_when_requested_detail_missing(
        roots, monkeypatch, request_source, detail_source):
    import app
    from server import manga_api

    downloads, cache = roots
    for attr in ("MANGA_DOWNLOADS_DIR", "MANGA_CACHE_DIR"):
        monkeypatch.setattr(manga_api, attr, getattr(state, attr))
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _: None)
    base = downloads / detail_source / COMIC
    write_json(base / "_info.json", {"chapters": [
        row("old41", "第４１話", download_page_count=1),
        row("old42", "第４２話", download_page_count=2)]})
    expected = {n: page(base / ("old" + n), 0, n.encode()) for n in ("41", "42")}
    detail = cache / detail_source / COMIC / "_info_full.json"
    chapters, volumes = [row("new41", "第41話")], [row("new42", "第42話")]
    write_json(detail, {"ts": 2, "data": {"chapters": chapters, "volumes": volumes}})
    catalog = chapters + volumes
    assert state._downloaded_ids_for_chapters(request_source, COMIC, catalog) == {"old41", "new41"}
    assert state._partial_downloaded_ids_for_chapters(request_source, COMIC, catalog) == {"new42"}
    client = app.app.test_client()
    for n, data in expected.items():
        url = f"/api/manga/{request_source}/{COMIC}/chapter/new{n}/img/0?catalog=local"
        response = client.get(url)
        assert response.status_code == 200
        assert response.data == data

    # An arriving requested-source catalog owns its IDs, even if the other
    # transport's on-disk catalog still offers a tempting name match.
    conflicting = catalog + [row("old42", "第43話")]
    write_json(cache / request_source / COMIC / "_info_full.json",
               {"ts": 1, "data": {"chapters": conflicting}})
    assert state._partial_downloaded_ids_for_chapters(request_source, COMIC, conflicting) == {"old42"}
    assert state._manga_local_page_dir(request_source, COMIC, "new42", 0, True) is None


def test_independent_inbox_repair_poll_sees_active_page_change(roots, active_download, monkeypatch):
    import app
    from server import manga_api, manga_inbox

    downloads, _ = roots
    for attr in ("MANGA_DOWNLOADS_DIR", "MANGA_CACHE_DIR"):
        monkeypatch.setattr(manga_api, attr, getattr(state, attr))
    favorites = downloads.parent / "favorites.json"
    monkeypatch.setattr(manga_api, "MANGA_FAV_FILE", str(favorites))
    monkeypatch.setattr(manga_api, "MANGA_HISTORY_FILE", str(downloads.parent / "history.json"))
    write_json(favorites, {f"{ALIAS}:{COMIC}": {"inbox_subscription": "sub", "title": "test"}})
    catalog = [row("new", "第41話")]
    subscription = manga_inbox.snapshot_path(favorites, ALIAS, COMIC, "sub")
    manga_inbox.save_snapshot(subscription, "sub", catalog, 1, state._manga_chapter_name_key)
    base = downloads / SOURCE / COMIC
    write_json(base / "_info.json", {"chapters": [row("old", "第41話", download_page_count=3)]})
    for idx in (0, 2):
        page(base / "old", idx, b"41")
    client = app.app.test_client()
    url = "/api/manga/inbox?kind=repair"
    first = client.get(url)
    assert first.status_code == 200
    assert [(item["chapter_id"], item["local_status"]) for item in first.json["items"]] == [
        ("new", "partial")]
    page(base / "old", 1, b"filled")
    second = client.get(url)
    assert second.status_code == 200
    assert second.json["items"] == []


@pytest.mark.parametrize("status,keep_memory", [("running", True), ("queued", False)])
def test_active_partial_bypasses_idle_memory_and_disk_snapshots(roots, monkeypatch, status, keep_memory):
    from pathlib import Path

    downloads, _ = roots
    manager = state.DownloadManager()
    monkeypatch.setattr(state, "_manga_dl", manager)
    monkeypatch.setattr(state, "_manga_download_scan_cache", {})
    base = downloads / ALIAS / COMIC
    for idx in (0, 2):
        page(base / "old", idx, b"41")
    assert state._scan_partial_downloaded_chapters(SOURCE, COMIC) == ["old"]
    index = Path(state._manga_download_scan_index_path(SOURCE, COMIC))
    before = index.read_bytes()
    if not keep_memory:
        state._manga_download_scan_cache.clear()
    manager._tasks[f"{ALIAS}:{COMIC}"] = {"status": status}
    page(base / "old", 1, b"filled")
    assert state._manga_partial_download_snapshot(SOURCE, COMIC) == (("old",), ())
    assert index.read_bytes() == before


@pytest.mark.parametrize("source_available", [True, False])
@pytest.mark.parametrize("replica_root", ["downloads", "cache"])
def test_reader_uses_exported_replica_for_manifest_and_each_page(roots, monkeypatch, replica_root, source_available):
    from io import BytesIO
    from zipfile import ZipFile
    from PIL import Image
    from app import app
    from server import manga_api

    downloads, cache = roots
    monkeypatch.setattr(manga_api, "MANGA_DOWNLOADS_DIR", str(downloads))
    monkeypatch.setattr(manga_api, "MANGA_CACHE_DIR", str(cache))
    adapter = object() if source_available else None
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _: adapter)
    monkeypatch.setattr(manga_api, "_warm_reader_manifest", lambda *args, **kwargs: None)

    def paint(base, chapter, index, color):
        directory = base / chapter
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / f"{index:04d}.png"
        Image.new("RGB", (48, 64), color).save(path, compress_level=6 if index == 1 else 0)
        return path.read_bytes()

    current = downloads / SOURCE / COMIC
    replica = (downloads if replica_root == "downloads" else cache) / ALIAS / COMIC
    browsing = cache / SOURCE / COMIC
    write_json(current / "_info.json", {"chapters": [row("shore", "水准", download_page_count=3)]})
    paint(current, "shore", 0, "gray")
    paint(browsing, "shore", 2, "purple")
    write_json(browsing / "shore_imgs.json", {"v": 2, "urls": ["old"] * 3})
    write_json(replica / "_info.json", {"chapters": [
        row("shore", "水准", download_page_count=2), row("other", "水准", download_page_count=1)]})
    expected = [paint(replica, "shore", 0, "olive"), paint(replica, "shore", 1, "teal")]
    other = paint(replica, "other", 0, "orange")
    client = app.test_client()
    base = f"/api/manga/{SOURCE}/{COMIC}"
    chapter = base + "/chapter/shore"
    with ZipFile(BytesIO(client.get(base + "/metadata-cbz?chapter_id=shore").data)) as exported:
        assert [exported.read(name) for name in exported.namelist() if name.endswith(".png")] == expected

    for listing in ("/urls?catalog=local", "?catalog=local", "/urls", ""):
        result = client.get(chapter + listing)
        assert result.status_code == 200
        data = result.get_json()
        assert data["count"] == 2
        urls = [item["url"] if isinstance(item, dict) else item for item in data["images"]]
        assert [client.get(url).data for url in urls] == expected
        assert not data.get("partial_local") and data.get("expected_count", 2) == 2
        assert all("catalog=local" in url for url in urls)
        assert urls[0] != chapter + "/img/0?catalog=local"  # Previously immutable gray page.

    for suffix in ("?catalog=local", "?catalog=cached"):
        response = client.get(chapter + "/img/0" + suffix)
        assert response.data == expected[0]
        assert client.get(chapter + "/img/2" + suffix).status_code == 404
    assert client.get(base + "/chapter/other/img/0?catalog=local").data == other
    assert client.get(base + "/chapter/unknown/img/0?catalog=local").status_code == 404
    paint(current, "shore", 2, "pink")
    assert client.get(chapter + "/img/2?catalog=local").status_code == 404
    if not source_available:
        assert client.get(chapter + "/img/2").status_code == 404

    # Repairing the primary switches editions. A warmed alias response cannot
    # satisfy a conditional read of the new primary's page 0.
    previous_url = urls[0]
    previous = client.get(previous_url)
    assert previous.cache_control.no_cache
    revisions = [paint(current, "shore", i, color) for i, color in enumerate(("navy", "red", "gold"))]
    new = client.get(chapter + "/urls?catalog=local").get_json()
    assert new["count"] == 3 and not new.get("partial_local")
    refreshed_urls = [item["url"] for item in new["images"]]
    assert refreshed_urls[0] != previous_url
    refreshed = client.get(refreshed_urls[0], headers={"If-None-Match": previous.headers["ETag"]})
    assert refreshed.status_code == 200 and refreshed.data == revisions[0]
    assert [client.get(url).data for url in refreshed_urls[1:]] == revisions[1:]
