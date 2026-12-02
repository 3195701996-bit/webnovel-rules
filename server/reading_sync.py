"""Local-only, explicit export and import of the owner's encrypted reading records."""

import hmac
import json
import os
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from flask import Blueprint, jsonify, render_template, request

from engine import reading_sync as sync
from engine.app_utils import InvalidProgressStore
from engine.book_activity import ActivityError
from engine.book_transfer import TransferError
from engine.novel_locations import LocationError
from server import reading_position, reading_sync_records, state
from server.net_api import _is_loopback

bp = Blueprint("reading_sync", __name__)


@bp.before_request
def owner():
    if (
        urlsplit(request.host_url).hostname not in ("localhost", "127.0.0.1", "::1")
        or not _is_loopback()
        or any(
            h in request.headers for h in ("Forwarded", "X-Forwarded-For", "X-Real-IP")
        )
    ):
        raise sync.SyncError("请在本机书库打开私人阅读备份", 403)


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    return response


@bp.errorhandler(sync.SyncError)
@bp.errorhandler(TransferError)
@bp.errorhandler(LocationError)
@bp.errorhandler(ActivityError)
@bp.errorhandler(reading_position.PositionError)
def invalid(exc):
    return jsonify(ok=False, error=str(exc)), exc.status


@bp.errorhandler(InvalidProgressStore)
@bp.errorhandler(OSError)
@bp.errorhandler(sqlite3.Error)
def unavailable(_exc):
    return jsonify(ok=False, error="本机记录暂不可用，请核对书库后重试"), 503


def store_file():
    return Path(state.DATA_DIR) / "private-reading-backups" / "local.sqlite3"


@contextmanager
def database(create=False):
    path = store_file()
    guard_path = path.parent / "operation.lock"
    if path.is_symlink() or guard_path.is_symlink() or path.parent.is_symlink():
        raise sync.SyncError("私人备份设置目录不能是链接", 409)
    if not create and not path.exists():
        raise sync.SyncError("请先在本机启用私人阅读备份", 403)
    folder = path.parent
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    # A second transaction spans the journal commit and the physical book writes.
    with (
        closing(sqlite3.connect(guard_path, timeout=15)) as guard,
        closing(sqlite3.connect(path, timeout=15)) as db,
        db,
    ):
        guard.execute("BEGIN IMMEDIATE")
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete=ON")
        db.execute(
            "CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, enabled INTEGER, identity TEXT, device TEXT, secret TEXT, grant_hash TEXT)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS books (edition TEXT PRIMARY KEY, ledger TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS pending (edition TEXT PRIMARY KEY, command TEXT NOT NULL)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS mappings (edition TEXT, event TEXT, PRIMARY KEY(edition,event))"
        )
        db.execute("BEGIN IMMEDIATE")
        yield db


def body():
    limit = 12 << 20
    if not request.is_json or (request.content_length or 0) > limit:
        raise sync.SyncError("请提供有效的个人备份", 413)
    request.max_content_length = limit
    try:
        data = request.get_json(silent=True)
    except RecursionError:
        data = None
    if not isinstance(data, dict):
        raise sync.SyncError("请提供有效的备份操作")
    return data


COOKIE = "reading_backup_unlock"


def unlocked(row):
    token = request.cookies.get(COOKIE, "")
    return bool(
        row
        and token
        and row["grant_hash"]
        and hmac.compare_digest(sync.digest(token), row["grant_hash"])
    )


def enabled(db):
    row = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
    if not unlocked(row) or not row["enabled"]:
        raise sync.SyncError("请在本机输入本人的备份密钥并启用私人备份", 403)
    return row


def store(db, edition, ledger):
    db.execute(
        "INSERT OR REPLACE INTO books VALUES(?,?)", (edition, sync.canonical(ledger))
    )


def recover(db, book):
    row = db.execute(
        "SELECT command FROM pending WHERE edition=?", (book.version,)
    ).fetchone()
    if not row:
        return
    cmd = json.loads(row[0])
    actual = book.snapshot()
    # A reader edit after an interruption wins over the interrupted import.
    changes = {
        k: v
        for k, v in cmd["changes"].items()
        if actual.get(k) == cmd["before"].get(k) and actual.get(k) != v
    }
    book.validate(changes)
    book.apply(changes, actual)
    store(db, book.version, cmd["ledger"])
    if cmd.get("mapped"):
        db.execute(
            "INSERT OR IGNORE INTO mappings VALUES(?,?)", (book.version, cmd["mapped"])
        )
    db.execute("DELETE FROM pending WHERE edition=?", (book.version,))


