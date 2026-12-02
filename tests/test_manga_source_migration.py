import json
import time
from pathlib import Path

import pytest
import test_book_transfer

from server import manga_api, state

libraries = test_book_transfer.libraries
OLD = {"kind": "manga", "source": "baozi", "key": "estuary"}
TARGET = {"kind": "manga", "source": "mangadex", "key": "estuary"}
API = "/api/manga/source-migration/"
OLD_NAMES = {"a": "第1话 海堤", "c": "第03話 潮位", "x": "路线附图", "f": "第5话 返航"}
CHAPTERS = [
    ("vol", "第3卷"),
    ("n1", "第1话 海堤"),
    ("n2", "第2话"),
    ("n3", "第3话 河口"),
    ("other3", "第3话 支流"),
    ("range", "第3-4话"),
    ("n4", "第4话"),
    ("n5", "第5话 返航"),
]


def read(client, work, cid, name, page, idx):
    response = client.post(
        "/api/manga/history",
        json={
            "source": work["source"],
            "comic_id": work["key"],
            "title": "河口图册",
            "chapter_id": cid,
            "chapter_label": name,
            "pos": f"{name} P{page}",
            "idx": idx,
        },
    )
    assert response.status_code == 200, response.data


def post(client, action, **fields):
    return client.post(API + action, json={"work": TARGET, "previous": OLD, **fields})


def stored():
    return json.loads(Path(manga_api.MANGA_HISTORY_FILE).read_text())


@pytest.fixture
def migration_library(libraries, monkeypatch):
    client, use = libraries
    root = use("source-migration")
    monkeypatch.setattr(state, "_manga_chapters_cache", {})
    monkeypatch.setattr(state, "_CHAPTER_IMAGES_CACHE", {})

    # Detail only needs the provider name on a fresh disk cache hit.
    class Adapter:
        name = "测绘图册"

    monkeypatch.setattr(manga_api, "_manga_adapter", lambda source: Adapter())
    root_cache = Path(state.MANGA_CACHE_DIR) / TARGET["source"] / TARGET["key"]
    root_cache.mkdir(parents=True)
    path = root_cache / "_info_full.json"
    detail = {
        "title": "河口图册（新源）",
        "id": TARGET["key"],
        "source": TARGET["source"],
        "volumes": [{"id": "vol", "name": "第3卷"}],
        "chapters": [{"id": cid, "name": name} for cid, name in CHAPTERS if cid != "vol"],
    }
    path.write_text(json.dumps({"ts": time.time(), "data": detail}))
    for cid in ["a", "f", "x", "c"]:
        read(client, OLD, cid, OLD_NAMES[cid], 3, {"a": 0, "c": 2, "x": 5, "f": 4}[cid])
    fav = Path(manga_api.MANGA_FAV_FILE)
    fav.write_text(json.dumps({"baozi:estuary": {"title": "河口图册", "added": 12345}}))
    yield client, root, path, fav


def select(old_id, target):
    return {"old_id": "id:" + old_id, "chapter_id": target}


