"""HTTP regressions for edition-scoped display metadata, using only temporary reader data."""

import io
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from engine.app_utils import atomic_write
from server import manga_api as api
from server import manga_metadata as metadata
from server import novel_api, state

KEY = "port-ledger"
SOURCE = "copymanga_web"
BASE = f"/api/manga/{SOURCE}/{KEY}"
EDIT = BASE + "/personal-metadata"
LEGACY = EDIT.replace(SOURCE, "copymanga")
OTHER = EDIT.replace(SOURCE, "other")
RAW = {"title": "港务档案", "description": "旧港口述史。", "cover": "https://archive.example/port.png"}
CUSTOM = {"title": "个人港务索引", "description": "码头经营与保险记录。"}
CHAPTER = {"id": "pier", "name": "第1话", "download_page_count": 1}


def picture(fmt="PNG", color="navy"):
    buf = io.BytesIO()
    Image.new("RGB", (12, 17), color).save(buf, format=fmt)
    return buf.getvalue()


def save(client, rev, fields=None, image=None, path=EDIT, **extra):
    form = dict(CUSTOM if fields is None else fields, revision=str(rev), **extra)
    if image is not None:
        # The decoder determines MIME independently of the filename and client MIME.
        form["cover_file"] = (io.BytesIO(image), "cover.bin", "application/octet-stream")
    return client.post(path, data=form, content_type="multipart/form-data")


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app import app

    root = tmp_path / "manga"
    paths = {
        "DATA_DIR": tmp_path,
        "BOOKS_DIR": tmp_path / "books",
        "MANGA_DIR": root,
        "MANGA_CACHE_DIR": root / "_cache",
        "MANGA_DOWNLOADS_DIR": root / "downloads",
        "MANGA_HISTORY_FILE": root / "_history.json",
        "MANGA_FAV_FILE": root / "_favorites.json",
        "MANGA_LIBRARY_FILE": root / "_library.json",
        "BOOK_PROGRESS_FILE": tmp_path / "book_progress.json",
    }
    for module in (api, state, novel_api):
        for name, path in paths.items():
            if hasattr(module, name):
                monkeypatch.setattr(module, name, str(path))
    monkeypatch.setattr(
        api, "_manga_stats_get", lambda *a: {"images": 1, "chapters": 1, "verified_chapters": 1}
    )
    monkeypatch.setattr(api, "_manga_adapter", lambda *_: SimpleNamespace(name="档案来源"))
    monkeypatch.setattr(api, "_warm_missing_covers", lambda *_: None)
    return app.test_client()


def catalog(raw, source=SOURCE):
    path = Path(state.MANGA_CACHE_DIR, source, KEY, "_info_full.json")
    atomic_write(path, {"ts": time.time(), "data": dict(raw, chapters=[CHAPTER], volumes=[])})
    return path


def seed():
    catalog(RAW)
    catalog(RAW, "other")
    atomic_write(Path(state.MANGA_DOWNLOADS_DIR, SOURCE, KEY, "_info.json"), dict(RAW, chapters=[CHAPTER]))
    records = [
        dict(source=src, comic_id=KEY, status="done", chapters=1, images=1, **RAW)
        for src in ("copymanga", "other")
    ]
    atomic_write(api.MANGA_LIBRARY_FILE, records)
    for path in (api.MANGA_HISTORY_FILE, api.MANGA_FAV_FILE):
        atomic_write(
            path,
            {f"{src}:{KEY}": dict(RAW, chapter_id="pier", idx=0, ts=1) for src in ("copymanga", "other")},
        )


