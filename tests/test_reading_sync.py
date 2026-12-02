import json

from test_book_transfer import libraries as libraries  # noqa: PLC0414
from test_manga_local_media import page
from test_novel_annotations import select

from engine import reading_sync as sync

API = "/api/reading-sync"
TITLE = "独立测线手记"
TEXT = "第1章 岸线\n测量员核对了水准尺。\n第2章 复测\n测量员记录了闭合差。\n第3章 跳站\n测量员保留了旧站的读数。\n"


def ok(res):
    assert res.status_code in (200, 201), res.json
    return res.json


def enable(c, name, secret=""):
    ok(
        c.post(
            API + "/settings", json={"enabled": True, "device": name, "secret": secret}
        )
    )


def export(c, w):
    return ok(c.post(API + "/export", json={"work": w}))["archive"]


def preview(c, work, raw):
    return ok(c.post(API + "/preview", json={"work": work, "archive": raw}))


def apply(c, work, raw, choices=None):
    p = preview(c, work, raw)
    ok(
        c.post(
            API + "/apply",
            json={
                "work": work,
                "archive": raw,
                "revision": p["revision"],
                "choices": choices or {},
            },
        )
    )
    return p


def save(c, book, idx, pct):
    ch = ok(c.get(book + f"/chapter/{idx}"))
    ok(
        c.post(
            book + "/progress",
            json={"idx": idx, "pct": pct, "chapter_url": ch["url"], "name": ch["name"]},
        )
    )


