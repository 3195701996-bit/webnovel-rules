"""Migrate the independent protobuf fixture through the public backup endpoints."""

import gzip
import io
import json
from pathlib import Path

import pytest
import test_book_transfer

from server import manga_api, shelves, state

libraries = test_book_transfer.libraries
BACKUP = (Path(__file__).parent / "fixtures/mihon-library.tachibk").read_bytes()
WORK = "11111111-2222-4333-8444-000000000100"
CHAPTERS = ["11111111-2222-4333-8444-" + f"{n:012d}" for n in (1, 2, 3)]
OPTIONS = {"favorites": True, "groups": True, "read": True, "resume": True}


def upload(client, action, raw=BACKUP, **form):
    return client.post(
        "/api/imports/mihon/" + action,
        data={"backup": (io.BytesIO(raw), "漫画.tachibk"), **form},
    )


@pytest.fixture
def library(libraries, monkeypatch):
    client, use = libraries
    root = use("mihon")
    (root / "manga").mkdir()
    monkeypatch.setattr(state, "_manga_chapters_cache", {})
    return client, root


def review(client):
    response = upload(client, "preview")
    assert response.status_code == 200, response.data
    rows = response.json["rows"]
    assert [r["status"] for r in rows] == ["ready", "unmatched"]
    selected = [{key: rows[0][key] for key in ("id", "version")}]
    return rows[0], {
        "revision": response.json["revision"],
        "selected": json.dumps(selected),
    }


def history():
    return json.loads(Path(manga_api.MANGA_HISTORY_FILE).read_text())[
        f"mangadex:{WORK}"
    ]


def test_migrate_sparse_reads_and_zero_based_page_without_local_catalog(library):
    client, root = library
    row, selection = review(client)
    assert row["key"] == WORK and row["groups"] == ["海洋"] and row["favorite"]
    assert (row["read_count"], row["unmatched_read_count"], row["can_resume"]) == (
        2,
        1,
        True,
    )
    assert not list(root.rglob("*.json"))
    response = upload(client, "apply", options=json.dumps(OPTIONS), **selection)
    assert response.json["rows"][0]["status"] == "imported", response.data
    assert (
        json.loads(Path(manga_api.MANGA_FAV_FILE).read_text())[f"mangadex:{WORK}"][
            "title"
        ]
        == "潮汐图录"
    )
    groups = json.loads(Path(shelves._path()).read_text())["groups"]
    assert [
        entry["key"]
        for g in groups.values()
        if g["name"] == "海洋"
        for entry in g["entries"].values()
    ] == [WORK]
    rec = history()
    assert set(rec["read_chapter_ids"]) == {CHAPTERS[0], CHAPTERS[2]}
    assert (
        rec["chapter_id"] == CHAPTERS[2]
        and rec["pos"] == "礁石 P7"
        and "idx" not in rec
    )
    assert rec["ts"] == pytest.approx(1690000000.123, abs=0.001, rel=0)
    entries = [{"id": cid, "name": "同名章"} for cid in reversed(CHAPTERS)]
    landing = manga_api._resolve_reading_position(entries, rec)
    assert landing["exact"] and landing["index"] == 0 and landing["by"] == "chapter_id"
    before = {f: f.read_bytes() for f in root.rglob("*.json")}
    response = upload(client, "apply", options=json.dumps(OPTIONS), **selection)
    assert response.json["rows"][0]["status"] == "unchanged"
    assert before == {f: f.read_bytes() for f in root.rglob("*.json")}


def test_preserve_newer_reading_position_and_respect_scope(library):
    client, _ = library
    newer = {
        "title": "潮汐图录",
        "source": "mangadex",
        "comic_id": WORK,
        "idx": 1,
        "chapter_id": CHAPTERS[1],
        "chapter_label": "灯塔",
        "pos": "灯塔 P4",
    }
    assert client.post("/api/manga/history", json=newer).status_code == 200
    previous = history()
    _, selection = review(client)
    options = dict(OPTIONS, favorites=False, groups=False)
    result = upload(client, "apply", options=json.dumps(options), **selection)
    assert result.json["rows"][0]["status"] == "imported"
    current = history()
    for field in ("idx", "chapter_id", "pos", "ts"):
        assert previous[field] == current[field]
    assert set(current["read_chapter_ids"]) == set(CHAPTERS)
    assert (
        not Path(manga_api.MANGA_FAV_FILE).exists()
        and not Path(shelves._path()).exists()
    )