def test_review_and_atomic_union_without_downloading(migration_library):
    client, root, _path, fav = migration_library
    read(client, TARGET, "n5", "第5话 返航", 2, 7)
    before, original_favorite = stored(), fav.read_bytes()
    p = post(client, "preview").json
    items = {r["id"]: r for r in p["items"]}
    assert set(items) == set(OLD_NAMES)
    assert [(c["id"], c["match"]) for c in items["a"]["candidates"]] == [("n1", "exact")]
    assert {(c["id"], c["match"]) for c in items["c"]["candidates"]} == {
        ("n3", "number"),
        ("other3", "number"),
    }
    assert items["x"]["candidates"] == [] and items["c"]["cursor"]
    assert not any(c["can_keep_page"] for c in items["c"]["candidates"])
    assert p["current"]["position"] == "第 2 页" and p["old"]["position"] == "第 3 页"
    assert stored() == before
    selected = [select("a", "n1")]
    # A bad selection, mismatched cursor, or unverified page aborts the whole update.
    for extra in [
        {"selected": [*selected, select("x", "n2")]},
        {"selected": [*selected, select("c", "other3")], "cursor": dict(select("c", "n3"), position="start")},
        {"cursor": dict(select("a", "n1"), position="start")},
        {"cursor": dict(select("c", "n3"), position="previous")},
    ]:
        fields = {"revision": p["revision"], "selected": selected, **extra}
        assert post(client, "apply", **fields).status_code in (400, 409)
        assert stored() == before
    ok = post(
        client,
        "apply",
        revision=p["revision"],
        selected=selected,
        cursor=dict(select("c", "n3"), position="start"),
    )
    assert ok.status_code == 200, ok.data
    old, new = stored()["baozi:estuary"], stored()["mangadex:estuary"]
    assert old == before["baozi:estuary"] and fav.read_bytes() == original_favorite
    assert (
        set(new["read_chapter_ids"]) == {"n1", "n5"}
        and new["chapter_id"] == "n3"
        and new["pos"].endswith(" P1")
    )
    fetched = client.get("/api/manga/history?source=mangadex&comic_id=estuary").json["history"][0]
    assert set(fetched["read_chapter_ids"]) == {"n1", "n5"}
    assert not (root / "manga/downloads/mangadex/estuary").exists()
    assert post(client, "apply", revision=p["revision"], selected=selected).status_code == 409
    assert (
        client.post("/api/reading-position/preview", json={"work": TARGET, "previous": OLD}).json["chapters"]
        == []
    )


@pytest.mark.parametrize("change", ["target", "source", "checked", "page"])
def test_stale_changes_leave_both_editions_untouched(migration_library, change):
    client, _, path, _ = migration_library
    pages = path.parent / "n3_imgs.json"
    pages.write_text(json.dumps({"v": 2, "urls": ["https://example.invalid/p"] * 3}))
    p = post(client, "preview").json
    assert next(c for r in p["items"] if r["cursor"] for c in r["candidates"] if c["id"] == "n3")[
        "can_keep_page"
    ]
    if change == "page":
        pages.write_text(json.dumps({"v": 2, "urls": ["https://example.invalid/p"]}))
    elif change == "checked":
        state._manga_save_checked_catalog("mangadex", "estuary", [{"id": "replaced", "name": "第3话 河口"}])
    else:
        read(client, TARGET if change == "target" else OLD, "new", "第7话", 1, 6)
    before = stored()
    reply = post(
        client,
        "apply",
        revision=p["revision"],
        selected=[select("a", "n1")],
        cursor=dict(select("c", "n3"), position="previous"),
    )
    assert reply.status_code == 409 and stored() == before


def test_read_only_first_migration_aliases_and_empty_online_catalog(migration_library):
    client, _, path, fav = migration_library
    before = fav.read_bytes()
    p = post(client, "preview").json
    result = post(client, "apply", revision=p["revision"], selected=[select("c", "other3")], cursor=None)
    assert result.status_code == 200
    new = stored()["mangadex:estuary"]
    assert new["read_chapter_ids"] == ["other3"] and not {"idx", "pos", "chapter_id"} & new.keys()
    assert not client.get("/api/manga/mangadex/estuary").json.get("resume")
    assert fav.read_bytes() == before
    path.unlink()
    assert post(client, "preview").status_code == 409
    for oldsrc in ["copymanga", "copymanga_web"]:
        res = client.post(
            API + "preview",
            json={"work": dict(TARGET, source="copymanga_web"), "previous": dict(OLD, source=oldsrc)},
        )
        assert res.status_code == 400
    assert post(client, "preview", work=dict(TARGET, source="local_cbz")).status_code == 400


