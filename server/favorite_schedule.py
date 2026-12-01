"""Daily, opt-in checks of the existing manga favorites inbox."""
import json
import logging
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta
from pathlib import Path

from flask import Blueprint, jsonify, request

from engine.app_utils import InvalidProgressStore, read_progress_map
from server import manga_api as manga, shelves, state

bp = Blueprint("favorite_schedule", __name__)
DEFAULT = dict(revision=0, enabled=False, time="08:00", scope="all", shelf_ids=[], skip_unread=False)
RETRY_SECONDS = 300
POLL_SECONDS = 15


def _path():
    return Path(state.DATA_DIR) / "favorite-check-schedule.sqlite3"


@contextmanager
def _database():
    with closing(sqlite3.connect(_path())) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("CREATE TABLE IF NOT EXISTS settings (id INTEGER PRIMARY KEY, config TEXT, changed REAL)")
        db.execute("""CREATE TABLE IF NOT EXISTS runs
                      (day TEXT PRIMARY KEY, revision INTEGER, status TEXT, error TEXT DEFAULT '')""")
        db.execute("""CREATE TABLE IF NOT EXISTS jobs
                      (day TEXT, src TEXT, cid TEXT, stamp TEXT, status TEXT DEFAULT 'pending',
                       attempts INTEGER DEFAULT 0, retry REAL DEFAULT 0, PRIMARY KEY(day,src,cid))""")
        yield db


def startup_uses_schedule():
    if not _path().exists():
        return False
    with _database() as db:
        return _config(db)[0]["enabled"]


def _config(db):
    row = db.execute("SELECT config,changed FROM settings WHERE id=1").fetchone()
    return (json.loads(row[0]), row[1]) if row else (DEFAULT.copy(), 0)


def _slot(day, config):
    # Resolve each civil day separately, including the local daylight-saving rules.
    return datetime.combine(day, datetime.strptime(config["time"], "%H:%M").time()).timestamp()


def _groups():
    return shelves._groups(read_progress_map(shelves._path()))


def _selected(config):
    if config["scope"] == "all":
        return None
    groups = _groups()
    members = set()
    catalog = None
    for gid in config["shelf_ids"]:
        group = groups.get(gid)
        if group is None:
            continue
        entries = group["entries"]
        if "rule" in group:
            if catalog is None:
                catalog = shelves._catalog(groups)
            entries = shelves._matching(catalog, group["rule"])
        else:
            shelves._validate_entries(entries)
        members.update((manga.manga_identity_source(item["source"]), item["key"])
                       for item in entries.values() if item["kind"] == "manga")
    return members


def _last(db):
    run = db.execute("SELECT * FROM runs ORDER BY day DESC LIMIT 1").fetchone()
    if not run:
        return None
    counts = dict(db.execute("SELECT status,count(*) FROM jobs WHERE day=? GROUP BY status", (run["day"],)))
    return dict(date=run["day"], status=run["status"], error=run["error"],
                **{key: counts.get(key, 0) for key in ("succeeded", "failed", "skipped", "pending")})


def _view(db, groups, now):
    cfg, changed = _config(db)
    last = _last(db)
    day = datetime.fromtimestamp(now).date()
    due = _slot(day, cfg)
    if due < changed or (last and last["date"] >= day.isoformat()):
        due = _slot(day + timedelta(days=1), cfg)
    return dict(ok=True, **cfg, timezone=datetime.fromtimestamp(now).astimezone().tzname(),
                shelves=[dict(id=gid, name=g["name"]) for gid, g in groups.items()
                         if not g.get("hidden") or gid in cfg["shelf_ids"]],
                next_run_at=int(due) if cfg["enabled"] else None, last_run=last)


def _valid(data, groups, old):
    if not isinstance(data, dict) or type(data.get("revision")) is not int:
        return False
    ids = data.get("shelf_ids")
    if not (type(data.get("enabled")) is bool and type(data.get("skip_unread")) is bool
            and isinstance(data.get("time"), str) and re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", data["time"])
            and data.get("scope") in ("all", "shelves") and isinstance(ids, list)
            and all(isinstance(i, str) and (i in groups or i in old["shelf_ids"]) for i in ids)
            and len(set(ids)) == len(ids)):
        return False
    return not ids if data["scope"] == "all" else bool(ids)