def test_changed_backup_or_catalog_aborts_before_writing(library):
    client, root = library
    _, selection = review(client)
    modified = gzip.compress(gzip.decompress(BACKUP), mtime=1)
    assert (
        upload(
            client, "apply", raw=modified, options=json.dumps(OPTIONS), **selection
        ).status_code
        == 409
    )
    catalog = Path(state.MANGA_CACHE_DIR) / "mangadex" / WORK / "_info_full.json"
    catalog.parent.mkdir(parents=True)
    catalog.write_text(
        json.dumps(
            {"ts": 1, "data": {"chapters": [{"id": CHAPTERS[0], "name": "海湾"}]}}
        )
    )
    assert (
        upload(client, "apply", options=json.dumps(OPTIONS), **selection).status_code
        == 409
    )
    assert list(root.rglob("*.json")) == [catalog]


@pytest.mark.parametrize("raw", [b"data", BACKUP[:-5], gzip.compress(b"\x0a\x06\x08")],
                         ids=["unknown-container", "truncated-gzip", "malformed-protobuf"])
def test_broken_file_does_not_modify_library(library, raw):
    client, root = library
    assert upload(client, "preview", raw=raw).status_code == 400
    assert not list(root.rglob("*.json"))


@pytest.mark.parametrize(("raw", "error"), [
    (b"PK\x03\x04archive", "未识别此备份格式"),
    (BACKUP[:-5], "无法读取压缩备份"),
    (gzip.compress(b"\x28\x01"), "没有可识别的漫画书目"),
    (gzip.compress(b"\x0a\x02\x28\x01"), "未识别到作品标题或地址"),
], ids=["unsupported-zip", "truncated-gzip", "no-comics", "missing-title-and-url"])
def test_unknown_container_or_message_never_imports_zero_books(library, raw, error):
    client, root = library
    for action in ("preview", "apply"):
        response = upload(client, action, raw)
        assert response.status_code == 400 and error in response.json["error"]
    assert not list(root.rglob("*.json"))


def test_official_harbour_backup_recognized_by_payload_not_filename(library):
    client, root = library
    official = Path(__file__).with_name("fixtures") / "mihon-0.21.3-harbour.tachibk"
    for filename in ("harbour.tachibk", "harbour.proto.gz"):
        response = client.post("/api/imports/mihon/preview", data={"backup": (io.BytesIO(official.read_bytes()), filename)})
        assert response.status_code == 200, response.json
        ready = [r for r in response.json["rows"] if r["status"] == "ready"]
        assert len(ready) == 1 and ready[0]["groups"] == ["Harbour Charts"]
    assert not list(root.rglob("*.json"))


SUWAYOMI = (Path(__file__).parent / "fixtures/suwayomi-2.4.2373-harbour.tachibk").read_bytes()
SUWAYOMI_SOURCE = "2499283573021220255"
SUWAYOMI_WORK = "76baaf07-5678-4e79-b345-000000000078"


def test_actual_suwayomi_export_requires_explicit_source_and_binds_review(library):
    client, root = library
    first = upload(client, "preview", SUWAYOMI).json
    assert first["unmatched_sources"] == [{"id": SUWAYOMI_SOURCE, "name": ""}]
    assert all(row["status"] == "unmatched" for row in first["rows"])
    mapping = json.dumps({SUWAYOMI_SOURCE: "mangadex"})
    preview = upload(client, "preview", SUWAYOMI, source_map=mapping).json
    assert len(preview["rows"]) == 2 and all(row["status"] == "ready" for row in preview["rows"])
    row = next(row for row in preview["rows"] if row["key"] == SUWAYOMI_WORK)
    assert row["groups"] == ["Suwayomi Harbour"] and row["read_count"] == 2 and row["can_resume"]
    assert not list(root.rglob("*.json"))
    form = dict(revision=preview["revision"], selected=json.dumps([{k: row[k] for k in ("id", "version")}]),
                options=json.dumps(OPTIONS))
    for replacement in (None, json.dumps({SUWAYOMI_SOURCE: "copymanga"})):
        kwargs = {} if replacement is None else {"source_map": replacement}
        assert upload(client, "apply", SUWAYOMI, **form, **kwargs).status_code == 409
        assert not list(root.rglob("*.json"))
    result = upload(client, "apply", SUWAYOMI, source_map=mapping, **form)
    assert result.json["rows"][0]["status"] == "imported", result.json
    rec = json.loads(Path(manga_api.MANGA_HISTORY_FILE).read_text())["mangadex:" + SUWAYOMI_WORK]
    assert set(rec["read_chapter_ids"]) == {f"76baaf07-5678-4e79-b345-{n:012d}" for n in (1, 3)}
    assert rec["pos"] == "Tide 3 P2"
    before = {p: p.read_bytes() for p in root.rglob("*.json")}
    assert upload(client, "apply", SUWAYOMI, source_map=mapping, **form).json["rows"][0]["status"] == "unchanged"
    assert before == {p: p.read_bytes() for p in root.rglob("*.json")}