def test_claimed_cursor_is_independent_of_read_set(migration_library):
    client, *_ = migration_library
    rows = stored()
    old = rows["baozi:estuary"]
    old.update(chapter_id="unread", chapter_label="第2话", pos="第2话 P1", position_claimed=True)
    Path(manga_api.MANGA_HISTORY_FILE).write_text(json.dumps(rows))
    p = post(client, "preview").json
    cursor = next(r for r in p["items"] if r["cursor"])
    assert cursor["id"] == "unread" and not cursor["read"]
    assert post(client, "apply", revision=p["revision"], selected=[select("unread", "n2")]).status_code == 400
    assert (
        post(
            client,
            "apply",
            revision=p["revision"],
            selected=[],
            cursor=dict(select("unread", "n2"), position="previous"),
        ).status_code
        == 200
    )
    assert stored()["mangadex:estuary"]["read_chapter_ids"] == []


def test_id_only_source_label_is_rechecked_and_unmatched_ids_remain_visible(migration_library):
    client, _, _, _ = migration_library
    records = stored()
    previous = records["baozi:estuary"]
    previous["read_chapter_ids"].extend(["legacy", "lost"])
    directory = Path(state.MANGA_CACHE_DIR) / "baozi" / "estuary"
    directory.mkdir(parents=True)
    old_info = directory / "_info_full.json"

    def catalog(label):
        old_info.write_text(json.dumps({"data": {"chapters": [{"id": "legacy", "name": label}]}}))

    catalog("第1话 海堤")
    Path(manga_api.MANGA_HISTORY_FILE).write_text(json.dumps(records))
    p = post(client, "preview").json
    items = {r["id"]: r for r in p["items"]}
    assert items["lost"]["candidates"] == [] and items["legacy"]["candidates"][0]["id"] == "n1"
    catalog("第2话")
    assert post(client, "apply", revision=p["revision"], selected=[select("legacy", "n1")]).status_code == 409
    assert stored() == records


def test_distinct_ordinals_and_compound_volumes():
    from server.manga_source_migration import ordinal

    assert ordinal("第03話河岸") == ordinal("Chapter 3: East") == "episode:3"
    assert ordinal("第03卷 港口") == "volume:3"
    assert ordinal("第3-4话 水位") == "episode:3-4"
    assert ordinal("第3.10话") != ordinal("第3.1话")
    for title in ["第1卷 第3话 港口", "第3话–第5话", "水位2024年", "24话的店长"]:
        assert ordinal(title) is None


def test_distinct_transports_share_history_but_target_catalog_remains_its_own(migration_library):
    client, _, _path, _ = migration_library
    for source, cid in [("copymanga", "first"), ("copymanga_web", "second")]:
        out = Path(state.MANGA_CACHE_DIR) / source / "copy"
        out.mkdir(parents=True)
        (out / "_info_full.json").write_text(
            json.dumps(
                {
                    "data": {
                        "id": "copy",
                        "source": source,
                        "chapters": [{"name": "第1话 海堤", "id": cid}],
                        "title": "异渠道图册",
                    }
                }
            )
        )
    copy_work = {"kind": "manga", "source": "copymanga_web", "key": "copy"}
    p = post(client, "preview", work=copy_work).json
    row = next(r for r in p["items"] if r["id"] == "a")
    assert [c["id"] for c in row["candidates"]] == ["second"]
    assert (
        post(
            client, "apply", work=copy_work, revision=p["revision"], selected=[select("a", "second")]
        ).status_code
        == 200
    )
    assert stored()["copymanga:copy"]["read_chapter_ids"] == ["second"]
    assert "copymanga_web:copy" not in stored()


def test_unreadable_target_read_set_is_not_replaced(migration_library):
    client, *_ = migration_library
    p = post(client, "preview").json
    rows = stored()
    rows["mangadex:estuary"] = {"read_chapters": "legacy-corrupt"}
    path = Path(manga_api.MANGA_HISTORY_FILE)
    path.write_text(json.dumps(rows))
    before = path.read_bytes()
    result = post(client, "apply", revision=p["revision"], selected=[select("a", "n1")])
    assert result.status_code == 503 and path.read_bytes() == before