def observe(db, book, cfg):
    recover(db, book)
    row = db.execute(
        "SELECT ledger FROM books WHERE edition=?", (book.version,)
    ).fetchone()
    local = book.snapshot()
    ledger = sync.observed(
        json.loads(row[0]) if row else {}, local, cfg["identity"], cfg["device"]
    )
    return local, ledger


def description(key, value, novel):
    if value is None:
        return "已删除"
    if key == "position":
        return (
            str(value["label"])
            + " · "
            + str(value["value"])
            + ("%" if novel else " 页")
        )
    if key.startswith("read/"):
        return "已读 · " + key[5:]
    return (
        " · ".join(
            str(value.get(f))
            for f in ("title", "label", "quote", "note", "color", "tags")
            if value.get(f)
        )
        or "书签"
    )


@bp.get("/settings/reading-sync")
def page():
    return render_template("reading_sync.html")


@bp.get("/api/reading-sync")
def status():
    if not store_file().exists():
        return jsonify(
            ok=True, enabled=False, configured=False, unlocked=False, device=""
        )
    with database() as db:
        row = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
    return jsonify(
        ok=True,
        enabled=bool(unlocked(row) and row["enabled"]),
        configured=bool(row),
        unlocked=unlocked(row),
        device=row["device"] if unlocked(row) else "",
    )


@bp.post("/api/reading-sync/settings")
def settings():
    data = body()
    on, device, key = data.get("enabled"), data.get("device"), data.get("secret")
    if type(on) is not bool:
        raise sync.SyncError("请选择是否启用")
    response = jsonify(ok=True)
    with database(create=on) as db:
        old = db.execute("SELECT * FROM settings WHERE id=1").fetchone()
        if on:
            if (
                not isinstance(device, str)
                or not 0 < len(device.strip()) <= 80
                or not device.isprintable()
            ):
                raise sync.SyncError("请填写本机名称（最多 80 字）")
            if (
                old
                and not unlocked(old)
                and (
                    not isinstance(key, str)
                    or not hmac.compare_digest(
                        sync.digest(key), sync.digest(old["secret"])
                    )
                )
            ):
                raise sync.SyncError("请填写本书库原有的个人备份密钥", 409)
            token = old["secret"] if old else key or sync.new_secret()
            sync.secret_key(token)
            grant = sync.new_secret()
            db.execute(
                "INSERT OR REPLACE INTO settings VALUES(1,1,?,?,?,?)",
                (
                    old["identity"] if old else uuid4().hex,
                    device.strip(),
                    token,
                    sync.digest(grant),
                ),
            )
            response.set_cookie(
                COOKIE,
                grant,
                httponly=True,
                samesite="Strict",
                path="/api/reading-sync",
                secure=request.is_secure,
            )
        else:
            enabled(db)
            db.execute("UPDATE settings SET enabled=0, grant_hash=NULL WHERE id=1")
            response.delete_cookie(COOKIE, path="/api/reading-sync")
    return response


@bp.post("/api/reading-sync/key")
def reveal():
    with database() as db:
        return jsonify(secret=enabled(db)["secret"])


@bp.post("/api/reading-sync/export")
def export():
    data = body()
    work = reading_position.work_of(data.get("work"))
    with database() as db:
        cfg = enabled(db)
        with reading_sync_records.edition(work) as book:
            local, ledger = observe(db, book, cfg)
            book.validate(local, portable=True)
            archive = sync.seal(
                {
                    "work": work,
                    "edition": book.version,
                    "title": book.title,
                    "records": ledger,
                },
                cfg["secret"],
            )
            store(db, book.version, ledger)
    return jsonify(archive=archive)


