"""Retiring a catalog removes online entry points while preserving personal archives."""
import io
import json
from pathlib import Path

import pytest
from PIL import Image


OLD_KEYS = ("wukong_friends", "peppercarrot")


def write_json(path, content):
    path.write_text(json.dumps(content, ensure_ascii=False), encoding="utf-8")
    return path.read_bytes()


@pytest.fixture
def archive(isolated_comic_library, monkeypatch):
    from engine.manga import downloader
    from server import manga_api, state

    client, root = isolated_comic_library
    # Exercise real registry lookups. Each retired source must resolve to no adapter.
    for name in ("_manga_adapter", "_manga_read_adapter"):
        monkeypatch.setattr(manga_api, name, getattr(state, name))
    monkeypatch.setattr(state, "DATA_DIR", str(root))
    monkeypatch.setattr(manga_api, "_manga_stats_request", lambda *args: None)

    def unexpected(*args, **kwargs):
        pytest.fail("retired source made a remote image request")

    monkeypatch.setattr(downloader, "fetch_image_checked", unexpected)
    return client, root


def test_retired_sources_absent_from_catalog_groups_and_saved_diagnostics(archive, monkeypatch):
    from engine.manga import manager, verify
    from server import capabilities, diag

    client, root = archive
    verified = root / "verified.json"
    monkeypatch.setattr(verify, "VERIFIED_FILE", str(verified))
    keys = (*OLD_KEYS, "xkcd")
    original = write_json(verified, {"items": [dict(key=k, status="verified", stages={}) for k in keys]})
    members = [dict(kind="manga", key=k, name=k) for k in OLD_KEYS]
    groups = root / "source_groups.json"
    saved = write_json(groups, {"old": dict(name="我的分组", revision=1, members=members)})

    for path in ("/api/manga/sources", "/api/manga/catalog", "/api/source-groups"):
        sources = {row["key"] for row in client.get(path).get_json()["sources"]}
        assert "xkcd" in sources and sources.isdisjoint(OLD_KEYS)
    group, = client.get("/api/source-groups").get_json()["groups"]
    assert group["members"] == [dict(member, state="missing") for member in members]
    diagnostics = "\n".join(diag._manga_lines())
    result = client.get("/api/manga/sources/verify/results").get_json()
    assert [row["key"] for row in result["items"]] == ["xkcd"]
    assert result["total"] == result["summary"]["verified"] == 1
    for key in OLD_KEYS:
        assert key in manager.RETIRED_SOURCE_KEYS
        assert key not in capabilities.SOURCE_REQUIREMENTS and manager.adapter_class(key) is None
        assert key not in diagnostics
        check = f"/api/manga/sources/{key}/sample-check"
        assert client.get(check).status_code == client.post(check).status_code == 404
        assert client.post("/api/manga/sources/verify", json={"keys": [key]}).status_code == 404
        assert client.get("/api/diagnostics/latency", query_string={"source": key}).status_code == 404
        assert client.get("/api/manga/browse", query_string={"source": key}).status_code == 404
        assert client.get("/api/source-groups/old/search", query_string={
            "kind": "manga", "source": key, "q": "归档"}).status_code == 409
    assert groups.read_bytes() == saved and verified.read_bytes() == original


@pytest.mark.parametrize("source", OLD_KEYS)
def test_archived_chapters_readable_from_library_favorites_and_history(archive, source):
    from server import manga_api as api

    client, root = archive
    comic = "edition"
    base = root / "downloads" / source / comic
    chapter = base / "001"
    chapter.mkdir(parents=True)
    pages = []
    for i in range(2):
        stream = io.BytesIO()
        Image.new("RGB", (32, 32), (i, 128, 42)).save(stream, format="PNG", compress_level=i * 9)
        pages.append(stream.getvalue())
        (chapter / f"{i:04}.png").write_bytes(pages[i])
    assert len(pages[0]) > 1000 >= len(pages[1])
    record = dict(source=source, comic_id=comic, title="存档作品", author="同一作者",
                  cover="https://archive.invalid/cover.jpg")
    ident = f"{source}:{comic}"
    files = {
        base / "_info.json": dict(record, chapters=[
            dict(id="001", name="第一话", download_page_count=2), dict(id="002", name="第二话")]),
        Path(api.MANGA_LIBRARY_FILE): [dict(record, chapters=1, images=2, status="done")],
        Path(api.MANGA_FAV_FILE): {ident: record},
        Path(api.MANGA_HISTORY_FILE): {ident: dict(title=record["title"], chapter_id="001", idx=1, ts=1)},
    }
    originals = {path: write_json(path, value) for path, value in files.items()}
    for path, field in (("library", "comics"), ("favorites", "favorites"), ("history", "history")):
        row, = client.get("/api/manga/" + path).get_json()[field]
        assert (row["source"], row["comic_id"], row["title"]) == (source, comic, record["title"])
    inbox = client.get("/api/manga/inbox").get_json()
    assert inbox["pending"] == 0 and not any(inbox["counts"].values())
    related = client.get("/api/related", query_string={
        "kind": "manga", "source": "xkcd", "key": "another", "author": record["author"]})
    assert related.get_json()["entries"] == []

    path = f"/api/manga/{source}/{comic}"
    for query in ("", "?catalog=local"):
        detail = client.get(path + query).get_json()
        assert detail["local_only"] and detail["downloaded"] == ["001"]
        assert [row["id"] for row in detail["chapters"]] == ["001"]
        assert not detail["recommend"] and not detail["cover"]
        result = client.get(path + "/chapter/001/urls" + query).get_json()
        assert result["count"] == 2 and all(row["local"] for row in result["images"])
        for page, row in zip(pages, result["images"]):
            image = client.get(row["url"])
            assert image.status_code == 200 and image.data == page
    assert client.get(path + "/chapter/002/urls?catalog=local").status_code == 404
    assert client.get(path + "/cover").status_code == 404
    (base / "cover.png").write_bytes(pages[0])
    assert client.get(path + "/cover").data == pages[0]
    proxy = client.get("/api/manga/cover", query_string={"source": source, "url": record["cover"]})
    assert proxy.status_code == 404
    assert client.post(path + "/download", json={"title": "新任务"}).status_code == 404
    assert client.post(path + "/download-new", json={"new_chapters": ["002"]}).status_code == 404
    assert not api._manga_dl._tasks
    task = {"source": source, "status": "paused", "chapters": ["002"]}
    api._manga_dl._tasks[ident] = task.copy()
    resume = client.post("/api/manga/download/resume", query_string={"source": source, "cid": comic})
    assert resume.status_code == 404 and api._manga_dl._tasks[ident] == task
    assert client.post("/api/manga/favorites/check-updates").get_json()["started"] == 0
    assert client.post("/api/manga/library/check-updates").get_json()["total"] == 0
    assert {path: path.read_bytes() for path in originals} == originals

    # Older or interrupted downloads may have real pages but no usable catalog.
    (base / "_info.json").unlink()
    for query in ("", "?catalog=local"):
        detail = client.get(path + query).get_json()
        assert detail["local_only"] and detail["downloaded"] == ["001"]
        assert [row["id"] for row in detail["chapters"]] == ["001"]
        assert client.get(path + "/chapter/001/img/1" + query).data == pages[1]
