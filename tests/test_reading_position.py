import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from test_book_transfer import libraries as libraries  # noqa: PLC0414
from test_manga_local_media import page

from engine.app_utils import cache_key_of
from server import novel_api

API = "/api/reading-position/"


@pytest.fixture
def shelf(libraries):
    client, use = libraries
    return client, use("restore")


def post(client, action, work, **values):
    return client.post(API + action, json=dict(work=work, **values))


def novel(client, extra):
    raw = (
        "第一章 出发\n船从北岸启航。\n" + extra + "\n第二章 靠岸\n船留在北岸。\n"
    ).encode()
    reply = client.post(
        "/api/books/import", query_string={"filename": "河岸测绘.txt"}, data=raw
    )
    assert reply.status_code == 201, reply.json
    key = reply.json["key"]
    directory = Path(novel_api.BOOKS_DIR) / key
    return {"kind": "novel", "key": key}, json.loads(
        (directory / "_state.json").read_text()
    )["chapters"]


def save_novel(client, work, row, i, pct):
    response = client.post(
        f"/api/books/{work['key']}/progress",
        json={"idx": i, "name": row["name"], "chapter_url": row["url"], "pct": pct},
    )
    assert response.status_code == 200, response.json


def test_removed_edition_duplicate_headings_and_two_simultaneous_confirmations(shelf):
    client, _ = shelf
    old, initial = novel(client, "初版调查")
    new, revised = novel(client, "第二章 靠岸\n提前停靠。")
    assert len(initial) == 2 and len(revised) == 3
    save_novel(client, old, initial[-1], 2, 47)
    save_novel(client, new, revised[0], 1, 12)
    assert client.delete("/api/books/" + old["key"]).status_code == 200
    found = post(client, "history", new, query="河岸测绘")
    assert (
        found.json["total"] == 1 and found.json["items"][0]["work"]["key"] == old["key"]
    )
    review = post(client, "preview", new, previous=old, limit=1)
    assert review.status_code == 200, review.json
    receipt = review.json
    assert (
        receipt["old"]["position"] == "47%" and receipt["current"]["position"] == "12%"
    )
    assert receipt["suggestion"] is None and receipt["next_offset"] == 1
    narrowed = post(client, "preview", new, previous=old, query="靠岸", offset=1).json
    assert narrowed["revision"] == receipt["revision"] and narrowed["total"] == 2
    wanted = narrowed["chapters"][0]
    assert wanted["index"] == 3 and wanted["can_keep_position"]

    where = {
        "previous": old,
        "revision": receipt["revision"],
        "chapter_id": wanted["id"],
        "position": "previous",
    }
    barrier = threading.Barrier(2)

    def apply():
        with client.application.test_client() as other:
            barrier.wait(timeout=6)
            return post(other, "apply", new, **where).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        answers = [pool.submit(apply) for _ in range(2)]
        assert sorted(f.result(timeout=10) for f in answers) == [200, 409]
    loc = client.get("/api/books/" + new["key"] + "/progress").json
    assert (loc["idx"], loc["pct"], loc["chapter_url"]) == (3, 47, wanted["id"])
    old_loc = client.get("/api/books/" + old["key"] + "/progress").json
    assert (old_loc["idx"], old_loc["pct"]) == (2, 47)

    # Reimporting identical bytes restores the exact edition directly.
    restored, rows = novel(client, "初版调查")
    assert restored == old and rows == initial
    assert (
        client.get("/api/books/" + old["key"] + "/progress").json["chapter_url"]
        == initial[-1]["url"]
    )


def test_changed_old_current_and_target_previews_cannot_overwrite(shelf):
    client, _ = shelf
    old, a = novel(client, "原本")
    new, b = novel(client, "修订")
    save_novel(client, old, a[0], 1, 32)

    def review():
        p = post(client, "preview", new, previous=old).json
        assert p["suggestion"]["id"] == b[0]["url"]
        return {
            "previous": old,
            "revision": p["revision"],
            "chapter_id": b[0]["url"],
            "position": "start",
        }

    first = review()
    save_novel(client, old, a[0], 1, 48)
    assert post(client, "apply", new, **first).status_code == 409
    second = review()
    save_novel(client, new, b[-1], 2, 29)
    assert post(client, "apply", new, **second).status_code == 409
    third = review()
    path = (
        Path(novel_api.BOOKS_DIR) / new["key"] / (cache_key_of(b[0]["url"]) + ".cache")
    )
    path.write_text(path.read_text() + "\n修订版新增正文")
    assert post(client, "apply", new, **third).status_code == 409
    assert client.get("/api/books/" + new["key"] + "/progress").json["pct"] == 29
    claimed = post(client, "apply", new, **review())
    assert (
        claimed.status_code == 200
        and client.get("/api/books/" + new["key"] + "/progress").json["pct"] == 0
    )