@bp.route("/api/manga/favorites/check-schedule", methods=["GET", "POST"])
def settings():
    try:
        groups = _groups()
        with _database() as db:
            if request.method == "POST":
                data = request.get_json(silent=True)
                db.execute("BEGIN IMMEDIATE")
                old, _ = _config(db)
                if not isinstance(data, dict) or type(data.get("revision")) is not int:
                    return jsonify(error="缺少计划修订号"), 400
                if old["revision"] != data["revision"]:
                    return jsonify(error="计划已在其他页面修改，请重读后确认"), 409
                if not _valid(data, groups, old):
                    return jsonify(error="请核对时间、收藏夹和积压条件"), 400
                cfg = {key: data[key] for key in DEFAULT}
                if old != cfg:
                    cfg["revision"] += 1
                    db.execute("INSERT OR REPLACE INTO settings VALUES (1,?,?)", (json.dumps(cfg), time.time()))
                    db.execute("UPDATE runs SET status='interrupted' WHERE status='running'")
            return jsonify(_view(db, groups, time.time()))
    except (InvalidProgressStore, OSError, sqlite3.Error, ValueError):
        return jsonify(error="无法读取或保存检查计划与分组，请检查存储并重试"), 503


def _favorites():
    saved = read_progress_map(manga.MANGA_FAV_FILE)
    manga._validate_favorites(saved)
    return manga._manga_identity_index(saved)


def _stamp(rows):
    return json.dumps(manga._merge_identity_values(rows).get("ts"))


def _jobs(day, cfg):
    members = _selected(cfg)
    for (src, cid), rows in _favorites().items():
        if src == manga.CBZ_SOURCE or manga.local_only_work(src, cid):
            continue
        if members is None or (src, cid) in members:
            yield day, src, cid, _stamp(rows)


def _check(job, cfg):
    src, cid = job["src"], job["cid"]
    receipt = job["day"] + "/" + str(cfg["revision"])
    rows = manga._manga_identity_rows(read_progress_map(manga.MANGA_FAV_FILE), src, cid)
    if not rows or _stamp(rows) != job["stamp"]:
        return "skipped"
    favorite = manga._merge_identity_values(rows)
    if favorite.get("schedule_receipt") == receipt:
        # A process can die after recording the catalog but before delivering its
        # opt-in download events. Replay that idempotent local handoff as well.
        sub = favorite.get("inbox_subscription")
        path = manga.manga_inbox.snapshot_path(manga.MANGA_FAV_FILE, src, cid, sub)
        snapshot = manga.manga_inbox.load_snapshot(path, sub)
        if snapshot:
            manga._dispatch_favorite_chapters(src, cid, snapshot)
            return "succeeded"
    selected = _selected(cfg)
    if selected is not None and (src, cid) not in selected:
        return "skipped"
    if cfg["skip_unread"]:
        hist = manga._manga_identity_record(manga._favorite_check_history(), src, cid)
        chapters = manga._manga_cached_chapters(src, cid)
        unread = manga._favorite_unread(hist, chapters)[0] if chapters else favorite.get("unread_count", 0)
        if int(unread or 0) > 0:
            return "skipped"
    with manga._manga_favorites_check_lock:
        if manga._manga_favorites_check_state["running"]:
            return "busy"
        manga._manga_favorites_check_state.update(running=True, total=1, checked=0,
                                                  succeeded=0, failed=0, started_at=time.time(), finished_at=0)
    result = "failed"
    try:
        result = manga.check_favorite_catalog(src, cid, rows, receipt)
        return result
    finally:
        with manga._manga_favorites_check_lock:
            manga._manga_favorites_check_state.update(running=False, checked=1, succeeded=int(result == "succeeded"),
                                                      failed=int(result == "failed"), finished_at=time.time())


