import concurrent.futures
import hashlib
import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SAMPLES = Path(__file__).parent / "fixtures" / "audiobooks"
API = "/api/audiobooks"


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    from app import app
    from server import state

    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(state, "BOOKS_DIR", str(tmp_path / "books"))
    return app.test_client(), tmp_path


def stage(client, name, raw):
    return client.post(API + "/preview", data={"file": (io.BytesIO(raw), name)})


def commit(client, token):
    return client.post(API + "/import", json={"token": token})


def test_versions_ranges_and_atomic_positions(shelf):
    client, root = shelf
    raw = (SAMPLES / "harbour.mp3").read_bytes()
    added = stage(client, "港口.MP3", raw).json
    assert added["book"]["id"] == hashlib.sha256(raw).hexdigest()
    assert (
        added["book"]["chapters"] == [] and 8000 <= added["book"]["duration_ms"] <= 8100
    )
    assert client.get(API).json == {"books": []}
    token = added["token"]
    with concurrent.futures.ThreadPoolExecutor(2) as pool:

        def publish(_):
            from app import app

            return commit(app.test_client(), token).json["created"]

        assert sorted(pool.map(publish, range(2))) == [False, True]
    key = API + "/" + added["book"]["id"]
    audio = key + "/audio"
    assert client.head(audio).content_length == len(raw)
    for span, expected in [("0-17", raw[:18]), ("-31", raw[-31:]), ("500-", raw[500:])]:
        res = client.get(audio, headers={"Range": "bytes=" + span})
        assert res.status_code == 206 and res.data == expected
        assert res.mimetype == "audio/mpeg" and res.get_etag()[0] == added["book"]["id"]
    assert client.get(audio, headers={"Range": "bytes=999999999-"}).status_code == 416

    def save(pos, rev, **extra):
        return client.post(
            key + "/progress",
            json={"position_ms": pos, "speed": 1.75, "revision": rev, **extra},
        )

    session = "1" * 32
    # The pagehide save may reach the server before its preceding timeupdate.
    assert save(3200, 0, writer=session, sequence=2).json["book"]["position_ms"] == 3200
    assert save(1000, 0, writer=session, sequence=1).json["book"]["position_ms"] == 3200
    assert save(3500, 0, writer=session, sequence=3).json["book"]["revision"] == 2
    assert save(2100, 2).json["book"]["revision"] == 3
    stale = save(4000, 2, writer=session, sequence=4)
    assert stale.status_code == 409 and stale.json["book"]["position_ms"] == 2100
    assert save(100000, 3).status_code == 400
    again = stage(client, "重命名.mp3", raw).json
    assert again["existing"] and not commit(client, again["token"]).json["created"]
    assert client.get(key).json["book"]["position_ms"] == 2100
    assert (
        len(list((root / "audiobooks/media").iterdir())) == 1
        and not (root / "books").exists()
    )


@pytest.mark.parametrize("replace", [None, (b"chpl", b"free"), (b"tref", b"free")])
def test_real_quicktime_and_nero_chapter_forms(shelf, replace):
    client, _ = shelf
    raw = (SAMPLES / "harbour.m4b").read_bytes()
    if replace:
        raw = raw.replace(*replace, 1)
    r = stage(client, "录音.m4b", raw)
    assert r.status_code == 200, r.data
    b = commit(client, r.json["token"]).json["book"]
    assert b["title"] == "海港手记" and b["duration_ms"] == 9000
    assert b["chapters"] == [
        {"title": "入港", "start_ms": 0, "end_ms": 3250},
        {"title": "灯塔", "start_ms": 3250, "end_ms": 9000},
    ]


