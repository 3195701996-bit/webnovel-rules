"""Desktop scheduled snapshots. The package, its inventory and retention commit together."""
from collections import Counter
from contextlib import closing, contextmanager
from datetime import datetime
import errno
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sqlite3
import time
from tempfile import TemporaryDirectory
from uuid import uuid4
import zipfile
from io import BytesIO

from flask import Blueprint, abort, jsonify, render_template, request, send_file

from engine import config, restore_review
from server import backup_archive as archive, backup_restore, background_operations, state

bp = Blueprint("auto_backups", __name__)
DEFAULT = {"enabled": False, "time": "03:00", "keep": 7}


def folder():
    path = Path(state.DATA_DIR) / "config-backups"
    if path.is_symlink():
        raise ValueError("备份目录指向其他位置")
    return path


@contextmanager
def writer():
    base = folder()
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    with closing(sqlite3.connect(base / "operation.lock", timeout=1)) as guard:
        guard.execute("BEGIN IMMEDIATE")
        with closing(sqlite3.connect(base / "catalog.sqlite3")) as db:
            db.row_factory = sqlite3.Row
            if db.execute("PRAGMA auto_vacuum").fetchone()[0] != 1:
                db.execute("PRAGMA auto_vacuum=FULL")
            db.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            db.execute("""CREATE TABLE IF NOT EXISTS points
                (id TEXT PRIMARY KEY, created REAL, inventory TEXT, bytes INTEGER, sha TEXT, zip BLOB)""")
            db.commit()
            backup_restore.recover(Path(state.DATA_DIR), Path(config.SOURCES_DIR))
            pending = get(db, "pending")
            if pending:
                with db:
                    put(db, "failure", dict(at=pending, reason="上次备份中断，已保留原恢复点"))
                    db.execute("DELETE FROM settings WHERE key='pending'")
            yield db


def get(db, key, default=None):
    row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return json.loads(row[0]) if row else default


def put(db, key, value):
    db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, json.dumps(value, ensure_ascii=False)))


def stamp(now):
    return datetime.fromtimestamp(now).strftime("%Y-%m-%d %H:%M:%S")


def status():
    points, cfg, failure, pending = [], DEFAULT, None, None
    path = folder() / "catalog.sqlite3"
    if path.exists():
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("BEGIN")
            db.row_factory = sqlite3.Row
            cfg = get(db, "config", DEFAULT)
            failure = get(db, "failure")
            pending = get(db, "pending")
            for row in db.execute("SELECT id,created,inventory,bytes FROM points ORDER BY rowid DESC"):
                points.append(dict(id=row["id"], created=stamp(row["created"]), bytes=row["bytes"],
                                   inventory=json.loads(row["inventory"])))
    return dict(ok=True, config=cfg, points=points, last_success=points[0] if points else None,
                last_failure=failure, pending=pending, zone=time.strftime("%Z"), excluded=archive.EXCLUDED)


def configure(body):
    if (type(body) is not dict or type(body.get("enabled")) is not bool or
            not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", str(body.get("time", ""))) or
            type(body.get("keep")) is not int or not 1 <= body["keep"] <= 30):
        abort(400, "请填写有效时间和 1 至 30 份的保留数量")
    cfg = {key: body[key] for key in DEFAULT}
    with writer() as db, db:
        old = get(db, "config", DEFAULT)
        if cfg["enabled"] != old["enabled"] or cfg["time"] != old["time"]:
            put(db, "changed", time.time())
        put(db, "config", cfg)


def reason(exc):
    if isinstance(exc, backup_restore.RolledBack):
        return "恢复未完成，已回滚至操作前的数据。" + reason(exc.__cause__)
    if (getattr(exc, "errno", None) in (errno.ENOSPC, getattr(errno, "EDQUOT", None)) or
            getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL):
        return "磁盘空间不足，请释放空间后重试"
    if getattr(exc, "errno", None) == errno.EBUSY:
        return "配置正在更新，请稍后重试"
    if isinstance(exc, PermissionError):
        return "缺少读写权限，请检查书源和数据目录"
    if isinstance(exc, (ValueError, KeyError, zipfile.BadZipFile)):
        return "备份内容或清单校验失败，请检查配置、条目数量和容量上限"
    return "写入或读取失败，请检查磁盘和目录权限"