def test_index_only_and_coincidental_cross_source_id_offer_no_target(migration_library):
    client, *_ = migration_library
    rows = stored()
    rows["baozi:estuary"] = {
        "idx": 2,
        "title": "河口图册",
        "read_chapter_ids": ["n2"],
        "read_chapters": [{"id": "n2", "label": "未收录的测站图"}],
    }
    Path(manga_api.MANGA_HISTORY_FILE).write_text(json.dumps(rows))
    p = post(client, "preview").json
    assert len(p["items"]) == 2 and not any(r["candidates"] for r in p["items"])
    assert next(r for r in p["items"] if r["cursor"])["name"] == "原目录第 3 项（只有序号）"
    assert post(client, "apply", revision=p["revision"], selected=[select("n2", "n2")]).status_code == 400
    assert stored() == rows


def test_first_partial_download_keeps_confirmed_ids_across_duplicate_labels(migration_library):
    from test_cbz_import import png

    client, root, path, _ = migration_library
    catalog = json.loads(path.read_bytes())
    chapters = [
        {"id": "wanted", "name": "3: 河口", "group": "Vol.2"},
        {"id": "other", "name": "3: 河口", "group": "Vol.1"},
        {"id": "side", "name": "3: 番外 夜测"},
        {"id": "extra-group", "name": "3: 附页", "group": "番外"},
    ]
    catalog["data"]["chapters"] = chapters
    path.write_text(json.dumps(catalog))
    review = post(client, "preview").json
    candidates = next(r for r in review["items"] if r["cursor"])["candidates"]
    assert {r["id"] for r in candidates} == {"other", "wanted"}
    pair = select("c", "wanted")
    for invalid in ("vol", "side", "extra-group"):
        assert post(client, "apply", revision=review["revision"], selected=[select("c", invalid)]).status_code == 400
    assert post(client, "apply", revision=review["revision"], selected=[pair], cursor={**pair, "position": "start"}).status_code == 200
    saved = stored()
    directory = root / "manga/downloads/mangadex/estuary"
    wrong = directory / "other"
    wrong.mkdir(parents=True)
    (wrong / "0000.png").write_bytes(png("green"))
    (directory / "_info.json").write_text(json.dumps({**catalog["data"], "chapters": chapters}))
    url = "/api/manga/mangadex/estuary?catalog=local"
    partial = client.get(url).json
    assert [c["id"] for c in partial["chapters"]] == ["other"]
    assert partial["resume"]["index"] == -1 and not partial["resume"]["exact"]
    assert partial["resume"]["record_id"] == "wanted" and not partial["resume"]["matched_id"]
    assert manga_api._manga_read_id_set(saved["mangadex:estuary"], partial["chapters"]) == {"wanted"}
    right = directory / "wanted"
    right.mkdir()
    (right / "0000.png").write_bytes(png("blue"))
    full = client.get(url).json
    assert full["resume"]["matched_id"] == "wanted" and full["resume"]["exact"]
    assert stored() == saved

    # Reading the chosen page consumes the claimed cursor. Its explicit identity
    # still survives the next partial download and older records of transport aliases.
    read(client, TARGET, "wanted", "3: 河口", 1, 0)
    used = stored()["mangadex:estuary"]
    assert not used.get("position_claimed")
    partial_rows = [chapters[1]]
    legacy = {"read_chapters": [{"id": "wanted", "label": "3: 河口"}]}
    merged = manga_api._merge_identity_values([("old", legacy), ("new", used)])
    assert manga_api._manga_read_id_set(merged, partial_rows) == {"wanted"}
    assert manga_api._resolve_reading_position(partial_rows, merged)["index"] == -1
