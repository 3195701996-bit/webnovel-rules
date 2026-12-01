import json
import os
from pathlib import Path

import pytest
from test_manga_local_media import media_env, page  # noqa: F401

from engine.app_utils import cache_key_of
from engine.novel_locations import chapter_text
from server import manga_api, novel_api, state

BASE = "/api/storage/retention"


@pytest.fixture
def library(tmp_path, monkeypatch, media_env):  # noqa: F811
    client, downloads, cache = media_env
    books = tmp_path / "books"
    books.mkdir()
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(books))
    monkeypatch.setattr(
        novel_api, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json")
    )
    monkeypatch.setattr(manga_api, "MANGA_HISTORY_FILE", str(tmp_path / "history.json"))
    monkeypatch.setattr(
        novel_api,
        "get_by_uid",
        lambda uid: {"uid": uid, "enabled": True} if uid == "survey" else None,
    )
    return client, books, downloads, cache


def preview(client, work):
    result = client.post(BASE + "/preview", json={"work": work})
    assert result.status_code == 200, result.json
    return result.json


def policy(client, work, latest=1, enabled=True):
    generation = preview(client, work)["policy_revision"]
    resp = client.put(
        BASE + "/policy",
        json={
            "work": work,
            "revision": generation,
            "policy": {"enabled": enabled, "keep_latest": latest},
        },
    )
    assert resp.status_code == 200, resp.json
    return preview(client, work)


def apply(client, work, rev, *ids):
    return client.post(
        BASE + "/apply", json={"work": work, "revision": rev, "chapter_ids": list(ids)}
    )


def make_manga(downloads, key):
    base = downloads / "mangadex" / key
    units = []
    for n in range(1, 8):
        page(base / f"c{n}")
        units.append(
            {
                "id": f"c{n}",
                "name": f"第{n}话",
                "download_page_count": 1,
                "local_archive": n == 5,
            }
        )
    (base / "_info.json").write_text(json.dumps({"chapters": units}))
    return base


def manga_cursor(key, ids, current):
    data = {
        f"mangadex:{key}": {
            "chapter_id": current,
            "idx": int(current[1:]),
            "read_chapter_ids": ids,
            "read_chapters": [{"id": i} for i in ids],
        }
    }
    Path(manga_api.MANGA_HISTORY_FILE).write_text(json.dumps(data))


def test_manga_skips_holes_protects_current_latest_archive_and_recovers_subset(library):
    client, _, downloads, cache = library
    work = {"kind": "manga", "source": "mangadex", "key": "tide"}
    book = make_manga(downloads, "tide")
    manga_cursor("tide", ["c1", "c3", "c4", "c5", "c6", "c7"], "c4")
    old = preview(client, work)
    assert not old["policy"]["enabled"] and not old["chapters"]
    p = policy(client, work, 2)
    assert [r["id"] for r in p["chapters"]] == ["c1", "c3"]
    assert p["candidate_bytes"] == 2 * (book / "c1/0000.jpg").stat().st_size
    snapshots = Path(manga_api.MANGA_HISTORY_FILE).read_bytes()
    for ids in (["c4"], ["c1", "c1"], []):
        assert apply(client, work, p["revision"], *ids).status_code == 400
    other = {**work, "key": "another"}
    assert not preview(client, other)["policy"]["enabled"]
    cached = cache / "mangadex" / "tide"
    page(cached / "c1")
    assert apply(client, work, p["revision"], "c1").status_code == 409
    p = preview(client, work)
    result = apply(client, work, p["revision"], "c1")
    assert (
        result.status_code == 200
        and result.json["freed_bytes"] == p["chapters"][0]["bytes"]
    )
    assert not (book / "c1").exists() and not (cached / "c1").exists()
    assert [r["id"] for r in preview(client, work)["chapters"]] == ["c3"]
    assert all((book / f"c{n}/0000.jpg").is_file() for n in range(2, 8))
    assert Path(manga_api.MANGA_HISTORY_FILE).read_bytes() == snapshots


def test_stale_policy_or_read_position_never_removes_a_protected_file(library):
    client, _, downloads, _ = library
    base = make_manga(downloads, "harbor")
    w = {"kind": "manga", "source": "mangadex", "key": "harbor"}
    manga_cursor("harbor", ["c1", "c2"], "c2")
    p = policy(client, w)
    manga_cursor("harbor", ["c1", "c2"], "c1")
    assert apply(client, w, p["revision"], "c1").status_code == 409
    now = preview(client, w)
    assert [r["id"] for r in now["chapters"]] == ["c2"]
    assert policy(client, w, enabled=False)["chapters"] == []
    assert apply(client, w, now["revision"], "c2").status_code == 409
    assert (
        client.put(
            BASE + "/policy",
            json={
                "work": w,
                "revision": now["policy_revision"],
                "policy": {"enabled": True, "keep_latest": 0},
            },
        ).status_code
        == 409
    )
    for i in (1, 2):
        assert (base / f"c{i}/0000.jpg").exists()


def test_imports_unknown_files_archives_and_legacy_label_only_are_retained(library):
    client, _, downloads, _ = library
    w = {"kind": "manga", "source": "mangadex", "key": "archive"}
    base = make_manga(downloads, "archive")
    manga_cursor("archive", ["c1", "c2", "c3"], "c3")
    (base / "c1" / "local-note.txt").write_text("私人的批注")
    (base / "c2" / "0001.jpg").symlink_to(base / "c1" / "0000.jpg")
    assert not policy(client, w, 0)["chapters"]
    assert policy(client, {**w, "source": "local_cbz"}, 0)["protected_reason"]
    (base / "original.cbz").write_bytes(b"original bytes")
    assert preview(client, w)["protected_reason"]