def reserve_space(path):
    # A small allocated file lets the failure record commit on a full backup volume.
    if not path.exists():
        with path.open("xb") as reserve:
            reserve.write(bytes(256 * 1024))
            reserve.flush()
            os.fsync(reserve.fileno())


def create(db, now, scheduled=False):
    at = stamp(now)
    reserve = folder() / ".failure-reserve"
    try:
        with db:
            put(db, "pending", at)
            if scheduled:
                put(db, "day", at[:10])
        reserve_space(reserve)
        blob = archive.capture(Path(state.DATA_DIR), Path(config.SOURCES_DIR), at)
        ident = uuid4().hex
        with db:
            db.execute("INSERT INTO points VALUES (?,?,?,?,?,?)",
                       (ident, now, "{}", len(blob), hashlib.sha256(blob).hexdigest(), blob))
            # Inspect the bytes actually stored, before publishing this point or expiring another.
            payload = archive.unpack(point(db, ident))
            inventory = Counter(archive.category(path) for path in payload)
            db.execute("UPDATE points SET inventory=? WHERE id=?", (json.dumps(inventory, ensure_ascii=False), ident))
            db.execute("DELETE FROM points WHERE rowid NOT IN (SELECT rowid FROM points "
                       "ORDER BY rowid DESC LIMIT ?)", (get(db, "config", DEFAULT)["keep"],))
            db.execute("DELETE FROM settings WHERE key='pending'")
    except Exception as exc:
        reserve.unlink(missing_ok=True)
        with db:
            put(db, "failure", {"at": at, "reason": reason(exc)})
            if scheduled:
                put(db, "day", at[:10])
            db.execute("DELETE FROM settings WHERE key='pending'")
        raise


def due(db, now):
    cfg = get(db, "config", DEFAULT)
    if not cfg["enabled"]:
        return False
    today = datetime.fromtimestamp(now)
    hour, minute = map(int, cfg["time"].split(":"))
    slot = today.replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()
    return get(db, "changed", 0) <= slot <= now and get(db, "day", "") < today.date().isoformat()


def tick(now=None):
    path = folder() / "catalog.sqlite3"
    if config.IS_MOBILE or not path.is_file():
        return False
    now = time.time() if now is None else now
    with closing(sqlite3.connect(path)) as db:
        if not due(db, now):
            return False
    with writer() as db:
        if not due(db, now):
            return False
        create(db, now, scheduled=True)
    return True


def startup():
    if config.IS_MOBILE:
        return
    if (folder() / "catalog.sqlite3").exists() or backup_restore.journal_path(Path(state.DATA_DIR)).exists():
        with writer():
            pass


def protect_interrupted_restore():
    # External WSGI hosts can serve before the runtime's startup hook is called.
    # The task shell and its in-memory status never read the files being restored.
    if request.endpoint in ("tasks_page", "storage.background_status") and request.method in ("GET", "HEAD"):
        return
    if config.IS_MOBILE or not (Path(state.DATA_DIR) / backup_restore.JOURNAL).exists():
        return
    try:
        with writer():
            pass
    except (OSError, ValueError, KeyError, sqlite3.Error):
        return jsonify(ok=False, error="恢复事务尚未结束，请检查磁盘并稍后重试"), 503


def worker(stop):
    while not stop.is_set():
        try:
            tick()
        except Exception:
            logging.getLogger(__name__).exception("自动备份未完成")
        # Keep runtime shutdown interruptible; reevaluate settings at each interval.
        stop.wait(15)


@bp.before_request
def desktop_only():
    if config.IS_MOBILE:
        abort(404)