def test_details_lists_shelf_and_restore_follow_updated_source(client, monkeypatch):
    seed()
    empty = {"revision": 0, "title": "", "description": "", "cover": ""}
    assert client.get(EDIT).json == empty
    original_paths = [
        Path(api.MANGA_FAV_FILE),
        Path(api.MANGA_HISTORY_FILE),
        Path(api.MANGA_LIBRARY_FILE),
        Path(state.MANGA_DOWNLOADS_DIR, SOURCE, KEY, "_info.json"),
        Path(state.MANGA_CACHE_DIR, SOURCE, KEY, "_info_full.json"),
    ]
    snapshots = [p.read_bytes() for p in original_paths]
    before_rev = client.get("/api/manga/library").json["rev"]
    image = picture()
    saved = save(client, 0, image=image)
    assert saved.status_code == 200
    values = saved.json
    cover = values["cover"]
    assert cover.startswith("/api/manga/") and values == dict(CUSTOM, revision=1, cover=cover)
    assert client.get(LEGACY).json == values and client.get(OTHER).json == empty
    assert client.get(cover).data == image
    assert client.get(BASE + "/cover?catalog=local").data == image
    assert client.get(cover).mimetype == "image/png"
    for query in ("", "?catalog=local"):
        detail = client.get(BASE + query).json
        assert (detail["title"], detail["description"]) == (CUSTOM["title"], CUSTOM["description"])
        assert detail["cover_url"] == detail["cover_view"] == cover
        assert detail["source"] == SOURCE and detail["comic_id"] == KEY
        assert (detail["original_title"], detail["original_description"], detail["cover"]) == tuple(
            RAW.values()
        )
    for path, slot in (
        ("library", "comics"),
        ("favorites", "favorites"),
        ("history", "history"),
        ("history?view=timeline", "history"),
    ):
        rows = client.get("/api/manga/" + path).json[slot]
        by_source = {row["source"]: row for row in rows}
        assert by_source["copymanga"]["title"] == CUSTOM["title"]
        assert by_source["copymanga"]["cover_url"] == cover
        assert by_source["other"]["title"] == RAW["title"]
        assert "cover_url" not in by_source["other"]

    def search(title):
        return client.get("/api/shelves/search", query_string={"q": "title:" + title}).json

    matches = search(CUSTOM["title"])
    assert matches["total"] == 1 and matches["entries"][0]["key"] == KEY
    assert search(RAW["title"])["total"] == 1
    assert client.get("/api/manga/library").json["rev"] > before_rev
    assert [p.read_bytes() for p in original_paths] == snapshots

    latest = {
        "title": "港务档案增订本",
        "description": "新增航线索引。",
        "cover": "https://archive.example/new.png",
    }
    catalog(latest)
    assert client.get(BASE).json["original_description"] == latest["description"]
    assert save(client, 1, {"title": "", "description": ""}, remove_cover="1").json == dict(empty, revision=2)
    for query in ("", "?catalog=local"):
        detail = client.get(BASE + query).json
        assert {k: detail[k] for k in latest} == latest
        assert "cover_url" not in detail
    assert client.get(cover).status_code == 404
    assert search(CUSTOM["title"])["total"] == 0 and search(latest["title"])["total"] == 1
    for path, slot in (("library", "comics"), ("favorites", "favorites"), ("history", "history")):
        rows = client.get("/api/manga/" + path).json[slot]
        assert next(row for row in rows if row["source"] == "copymanga")["title"] == latest["title"]
    assert save(client, 1).status_code == 409


def test_echoed_display_fields_cannot_enter_history_favorite_or_download(client, monkeypatch):
    seed()
    custom_cover = save(client, 0, image=picture()).json["cover"]
    body = {"title": CUSTOM["title"], "cover": custom_cover, "source": SOURCE, "comic_id": KEY}
    assert client.post("/api/manga/favorites", json=body).status_code == 200
    assert client.post("/api/manga/history", json=dict(body, idx=3)).status_code == 200
    starts = []

    def start(source, key, title, *, chapters, cover):
        starts.append((source, key, title, chapters, cover))
        return "job", "queued"

    monkeypatch.setattr(api._manga_dl, "start", start)
    for route, field in (("download", "chapters"), ("download-new", "new_chapters")):
        assert client.post(BASE + "/" + route, json=dict(body, **{field: ["pier"]})).status_code == 200
    assert starts == [(SOURCE, KEY, RAW["title"], ["pier"], RAW["cover"])] * 2
    for path in (api.MANGA_FAV_FILE, api.MANGA_HISTORY_FILE):
        record = json.loads(Path(path).read_text())[f"copymanga:{KEY}"]
        assert record["title"] == RAW["title"]
        assert record.get("cover", RAW["cover"]) == RAW["cover"]