def test_file_exchange_offline_conflicts_rewind_deletion_and_replay(
    libraries, tmp_path
):
    client, use = libraries
    a, b = client, client.application.test_client()
    # These are independently created libraries with the same original edition.
    for c, device in ((a, "电脑"), (b, "手机")):
        use(device)
        key = ok(
            c.post("/api/books/import?filename=" + TITLE + ".txt", data=TEXT.encode())
        )["key"]
        work = {"kind": "novel", "key": key}
        assert c.post(API + "/export", json={"work": work}).status_code == 403
        if c is a:
            enable(a, device)
            secret = ok(a.post(API + "/key", json={}))["secret"]
        else:
            enable(b, device, secret)
    book = "/api/books/" + key
    use("电脑")
    save(a, book, 3, 82)
    anchor = ok(a.get(book + "/text-search?q=水准尺"))["items"][0]
    ok(a.post(book + "/bookmarks", json={"anchor": anchor}))
    mark = ok(a.get(book + "/bookmarks"))["items"][0]["id"]
    note = ok(a.post(book + "/annotations", json=select(a, book, "水准尺")))["item"]
    note_url = book + "/annotations/" + note["id"]
    first = tmp_path / "本人初次备份.wrreading"
    first.write_text(export(a, work))
    assert secret not in first.read_text() and "水准尺" not in first.read_text()
    use("手机")
    p = apply(b, work, first.read_text(), {"position": "file"})
    assert p["receive"] == 2 and p["conflicts"][0]["device"] == "电脑"
    assert ok(b.get(book + "/progress"))["pct"] == 82
    assert ok(b.post(note_url + "/resolve", json={}))["location"]["quote"] == "水准尺"
    # Both libraries edit the same records without receiving any intervening file.
    save(b, book, 3, 94)
    ok(b.post(book + "/bookmarks/" + mark, json={"note": "手机离线备注"}))
    ok(
        b.post(
            note_url,
            json={"revision": note["revision"], "note": "手机复核", "color": "green"},
        )
    )
    use("电脑")
    save(a, book, 1, 9)
    ok(a.delete(book + "/bookmarks/" + mark))
    ok(
        a.post(
            note_url,
            json={"revision": note["revision"], "note": "电脑复核", "color": "green"},
        )
    )
    edited = export(a, work)
    use("手机")
    p = apply(
        b,
        work,
        edited,
        {"position": "file", "mark/" + mark: "local", "note/" + note["id"]: "file"},
    )
    assert {r["key"] for r in p["conflicts"]} == {
        "position",
        "mark/" + mark,
        "note/" + note["id"],
    }
    assert next(r for r in p["conflicts"] if r["key"] == "position")[
        "incoming"
    ].endswith("9%")
    assert ok(b.get(book + "/progress"))["idx"] == 1
    assert ok(b.get(book + "/annotations"))["items"][0]["note"] == "电脑复核"
    assert not preview(b, work, edited)["conflicts"]
    reply = export(b, work)
    use("电脑")
    apply(a, work, reply)
    assert ok(a.get(book + "/bookmarks"))["items"][0]["note"] == "手机离线备注"
    rev = ok(a.get(book + "/annotations"))["items"][0]["revision"]
    ok(a.delete(note_url + "?revision=" + rev))
    deleted = export(a, work)
    use("手机")
    apply(b, work, deleted)
    apply(b, work, first.read_text())
    assert ok(b.get(book + "/annotations"))["items"] == []
    assert ok(b.get(book + "/progress"))["pct"] == 9
    alt = ok(
        b.post("/api/books/import?filename=修订版.txt", data=(TEXT + "修订").encode())
    )["key"]
    other = {"kind": "novel", "key": alt}
    mismatch = preview(b, other, edited)
    assert mismatch["different"] and mismatch["original_work"]["key"] == key
    assert (
        b.post(
            API + "/apply",
            json={"work": other, "archive": edited, "revision": "", "choices": {}},
        ).status_code
        == 409
    )
    mapping = {
        "work": other,
        "archive": edited,
        "chapter_number": 2,
        "chapter_start": True,
    }
    target = ok(b.post(API + "/preview", json=mapping))
    assert "第2章" in target["target"] and "0%" in target["target"]
    assert (
        b.post(
            API + "/apply", json={**mapping, "revision": target["revision"]}
        ).status_code
        == 409
    )
    ok(
        b.post(
            API + "/apply",
            json={**mapping, "revision": target["revision"], "confirm_mapping": True},
        )
    )
    assert ok(b.get("/api/books/" + alt + "/progress"))["idx"] == 2
    assert "from_position" not in preview(b, other, edited)
    assert ok(b.get("/api/books/" + alt + "/bookmarks"))["items"] == []
    # A second browser cannot unlock this library, reveal the key, or operate by knowing its edition.
    stranger = client.application.test_client()
    assert ok(stranger.get(API))["device"] == ""
    assert (
        stranger.post(
            API + "/settings",
            json={"enabled": True, "device": "其他", "secret": sync.new_secret()},
        ).status_code
        == 409
    )
    assert stranger.post(API + "/key", json={}).status_code == 403
    assert stranger.post(API + "/export", json={"work": work}).status_code == 403
    use("另一份个人书库")
    enable(stranger, "本机")
    assert (
        stranger.post(
            API + "/preview", json={"work": work, "archive": edited}
        ).status_code
        == 409
    )
    use("手机")
    assert b.get(API, headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 403
    assert b.get(API, environ_overrides={"REMOTE_ADDR": "192.0.2.7"}).status_code == 403
    ok(b.post(API + "/settings", json={"enabled": False}))
    assert b.post(API + "/export", json={"work": work}).status_code == 403


def test_manga_sparse_reads_and_independent_file_order(libraries):
    c, use = libraries
    a, b = c, c.application.test_client()
    w = {"kind": "manga", "source": "mangadex", "key": "shore"}
    secret = sync.new_secret()
    marks = "/api/manga/mangadex/shore/bookmarks"
    for client, device in ((a, "甲"), (b, "乙")):
        root = use(device)
        directory = root / "manga/downloads/mangadex/shore"
        chapters = []
        for i in range(1, 5):
            folder = directory / f"c{i}"
            page(folder)
            (folder / "0001.jpg").write_bytes((folder / "0000.jpg").read_bytes())
            chapters.append(
                {"id": folder.name, "name": f"第{i}话", "download_page_count": 2}
            )
        (directory / "_info.json").write_text(
            json.dumps({"title": "潮线勘察", "chapters": chapters})
        )
        enable(client, device, secret)

    def read(client, i, n):
        ok(
            client.post(
                "/api/manga/history",
                json={
                    "source": w["source"],
                    "comic_id": w["key"],
                    "idx": i - 1,
                    "chapter_id": f"c{i}",
                    "chapter_label": f"第{i}话",
                    "pos": f"第{i}话 P{n}",
                },
            )
        )

    use("甲")
    read(a, 4, 2)
    mark = ok(a.post(marks, json={"chapter_id": "c4", "page": 2, "label": "原第2页"}))[
        "id"
    ]
    first = export(a, w)
    use("乙")
    read(b, 2, 1)
    apply(b, w, first, {"position": "local"})
    assert not preview(b, w, first)["conflicts"]
    assert ok(b.get(marks))["items"][0]["id"] == mark
    read(b, 1, 1)
    ok(b.delete(marks + "/" + mark))
    next_file = export(b, w)
    root = use("甲")
    apply(a, w, next_file, {"position": "file"})
    history = json.loads((root / "manga/_history.json").read_text())["mangadex:shore"]
    assert set(history["read_chapter_ids"]) == {"c1", "c2", "c4"}
    assert history["chapter_id"] == "c1" and history["pos"].endswith("P1")
    assert ok(a.get(marks))["items"] == []


def test_confirmed_import_resumes_after_interruption_and_keeps_later_edit(
    libraries, monkeypatch
):
    from server.reading_sync_records import Records

    source, use = libraries
    target = source.application.test_client()
    secret = sync.new_secret()
    for client, device in ((source, "发送端"), (target, "接收端")):
        use(device)
        key = ok(
            client.post("/api/books/import?filename=复核.txt", data=TEXT.encode())
        )["key"]
        enable(client, device, secret)
    work = {"kind": "novel", "key": key}
    base = "/api/books/" + key
    use("发送端")
    anchor = ok(source.get(base + "/text-search?q=水准尺"))["items"][0]
    ok(source.post(base + "/bookmarks", json={"anchor": anchor}))
    note = ok(source.post(base + "/annotations", json=select(source, base, "水准尺")))[
        "item"
    ]
    raw = export(source, work)
    use("接收端")
    p = preview(target, work, raw)
    original = Records.apply

    def interrupted(book, changes, before):
        original(
            book, {k: v for k, v in changes.items() if k.startswith("mark/")}, before
        )
        raise OSError("fixture write interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(Records, "apply", interrupted)
        res = target.post(
            API + "/apply",
            json={
                "work": work,
                "archive": raw,
                "revision": p["revision"],
                "choices": {},
            },
        )
        assert res.status_code == 503
    mark = ok(target.get(base + "/bookmarks"))["items"][0]["id"]
    ok(target.post(base + "/bookmarks/" + mark, json={"note": "中断后本机复核"}))
    p = preview(target, work, raw)
    assert p["receive"] == 0 and not p["conflicts"]
    assert ok(target.get(base + "/bookmarks"))["items"][0]["note"] == "中断后本机复核"
    assert ok(target.get(base + "/annotations"))["items"][0]["id"] == note["id"]