@bp.get("/settings/backups")
def page():
    return render_template("auto_backups.html", excluded=archive.EXCLUDED)


@bp.get("/api/backups")
def listing():
    return jsonify(status())


@bp.put("/api/backups/config")
def settings():
    configure(request.get_json(silent=True))
    return jsonify(status())


@bp.post("/api/backups")
def make_point():
    with writer() as db:
        create(db, time.time())
    return jsonify(status()), 201


def point(db, ident):
    row = db.execute("SELECT sha,zip FROM points WHERE id=?", (ident,)).fetchone()
    if not row:
        abort(404, "该恢复点已过期，请刷新列表")
    if hashlib.sha256(row["zip"]).hexdigest() != row["sha"]:
        raise ValueError("恢复点校验失败")
    return row["zip"]


@bp.get("/api/backups/<ident>/file")
def download(ident):
    path = folder() / "catalog.sqlite3"
    if not path.is_file():
        abort(404)
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        blob = point(db, ident)
    response = send_file(BytesIO(blob), mimetype="application/zip", as_attachment=True,
                         download_name=f"webnovel-backup-{ident}.zip")
    response.cache_control.no_store = True
    return response


def reviewed_point(ident):
    path = folder() / "catalog.sqlite3"
    if not path.is_file():
        abort(404, "恢复点已过期，请重新选择")
    with closing(sqlite3.connect(path)) as db:
        db.row_factory = sqlite3.Row
        payload = archive.unpack(point(db, ident))
    data, sources = Path(state.DATA_DIR), Path(config.SOURCES_DIR)
    local = backup_restore.review_snapshot(data, sources, payload)
    return data, payload, local


@bp.get("/api/backups/<ident>/preview")
def preview(ident):
    _, payload, local = reviewed_point(ident)
    response = jsonify(ok=True, **restore_review.compare(payload, local, ident))
    response.cache_control.no_store = True
    return response


@bp.post("/api/backups/<ident>/trial")
def trial(ident):
    body = request.get_json(silent=True)
    data, payload, local = reviewed_point(ident)
    if not isinstance(body, dict) or body.get("revision") != restore_review.revision(payload, local, ident):
        raise restore_review.StaleReview()
    with TemporaryDirectory(prefix="reader-restore-trial-") as directory:
        root = Path(directory)
        restore_review.seed_trial(root, local, data, payload)
        count = backup_restore.restore(root, root / "sources", payload, invalidate_cache=False)
        return jsonify(ok=True, restored=count, records=restore_review.read_trial(root))


@bp.errorhandler(restore_review.StaleReview)
def stale(exc):
    return jsonify(ok=False, error=str(exc)), 409


@bp.post("/api/backups/<ident>/restore")
def apply(ident):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("confirm") != ident:
        abort(400, "请选择并确认一个恢复点")
    revision = body.get("revision")
    if not isinstance(revision, str) or not re.fullmatch(r"[a-f0-9]{64}", revision):
        raise restore_review.StaleReview()
    with background_operations.restoring(reason) as progress:
        with writer() as db:
            progress("正在校验恢复点")
            payload = archive.unpack(point(db, ident))
            count = backup_restore.restore(Path(state.DATA_DIR), Path(config.SOURCES_DIR), payload, progress, expected=revision, point_id=ident)
    return jsonify(ok=True, restored=count)


@bp.errorhandler(400)
@bp.errorhandler(404)
def request_error(exc):
    return jsonify(ok=False, error=exc.description), exc.code


@bp.errorhandler(ValueError)
@bp.errorhandler(KeyError)
@bp.errorhandler(zipfile.BadZipFile)
def invalid(exc):
    return jsonify(ok=False, error=reason(exc)), 400


@bp.errorhandler(OSError)
@bp.errorhandler(sqlite3.Error)
def storage_error(exc):
    if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return jsonify(ok=False, error="另一项备份或恢复正在运行，请稍后重试"), 409
    return jsonify(ok=False, error=reason(exc)), 503