def test_novel_full_verified_coverage_not_highest_chapter(library):
    client, books, _, _ = library
    key = "shore"
    book = books / key
    book.mkdir()
    w = {"kind": "novel", "key": key}
    chapters = [
        {"url": f"https://example.org/reading/{i}", "name": f"测站{i}"}
        for i in range(1, 6)
    ]
    paths = [book / (cache_key_of(c["url"]) + ".cache") for c in chapters]
    raw = "上游💧采样点。\n下游测量站。"
    snapshot = {
        "book": {"book_url": "https://example.org/reading", "source_uid": "survey"},
        "chapters": chapters,
        "completed": [c["url"] for c in chapters],
    }
    (book / "_state.json").write_text(json.dumps(snapshot))
    for f in paths:
        f.write_text(raw)

    def seen(i, partial=False):
        c = chapters[i]
        r = chapter_text(c["name"], raw)["revision"]
        spans = [
            {"paragraph": j, "start": 0, "end": 2 if partial else len(s)}
            for j, s in enumerate(raw.splitlines())
        ]
        response = client.post(
            f"/api/books/{key}/recap/passages",
            json={"chapter_url": c["url"], "revision": r, "passages": spans},
        )
        assert response.status_code == 200, response.json

    seen(0)
    seen(1, True)
    seen(3)
    seen(4)
    seen(3)
    p = policy(client, w, 1)
    first = chapters[0]["url"]
    assert p["chapters"] == [{"id": first, "name": "测站1", "bytes": len(raw.encode())}]
    # A same-size revision and restored mtime still invalidate the old decision.
    times = paths[0].stat()
    paths[0].write_text(raw.replace("上游", "支流"))
    os.utime(paths[0], ns=(times.st_atime_ns, times.st_mtime_ns))
    assert apply(client, w, p["revision"], first).status_code == 409
    paths[0].write_text(raw)
    p = preview(client, w)
    from engine.cleaning_review import chapter_id

    exceptions = book.parent.parent / "novel_cleaning_exceptions.json"
    exceptions.write_text(json.dumps({key: [chapter_id(chapters[0])]}))
    assert apply(client, w, p["revision"], first).status_code == 409
    assert not preview(client, w)["chapters"] and paths[0].exists()
    exceptions.write_text("{}")
    p = preview(client, w)
    answer = apply(client, w, p["revision"], first)
    assert answer.status_code == 200 and answer.json["freed_bytes"] == len(raw.encode())
    assert first not in json.loads((book / "_state.json").read_text())["completed"]
    assert not paths[0].exists() and all(path.exists() for path in paths[1:])
    (book / "original.txt").write_text("手工导入")
    assert preview(client, w)["protected_reason"]


def test_active_manga_or_concurrent_replay_cannot_remove_the_same_chapter_twice(
    library,
):
    import threading
    from concurrent.futures import ThreadPoolExecutor

    client, _, downloads, _ = library
    base = make_manga(downloads, "dock")
    work = {"kind": "manga", "source": "mangadex", "key": "dock"}
    manga_cursor("dock", ["c1", "c2"], "c2")
    reviewed = policy(client, work)
    manager = manga_api._manga_dl
    with manager.reserve_work_media_delete("mangadex:dock") as lease:
        assert lease
        assert apply(client, work, reviewed["revision"], "c1").status_code == 409
        assert (base / "c1/0000.jpg").is_file()

    barrier = threading.Barrier(2)

    def confirm():
        with client.application.test_client() as session:
            barrier.wait(timeout=5)
            return apply(session, work, reviewed["revision"], "c1").status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = [pool.submit(confirm) for _ in range(2)]
        assert sorted(r.result(timeout=10) for r in replies) == [200, 409]
    assert not (base / "c1").exists()
    assert (base / "c2/0000.jpg").is_file()


def test_removed_novel_source_and_damaged_cursor_protect_existing_files(library):
    client, books, downloads, _ = library
    path = books / "old"
    path.mkdir()
    body = path / (cache_key_of("https://example.org/one") + ".cache")
    body.write_text("旧版留下的唯一正文")
    (path / "_state.json").write_text(
        json.dumps(
            {
                "book": {"source_uid": "removed", "book_url": "https://example.org"},
                "chapters": [{"url": "https://example.org/one"}],
            }
        )
    )
    old = policy(client, {"kind": "novel", "key": "old"}, 0)
    assert old["protected_reason"] and not old["chapters"] and body.is_file()

    base = make_manga(downloads, "ambiguous")
    work = {"kind": "manga", "source": "mangadex", "key": "ambiguous"}
    manga_cursor("ambiguous", ["c1", "c2"], "c2")
    p = policy(client, work)
    history = Path(manga_api.MANGA_HISTORY_FILE)
    raw = json.loads(history.read_text())
    raw["mangadex:ambiguous"].pop("chapter_id")
    history.write_text(json.dumps(raw))
    assert apply(client, work, p["revision"], "c1").status_code == 409
    assert preview(client, work)["protected_reason"]
    history.write_text("{")
    assert client.post(BASE + "/preview", json={"work": work}).status_code == 409
    assert (base / "c1/0000.jpg").is_file()