def test_jm_prefix_alias_concurrent_compare_and_swap(client):
    barrier = threading.Barrier(2)
    routes = ["/api/manga/jm/" + key + "/personal-metadata" for key in ("JM371", "371")]

    def edit(i):
        with client.application.test_client() as independent:
            barrier.wait(timeout=5)
            return save(independent, 0, {"title": str(i), "description": ""}, path=routes[i])

    with ThreadPoolExecutor(2) as pool:
        responses = list(pool.map(edit, (0, 1)))
    assert sorted(r.status_code for r in responses) == [200, 409]
    winner = next(r.json for r in responses if r.status_code == 200)
    assert client.get(routes[0]).json == client.get(routes[1]).json == winner


def test_bad_inputs_and_failed_replace_preserve_entire_generation(client, monkeypatch):
    old = save(client, 0, image=picture()).json
    path = metadata.record_path(SOURCE, KEY)
    initial = path.read_bytes()
    for fields in (
        {"image": b"HTML"},
        {"image": picture()[:-9]},
        {"image": picture("JPEG")[:50]},
        {"image": b"x" * (metadata.MAX_COVER + 1)},
        {"image": picture(), "remove_cover": "1"},
        {"remove_cover": "yes"},
        {"fields": {"title": "x" * 257, "description": ""}},
        {"fields": {"title": "a\nb", "description": ""}},
        {"fields": {"title": "missing"}},
    ):
        rejected = save(client, 1, **fields)
        assert rejected.status_code == 400 and rejected.json["error"]
        assert path.read_bytes() == initial
    assert client.post(EDIT, json=dict(CUSTOM, revision=1)).status_code == 400

    def disk_full(*_):
        raise OSError(28, "disk full")

    monkeypatch.setattr("engine.app_utils.os.replace", disk_full)
    failed = save(client, 1, {"title": "改名", "description": ""}, image=picture("JPEG"))
    assert failed.status_code == 503 and failed.json["error"]
    assert path.read_bytes() == initial and client.get(EDIT).json == old
    assert client.get(old["cover"]).data == picture()


@pytest.mark.parametrize("bad", [b"null", b"{", b"[]", b'{"title":"unreadable"}'])
def test_corrupt_record_is_visible_and_never_overwritten(client, bad):
    path = metadata.record_path(SOURCE, KEY)
    path.parent.mkdir(parents=True)
    path.write_bytes(bad)
    for response in (client.get(EDIT), save(client, 0)):
        assert response.status_code == 503 and response.json["error"]
    assert path.read_bytes() == bad


@pytest.mark.parametrize("fmt", ["JPEG", "PNG", "WEBP"])
def test_cover_replacement_uses_decoded_type_and_keep_is_optional(client, fmt):
    image = picture(fmt)
    saved = save(client, 0, image=image)
    assert saved.status_code == 200
    url = saved.json["cover"]
    cover = client.get(url)
    assert cover.mimetype == "image/" + fmt.lower() and cover.data == image
    assert save(client, 1, {"title": "", "description": "补记"}).json["cover"] == url
    replacement = save(client, 2, image=picture(fmt, "brown")).json["cover"]
    assert replacement != url and client.get(replacement).data == picture(fmt, "brown")


def test_cbz_description_alias_and_original_cover_remain_readable_offline(isolated_comic_library):
    from zipfile import ZipFile

    client, _ = isolated_comic_library
    src = picture("PNG", "gray")
    archive = io.BytesIO()
    with ZipFile(archive, "w") as book:
        book.writestr("1.png", src)
        book.writestr(
            "ComicInfo.xml", "<ComicInfo><Title>港务月报</Title><Summary>货运记录</Summary></ComicInfo>"
        )
    raw = archive.getvalue()
    imported = client.post("/api/manga/import?filename=port.cbz", data=raw)
    assert imported.status_code == 201
    base = "/api/manga/local_cbz/" + imported.json["key"]
    url = base + "/personal-metadata"
    before = client.get(base).json
    assert before["original_description"] == before["description"] == "货运记录"
    personal_cover = picture("JPEG")
    assert save(client, 0, image=personal_cover, path=url).status_code == 200
    for query in ("", "?catalog=local"):
        after = client.get(base + query).json
        assert after["intro"] == after["description"] == CUSTOM["description"]
        assert after["original_description"] == "货运记录"
        assert client.get(after["cover_view"]).data == personal_cover
        assert client.get(after["original_cover"]).data == src
        assert after["local_only"] and after["chapters"] == before["chapters"]
    assert save(client, 1, {"title": "", "description": ""}, path=url, remove_cover="1").status_code == 200
    restored = client.get(base).json
    assert restored["title"] == before["title"] and restored["description"] == before["description"]
    assert client.get(restored["cover_view"]).data == src and client.get(base + "/original").data == raw