def tick(now=None):
    """Dispatch at most one edition. A distinct SQLite writer lock dies with the process,
    leaving settings readable/editable while a source request is in flight."""
    if not _path().exists():
        return False
    now = time.time() if now is None else now
    today = datetime.fromtimestamp(now).date()
    day = today.isoformat()
    with _database() as db:
        cfg, changed = _config(db)
        due = _slot(today, cfg)
        if not cfg["enabled"]:
            return False
        last = db.execute("SELECT day,status FROM runs ORDER BY day DESC LIMIT 1").fetchone()
        if last and last["day"] < day and last["status"] == "running":
            db.execute("UPDATE runs SET status='interrupted' WHERE day=? AND status='running'", (last["day"],))
            db.commit()
        if not changed <= due <= now or (last and last["day"] == day and last["status"] != "running"):
            return False
        with closing(sqlite3.connect(str(_path()) + ".worker", timeout=0)) as guard:
            try:
                guard.execute("BEGIN IMMEDIATE")
            except sqlite3.OperationalError as exc:
                if exc.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                    return False
                raise
            db.execute("BEGIN IMMEDIATE")
            if cfg != _config(db)[0]:
                return False
            run = db.execute("SELECT * FROM runs WHERE day=?", (day,)).fetchone()
            if run and (run["status"] != "running" or run["revision"] != cfg["revision"]):
                return False
            if not run:
                # Only the latest result is displayed. Keep recent receipts for clock rollbacks.
                cutoff = (today - timedelta(days=31)).isoformat()
                db.execute("DELETE FROM jobs WHERE day<?", (cutoff,))
                db.execute("DELETE FROM runs WHERE day<?", (cutoff,))
                db.execute("INSERT INTO runs(day,revision,status) VALUES (?,?,'running')", (day, cfg["revision"]))
            # Record the scope once. A damaged library can be repaired and enumerated
            # again; an empty (or subsequently deleted) group never means all favorites.
            if not run or run["error"]:
                try:
                    jobs = list(_jobs(day, cfg))
                except (InvalidProgressStore, OSError, ValueError):
                    db.execute("UPDATE runs SET error=? WHERE day=?", ("收藏或分组无法读取，等待恢复", day))
                    return False
                db.executemany("INSERT OR IGNORE INTO jobs(day,src,cid,stamp) VALUES (?,?,?,?)", jobs)
                db.execute("UPDATE runs SET error='' WHERE day=?", (day,))
            job = db.execute("""SELECT * FROM jobs WHERE day=? AND status='pending' AND retry<=?
                                ORDER BY attempts,src,cid LIMIT 1""", (day, now)).fetchone()
            db.commit()
            if job:
                try:
                    result = _check(job, cfg)
                except (InvalidProgressStore, OSError, ValueError):
                    result = "failed"
                if result == "busy":
                    return False
                if result == "failed" and job["attempts"] < 2:
                    result = "pending"
                db.execute("""UPDATE jobs SET status=?,attempts=attempts+1,retry=?
                              WHERE day=? AND src=? AND cid=?""",
                           (result, now + RETRY_SECONDS, day, job["src"], job["cid"]))
            counters = dict(db.execute("SELECT status,count(*) FROM jobs WHERE day=? GROUP BY status", (day,)))
            if not counters.get("pending"):
                status = "partial" if counters.get("failed") else "done"
                db.execute("UPDATE runs SET status=? WHERE day=? AND status='running'", (status, day))
            db.commit()
            return bool(job)


def worker(stop):
    while not stop.is_set():
        try:
            worked = tick()
        except Exception:
            logging.getLogger(__name__).exception("定时收藏检查暂时失败")
            worked = False
        stop.wait(1 if worked else POLL_SECONDS)


@bp.get("/api/manga/favorites/check-schedule/dates")
def dates():
    page = request.args.get("page", 1, type=int)
    try:
        items = []
        for (src, cid), rows in _favorites().items():
            if src == manga.CBZ_SOURCE or manga.local_only_work(src, cid):
                continue
            fav = manga._merge_identity_values(rows)
            items.append(dict(source=src, comic_id=cid, title=fav.get("title") or cid,
                              publisher_next_date=fav.get("publisher_next_date") or None,
                              estimated_next_date=fav.get("estimated_next_date") or None,
                              checked_at=fav.get("checked_at") or None))
        items.sort(key=lambda item: (-(item["checked_at"] or 0), item["source"], item["comic_id"]))
        pages = max(1, (len(items) + 19) // 20)
        page = min(max(1, page), pages)
        return jsonify(ok=True, page=page, pages=pages, total=len(items), items=items[(page - 1) * 20:page * 20])
    except (InvalidProgressStore, OSError, ValueError):
        return jsonify(error="无法读取收藏的查更日期"), 503