@pytest.mark.parametrize("mapping", [[], {SUWAYOMI_SOURCE: "invalid"}, {"unknown": "mangadex"}, {SUWAYOMI_SOURCE: 123}])
def test_invalid_source_assignment_does_not_write(library, mapping):
    client, root = library
    for action in ("preview", "apply"):
        response = upload(client, action, SUWAYOMI, source_map=json.dumps(mapping))
        assert response.status_code == 400 and "来源" in response.json["error"]
    assert not list(root.rglob("*.json"))


def test_recognized_source_cannot_be_overridden(library):
    client, root = library
    response = upload(client, "preview", source_map=json.dumps({"873511234567890123": "copymanga"}))
    assert response.status_code == 400
    assert not list(root.rglob("*.json"))


def test_suwayomi_conflicting_category_orders_are_actionable_without_writes(library):
    client, root = library
    raw = (Path(__file__).parent / "fixtures/suwayomi-2.4.2373-conflicting-groups.tachibk").read_bytes()
    for action in ("preview", "apply"):
        response = upload(client, action, raw)
        assert response.status_code == 400 and "重新排列分组" in response.json["error"]
    assert not list(root.rglob("*.json"))


def test_batched_selection_persists_each_store_once_per_batch_and_is_repeatable(
    library, monkeypatch
):
    from collections import Counter

    from engine import app_utils
    from server import mihon_import

    client, _ = library
    source = gzip.decompress(BACKUP)
    raw = gzip.compress(
        b"".join(
            source.replace(WORK.encode(), f"11111111-2222-4333-8444-{i:012d}".encode())
            for i in range(20000, 20091)
        )
    )
    seen = Counter()
    write = app_utils.atomic_write

    def counted(path, data):
        seen[Path(path).name] += 1
        return write(path, data)

    monkeypatch.setattr(app_utils, "atomic_write", counted)
    monkeypatch.setattr(mihon_import, "_BATCH_SIZE", 40)
    preview = upload(client, "preview", raw).json
    choices = [
        {k: r[k] for k in ("id", "version")}
        for r in preview["rows"]
        if r["status"] == "ready"
    ]
    assert len(choices) == 91
    form = {
        "revision": preview["revision"],
        "selected": json.dumps(choices),
        "options": json.dumps(OPTIONS),
    }
    paths = [
        Path(manga_api.MANGA_HISTORY_FILE),
        Path(manga_api.MANGA_FAV_FILE),
        Path(shelves._path()),
    ]
    for expected in ["imported", "unchanged"]:
        seen.clear()
        response = upload(client, "apply", raw, **form)
        assert [r["status"] for r in response.json["rows"]] == [expected] * 91
        assert seen == {f.name: 3 for f in paths}
        current = [p.read_bytes() for p in paths]
        if expected == "imported":
            originals = current
        else:
            assert current == originals


def test_retry_completes_failed_history_stage_without_repeating_favorites_or_groups(
    library, monkeypatch
):
    from engine import app_utils

    client, _ = library
    _, selection = review(client)
    ready = upload(
        client,
        "apply",
        options=json.dumps(dict(OPTIONS, read=False, resume=False)),
        **selection,
    )
    assert ready.json["rows"][0]["status"] == "imported"
    fav, groups = Path(manga_api.MANGA_FAV_FILE), Path(shelves._path())
    saved = (fav.read_bytes(), groups.read_bytes())
    write = app_utils.atomic_write

    def disk_full(path, data):
        if path == manga_api.MANGA_HISTORY_FILE:
            raise OSError("synthetic volume is full")
        return write(path, data)

    with monkeypatch.context() as m:
        m.setattr(app_utils, "atomic_write", disk_full)
        failure = upload(client, "apply", options=json.dumps(OPTIONS), **selection)
    assert (
        failure.json["rows"][0]["status"] == "failed"
        and not Path(manga_api.MANGA_HISTORY_FILE).exists()
    )
    result = upload(client, "apply", options=json.dumps(OPTIONS), **selection)
    assert (
        result.json["rows"][0]["status"] == "imported" and history()["pos"] == "礁石 P7"
    )
    assert saved == (fav.read_bytes(), groups.read_bytes())