def test_cancel_expiry_bad_file_and_duplicate_title(shelf, monkeypatch):
    from server import audiobooks

    client, root = shelf
    raw = (SAMPLES / "harbour.m4b").read_bytes()
    name = "同名.m4b"
    stage1 = stage(client, name, raw).json
    assert client.delete(API + "/preview/" + stage1["token"]).json["ok"]
    assert commit(client, stage1["token"]).status_code == 409
    for invalid in (b"", b"not audio", raw[:-60], raw.replace(b"soun", b"vide", 1)):
        assert stage(client, name, invalid).status_code == 400
    assert client.get(API).json["books"] == [] and not list(
        (root / "audiobooks/media").iterdir()
    )
    monkeypatch.setattr(audiobooks, "TTL", -1)
    expired = stage(client, name, raw).json
    assert commit(client, expired["token"]).status_code == 409
    audiobooks.cleanup()
    assert not list((root / "audiobooks/media").iterdir())
    monkeypatch.setattr(audiobooks, "TTL", 100)
    editions = [
        commit(client, stage(client, name, data).json["token"]).json["book"]
        for data in (raw, raw.replace(b"chpl", b"free", 1))
    ]
    assert editions[0]["id"] != editions[1]["id"]
    assert all(
        row["title"] == "海港手记" and row["filename"] == name for row in editions
    )
    assert len(client.get(API).json["books"]) == 2


def test_size_limit_preserves_confirmed_library(shelf, monkeypatch):
    from server import audiobooks

    client, root = shelf
    raw = (SAMPLES / "harbour.m4b").read_bytes()
    token = stage(client, "作品.m4b", raw).json["token"]
    assert commit(client, token).json["created"]
    original = client.get(API).json
    monkeypatch.setattr(audiobooks, "LIMIT", 100)
    assert stage(client, "超出.mp3", raw).status_code == 413
    assert client.get(API).json == original
    assert len(list((root / "audiobooks/media").iterdir())) == 1


def test_shared_storage_and_repair_missing_media(shelf, monkeypatch):
    from server import storage

    client, root = shelf
    monkeypatch.setattr(storage, "DATA_DIR", str(root))
    monkeypatch.setattr(storage, "BOOKS_DIR", str(root / "books"))
    raw = (SAMPLES / "harbour.mp3").read_bytes()
    staged = stage(client, "本地.mp3", raw).json
    b = commit(client, staged["token"]).json["book"]
    loc = API + "/" + b["id"]
    assert (
        client.post(
            loc + "/progress", json={"position_ms": 2400, "speed": 2, "revision": 0}
        ).status_code
        == 200
    )
    categories = {r["key"]: r for r in storage.usage()["categories"]}
    assert categories["audiobooks"]["bytes"] >= len(raw)
    assert (
        categories["audiobooks"]["kind"] == "user_data"
        and categories["novel_books"]["bytes"] == 0
    )
    (root / "audiobooks/media" / staged["token"]).unlink()
    assert client.get(loc + "/audio").status_code == 409
    assert commit(client, staged["token"]).status_code == 409
    repaired = commit(client, stage(client, "本地.mp3", raw).json["token"]).json
    assert not repaired["created"] and repaired["book"]["position_ms"] == 2400
    assert client.get(loc + "/audio").data == raw


def test_failed_disk_commit_and_fresh_process_restore(shelf, monkeypatch):
    from server import audiobooks

    client, root = shelf
    raw = (SAMPLES / "harbour.m4b").read_bytes()

    def no_space(_):
        raise OSError("fixture disk failure")

    with monkeypatch.context() as patch:
        patch.setattr(audiobooks, "sync_dir", no_space)
        assert stage(client, "书.m4b", raw).status_code == 503
    assert (
        not list((root / "audiobooks/media").iterdir())
        and client.get(API).json["books"] == []
    )
    b = commit(client, stage(client, "书.m4b", raw).json["token"]).json["book"]
    path = API + "/" + b["id"] + "/progress"
    r = client.post(path, json={"position_ms": 0, "speed": 1.25, "revision": 0})
    assert r.json["book"]["last_played"] == 0
    saved = client.post(
        path, json={"position_ms": 3260, "speed": 1.25, "revision": 1}
    ).json["book"]
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            """
import json
from app import app
from server.audiobooks import cleanup
cleanup()
c = app.test_client()
b, = c.get('/api/audiobooks').json['books']
r = c.get('/api/audiobooks/'+b['id']+'/audio',headers={'Range':'bytes=96-111'})
print(json.dumps([b,r.status_code,r.data.hex()]))
""",
        ],
        env={
            **os.environ,
            "WR_DATA_DIR": str(root),
            "WR_SOURCES_DIR": str(root / "sources"),
            "WR_DEFER_INIT": "1",
            "WR_DISABLE_BACKGROUND": "1",
        },
        stdout=subprocess.PIPE,
        text=True,
    ) as proc:
        out, _ = proc.communicate(timeout=15)
        assert proc.returncode == 0
    assert json.loads(out.splitlines()[-1]) == [saved, 206, raw[96:112].hex()]