def save_import(db, book, local, ledger, changes, mapped=None):
    book.validate(changes)
    command = {
        "ledger": ledger,
        "changes": changes,
        "before": {k: local.get(k) for k in changes},
        "mapped": mapped,
    }
    db.execute(
        "INSERT OR REPLACE INTO pending VALUES(?,?)",
        (book.version, sync.canonical(command)),
    )
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    recover(db, book)
    return jsonify(ok=True, applied=len(changes))


def different_edition(db, cfg, data, bundle, book, local, ledger, apply):
    source = bundle["records"].get("position", {})
    cursor = source.get("value")
    result = {
        "ok": True,
        "different": True,
        "title": book.title,
        "edition": book.version,
        "original": bundle["title"],
        "original_edition": bundle["edition"],
        "original_work": bundle["work"],
    }
    event = sync.digest([bundle["edition"], source])
    handled = db.execute(
        "SELECT 1 FROM mappings WHERE edition=? AND event=?", (book.version, event)
    ).fetchone()
    if cursor and book.work["kind"] == bundle["work"]["kind"] and not handled:
        book.validate({"position": cursor}, portable=True)
        result["from_position"] = (
            source["device"] + " · " + description("position", cursor, book.directory)
        )
        number = data.get("chapter_number")
        if number is not None:
            if type(number) is not int or type(data.get("chapter_start")) is not bool:
                raise sync.SyncError("请明确选择本机章节和章内位置")
            match = next(
                ((cid, row) for cid, row in book.catalog.items() if row[0] == number),
                None,
            )
            if not match:
                raise sync.SyncError("本机目录没有这个章节，请重新选择", 409)
            cid, row = match
            point = (
                (0 if book.directory else 1)
                if data["chapter_start"]
                else cursor["value"]
            )
            target = {"chapter": cid, "label": row[1], "value": point}
            book.validate({"position": target})
            stamp = sync.digest(
                [book.version, event, ledger.get("position"), row, target]
            )
            result.update(
                revision=stamp, target=description("position", target, book.directory)
            )
            if (
                apply
                and data.get("confirm_mapping") is True
                and data.get("revision") == stamp
            ):
                updated = sync.observed(
                    ledger,
                    {**local, "position": target},
                    cfg["identity"],
                    cfg["device"],
                )
                return save_import(
                    db, book, local, updated, {"position": target}, mapped=event
                )
    if apply:
        raise sync.SyncError("版本不同，请先核对本机目标章节并单独确认续读位置", 409)
    return jsonify(result)


def import_file(apply):
    data = body()
    work = reading_position.work_of(data.get("work"))
    with database() as db:
        cfg = enabled(db)
        bundle = sync.unseal(data.get("archive"), cfg["secret"])
        origin = reading_position.work_of(bundle.get("work"))
        with reading_sync_records.edition(work) as book:
            local, ledger = observe(db, book, cfg)
            same = origin == work and bundle["edition"] == book.version
            if not same:
                return different_edition(
                    db, cfg, data, bundle, book, local, ledger, apply
                )
            records = bundle["records"]
            book.validate({k: r["value"] for k, r in records.items()}, portable=True)
            actions = sync.compare(ledger, records)
            revision = sync.digest([bundle, ledger])
            if not apply:
                conflicts = [
                    {
                        "key": k,
                        "device": records[k]["device"],
                        "local": description(k, local.get(k), book.directory)
                        if k in ledger
                        else "尚无本机记录",
                        "incoming": description(k, records[k]["value"], book.directory),
                    }
                    for k, v in actions.items()
                    if v == "choose"
                ]
                return jsonify(
                    ok=True,
                    different=False,
                    title=book.title,
                    edition=book.version,
                    revision=revision,
                    conflicts=conflicts,
                    receive=list(actions.values()).count("receive"),
                    unchanged=list(actions.values()).count("old")
                    + list(actions.values()).count("join"),
                )
            if data.get("revision") != revision:
                raise sync.SyncError("本机记录或所选文件已变化，请重新预览", 409)
            updated, changes = sync.resolve(
                ledger,
                records,
                actions,
                data.get("choices"),
                cfg["identity"],
                cfg["device"],
            )
            return save_import(db, book, local, updated, changes)


@bp.post("/api/reading-sync/preview")
def preview():
    return import_file(False)


@bp.post("/api/reading-sync/apply")
def confirm():
    return import_file(True)