def test_personal_record_alone_grants_no_source_or_library_membership(client, monkeypatch):
    monkeypatch.setattr(api, "_manga_adapter", lambda *_: None)
    assert save(client, 0).status_code == 200
    assert client.get(BASE).status_code == 404
    assert client.get("/api/manga/library").json["comics"] == []
    assert client.get("/api/shelves/search").json["total"] == 0
    assert client.get("/api/manga/favorites").json["favorites"] == []
    assert client.get("/api/manga/history").json["history"] == []


def test_absolute_display_cover_never_becomes_a_download_input(client, monkeypatch):
    catalog(RAW)
    override = save(client, 0, image=picture()).json["cover"]
    covers = []

    def observe(*args, **kwargs):
        covers.append(kwargs["cover"])
        return "job", "queued"

    monkeypatch.setattr(api._manga_dl, "start", observe)
    for host in ("http://127.0.0.1:8766", "https://library.example.org"):
        assert (
            client.post(
                BASE + "/download", json={"title": RAW["title"], "cover": host + override}
            ).status_code
            == 200
        )
    assert covers == [RAW["cover"], RAW["cover"]]


def test_manual_shelves_and_batch_use_current_name_without_persisting_personal_cover(client):
    seed()
    assert save(client, 0, image=picture()).status_code == 200
    display = client.get(EDIT).json
    work = {"kind": "manga", "source": SOURCE, "key": KEY, "title": display["title"], "cover": display["cover"]}
    root = "/api/shelves"
    c = client
    assert c.post(root + "/batch", json={"id": "later", "items": [work]}).json["added"] == 1
    for suffix in ("", "/pick"):
        result = c.get(root + "/later" + suffix, query_string={"q": display["title"]}).json
        assert result["total"] == 1
        shown = result["entry"] if suffix else result["entries"][0]
        assert shown["source"] == SOURCE and shown["key"] == KEY and shown["title"] == display["title"]
        assert c.get(root + "/later" + suffix, query_string={"q": RAW["title"]}).json["total"] == 0
    Path(api.MANGA_FAV_FILE).unlink()
    assert c.post(root + "/batch", json={"favorite": True, "items": [work]}).json["added"] == 1
    favorite, = json.loads(Path(api.MANGA_FAV_FILE).read_text()).values()
    assert favorite["title"] == RAW["title"] and favorite["cover"] == RAW["cover"]
    assert save(client, display["revision"], fields={"title": "", "description": ""}, remove_cover="1").status_code == 200
    restored = c.get(root + "/later", query_string={"q": RAW["title"]}).json
    assert restored["total"] == 1 and restored["entries"][0]["title"] == RAW["title"]


def test_large_manual_shelf_reads_display_records_only_for_edited_editions(client, monkeypatch):
    from server import shelves
    group = shelves._new("稍后读")
    for i in range(1000):
        work = dict(kind="manga", source=SOURCE, key=KEY if i == 999 else f"x{i}", title="港志", added=i)
        group["entries"][shelves._entry(work)[0]] = work
    atomic_write(shelves._path(), {"version": 1, "groups": {"later": group}})
    reads = []
    resolve = metadata.personal
    def observe(source, key):
        reads.append(key)
        return resolve(source, key)
    monkeypatch.setattr(metadata, "personal", observe)
    assert client.get("/api/shelves/later").json["total"] == 1000 and reads == []
    assert save(client, 0).status_code == 200
    reads.clear()
    assert client.get("/api/shelves/later", query_string={"q": CUSTOM["title"]}).json["total"] == 1
    assert reads == [KEY]