@pytest.mark.parametrize(
    "fmt,stop,delay,limit,expected",
    [
        ("m4b", 7200, 5, 15000, 6700),
        ("m4b", 7200, 1000, 30000, 3250),
        ("mp3", 7200, 1000, 5000, 2200),
        ("mp3", 1200, 1000, 15000, 0),
        ("mp3", 7200, -60, 5000, 7200),
    ],
)
def test_claim_paused_position_once(
    shelf, monkeypatch, fmt, stop, delay, limit, expected
):
    from types import SimpleNamespace
    from server import audiobooks

    client, _ = shelf
    name = "harbour." + fmt
    raw = (SAMPLES / name).read_bytes()
    key = (
        API
        + "/"
        + commit(client, stage(client, name, raw).json["token"]).json["book"]["id"]
    )
    now = [2_000_000_000]
    monkeypatch.setattr(audiobooks, "time", SimpleNamespace(time=lambda: now[0]))
    position = {
        "revision": 0,
        "position_ms": stop,
        "speed": 1,
        "paused": True,
        "writer": "a" * 32,
        "sequence": 1,
    }
    assert client.post(key + "/progress", json=position).status_code == 200
    now[0] += delay
    # A late speed change must keep the original pause timestamp.
    saved = client.post(
        key + "/progress", json={**position, "speed": 1.5, "sequence": 2}
    ).json["book"]
    assert saved["revision"] == 2
    for invalid in [False, "5000", -1, 30001]:
        assert (
            client.post(
                key + "/resume", json={"revision": 2, "limit_ms": invalid}
            ).status_code
            == 400
        )
    claim = {"revision": 2, "limit_ms": limit}
    first = client.post(key + "/resume", json=claim).json
    assert first["start_ms"] == expected and first["book"]["position_ms"] == stop
    assert client.post(key + "/resume", json=claim).status_code == 409
    assert (
        client.post(key + "/progress", json={**position, "sequence": 3}).status_code
        == 409
    )
    again = client.post(
        key + "/resume", json={**claim, "revision": first["book"]["revision"]}
    ).json
    assert again["start_ms"] == stop and again["book"] == first["book"]


@pytest.mark.parametrize(
    "manual", [{"paused": False}, {}], ids=["current", "older-client"]
)
def test_explicit_seek_replaces_pause_on_existing_shelf(shelf, manual):
    import sqlite3
    from contextlib import closing

    client, root = shelf
    name = "harbour.m4b"
    key = (
        API
        + "/"
        + commit(
            client, stage(client, name, (SAMPLES / name).read_bytes()).json["token"]
        ).json["book"]["id"]
    )
    with closing(sqlite3.connect(root / "audiobooks/shelf.sqlite3")) as db, db:
        db.execute("DROP TABLE pauses")
    assert client.get(key).json["book"]["revision"] == 0
    pos = {"position_ms": 7200, "speed": 1, "revision": 0}
    assert (
        client.post(key + "/progress", json={**pos, "paused": True}).status_code == 200
    )
    assert (
        client.post(
            key + "/progress",
            json={**pos, "position_ms": 5800, "revision": 1, **manual},
        ).status_code
        == 200
    )
    result = client.post(key + "/resume", json={"revision": 2, "limit_ms": 5000}).json
    assert result["start_ms"] == 5800 and result["book"]["revision"] == 2