def test_manga_page_validation_and_only_actual_reads_affect_unread(shelf):
    from server.manga_inbox import chapter_notices

    client, root = shelf
    new = {"kind": "manga", "source": "mangadex", "key": "shore"}
    old = {**new, "key": "removed"}
    directory = root / "manga" / "downloads" / "mangadex" / "shore"
    chapters = []
    for n in range(1, 4):
        row = {"id": f"u{n}", "name": f"第{n}話", "download_page_count": n}
        folder = directory / row["id"]
        page(folder)
        for p in range(1, n):
            (folder / f"{p:04}.jpg").write_bytes((folder / "0000.jpg").read_bytes())
        chapters.append(row)
    (directory / "_info.json").write_text(
        json.dumps({"title": "海岸", "chapters": chapters})
    )

    def read(work, cid, name, pg):
        assert (
            client.post(
                "/api/manga/history",
                json={
                    "source": work["source"],
                    "comic_id": work["key"],
                    "chapter_id": cid,
                    "chapter_label": name,
                    "title": "海岸",
                    "idx": 0,
                    "pos": f"{name} P{pg}",
                },
            ).status_code
            == 200
        )

    read(old, "other", "第03话", 2)
    read(new, "u2", "第2話", 1)
    p = post(client, "preview", new, previous=old).json
    assert p["suggestion"]["id"] == "u3"
    assert [c["can_keep_position"] for c in p["chapters"]] == [False, True, True]
    values = {"previous": old, "revision": p["revision"], "position": "previous"}
    assert post(client, "apply", new, chapter_id="u1", **values).status_code == 400
    assert post(client, "apply", new, chapter_id="u3", **values).status_code == 200
    current = client.get(
        "/api/manga/history",
        query_string={"source": new["source"], "comic_id": new["key"]},
    ).json["history"][0]
    assert current["pos"] == "第3話 P2" and current["read_chapter_ids"] == ["u2"]
    notices = list(
        chapter_notices(
            {"chapters": chapters, "added": {"u3": ["review", 5]}},
            current,
            {"u2"},
            set(),
        )
    )
    assert any(kind == "review" and ch["id"] == "u3" for kind, ch, _, _ in notices)
    read(new, "u1", "第1話", 1)
    current = client.get(
        "/api/manga/history", query_string={"source": "mangadex", "comic_id": "shore"}
    ).json["history"][0]
    assert set(current["read_chapter_ids"]) == {"u1", "u2"}
    read(new, "u3", "第3話", 2)
    current = client.get(
        "/api/manga/history", query_string={"source": "mangadex", "comic_id": "shore"}
    ).json["history"][0]
    assert set(current["read_chapter_ids"]) == {"u1", "u2", "u3"}


def test_search_old_positions_beyond_recent_window_and_encoded_failures(shelf):
    client, _ = shelf
    work, chapters = novel(client, "最终版")
    path = Path(novel_api.BOOK_PROGRESS_FILE)
    rows = {
        f"old-{i}": {
            "idx": 1,
            "ts": i,
            "name": "原章名",
            "book_title": "旧书目",
            "pct": 31,
        }
        for i in range(560)
    }
    path.write_text(json.dumps(rows))
    last = post(client, "history", work, offset=550, limit=12).json
    assert (last["total"], len(last["items"]), last["next_offset"]) == (560, 10, None)
    assert post(client, "history", work, query="old-17").json["total"] == 11
    for bad in (
        {"kind": "novel", "key": "../别的书"},
        {"kind": "manga", "source": "komga", "key": "wrong"},
    ):
        assert post(client, "history", bad).status_code == 400
    assert post(client, "preview", work, previous=work).status_code == 400
    old = {"kind": "novel", "key": "old-42"}
    p = post(client, "preview", work, previous=old).json
    path.write_text("broken")
    assert (
        post(
            client,
            "apply",
            work,
            previous=old,
            revision=p["revision"],
            chapter_id=chapters[0]["url"],
            position="start",
        ).status_code
        == 503
    )
    assert path.read_text() == "broken"


def test_earlier_device_backup_can_restore_old_progress_to_revised_local_copy(
    libraries,
):
    from test_book_transfer import confirm, export, stage

    client, use = libraries
    use("device-a")
    old, chapters = novel(client, "第一台设备的原件")
    save_novel(client, old, chapters[-1], 2, 82)
    source_path = Path(novel_api.BOOK_PROGRESS_FILE)
    data = json.loads(source_path.read_text())
    del data[old["key"]][
        "book_title"
    ]  # Earlier release saved only chapter and percentage.
    source_path.write_text(json.dumps(data))
    bundle = export(client, kind="novel", key=old["key"])
    use("device-b")
    assert confirm(client, stage(client, bundle)).status_code == 200
    assert client.delete("/api/books/" + old["key"]).status_code == 200
    target, updated = novel(client, "第二台设备收到修订本")
    history = post(client, "history", target, query="河岸测绘").json
    assert history["total"] == 1 and history["items"][0]["title"] == "河岸测绘"
    p = post(client, "preview", target, previous=old).json
    assert p["old"]["title"] == "河岸测绘" and p["current"] is None
    response = post(
        client,
        "apply",
        target,
        previous=old,
        revision=p["revision"],
        chapter_id=p["suggestion"]["id"],
        position="previous",
    )
    assert response.status_code == 200
    restored = client.get("/api/books/" + target["key"] + "/progress").json
    assert (restored["idx"], restored["pct"], restored["chapter_url"]) == (
        2,
        82,
        updated[-1]["url"],
    )
