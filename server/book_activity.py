"""Private activity for one physical edition; no discovery, media reads or title matching."""
from bisect import bisect_left, bisect_right
from contextlib import closing
from functools import lru_cache
import json
from pathlib import Path
import sqlite3

from flask import Blueprint, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from engine import book_activity as log, novel_annotations
from engine.app_utils import InvalidProgressStore, read_progress_map
from server import manga_api, novel_api, state

bp = Blueprint("book_activity", __name__)


@bp.errorhandler(log.ActivityError)
def invalid(exc):
    return jsonify(ok=False, error=str(exc)), exc.status


@bp.errorhandler(OSError)
@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(InvalidProgressStore)
def unavailable(_exc):
    return jsonify(ok=False, error="本地活动记录无法读取或保存，请检查存储后重试"), 503


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    response.cache_control.private = True
    return response


def identity(kind, key, source):
    if (kind not in ("novel", "manga") or not isinstance(key, str) or not 0 < len(key) <= (512 if kind == "manga" else 128) or key == "."
            or not isinstance(source, str) or len(source) > 128 or (kind == "novel" and source)
            or source == "." or any(c in s for s in (key, source) for c in ("/", "\\", "\x00", ".."))
            or any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in key + source)):
        raise log.ActivityError("作品标识无效")
    if kind == "manga":
        if not source:
            raise log.ActivityError("漫画需要来源标识")
        try:
            key = state._safe_comic_id(source, key)
        except (ValueError, HTTPException):
            raise log.ActivityError("漫画标识无效") from None
        source = state.manga_identity_source(source)
    return dict(kind=kind, key=key, source=source)


def stamp(path):
    # File metadata invalidates only the decoded index; it never dates an event.
    try:
        if path.is_symlink():
            raise InvalidProgressStore()
        st = path.stat()
        return st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
    except FileNotFoundError:
        return None


@lru_cache(maxsize=8)
def index(path, revision, kind):
    if revision is None:
        return {}
    if kind == "library":
        with path.open(encoding="utf-8") as stream:
            try:
                rows = json.load(stream)
            except ValueError as exc:
                raise InvalidProgressStore() from exc
        if not isinstance(rows, list):
            raise InvalidProgressStore()
        out = {}
        for row in rows:
            if isinstance(row, dict) and isinstance(row.get("source"), str) and isinstance(row.get("comic_id"), str):
                src, cid = row["source"], row["comic_id"]
                out.setdefault((state.manga_identity_source(src), state._norm_comic_id(src, cid)), []).append(row)
        return out
    store = read_progress_map(path)
    if kind == "manga_progress":
        # Read sets for very long series can dwarf the position itself.
        return {work: [{k: row.get(k) for k in ("ts", "title", "pos", "chapter_label")} for _, row in rows]
                for work, rows in manga_api._manga_identity_index(store).items()}
    return store


def clean(value):
    return value[:300] if isinstance(value, str) else ""


@lru_cache(maxsize=32)
def dated_marks(path, revision, key):
    records = index(path, revision, "marks").get(key, {})
    if not isinstance(records, dict):
        raise InvalidProgressStore()
    items = []
    for ident, row in records.items():
        if not isinstance(row, dict):
            raise InvalidProgressStore()
        at = log.seconds(row.get("created_at"))
        if at and isinstance(ident, str):
            detail = clean(row.get("label") or row.get("title") or row.get("name"))
            if type(row.get("page")) is int:
                detail = (detail + f" · 第 {row['page']} 页").strip(" ·")
            items.append((at, ident, detail))
    return sorted(items)


def bookmarks(page, path, key):
    data = dated_marks(path, stamp(path), key)
    lo, hi = 0, len(data)
    if page.after:
        at, ident = page.after
        prefix = page.prefix + "bookmark:"
        suffix = ident[len(prefix):] if ident.startswith(prefix) else ("" if ident < prefix else "\U0010ffff")
        if page.desc:
            hi = bisect_left(data, (at, suffix))
        else:
            lo = bisect_right(data, (at, suffix, "\U0010ffff"))
    rows = data[max(lo, hi-page.limit-1):hi] if page.desc else data[lo:min(hi, lo+page.limit+1)]
    for at, ident, label in rows:
        page.add("bookmark", ident, at, label)


def novel_evidence(page, key):
    directory = Path(novel_api.BOOKS_DIR) / key
    path = directory / "_state.json"
    if directory.is_symlink():
        raise InvalidProgressStore()
    if stamp(path):
        data = state.load_book_state(str(path))
        if not isinstance(data, dict):
            raise InvalidProgressStore()
        if isinstance(data.get("book"), dict):
            page.title = clean(data["book"].get("name"))
        page.add("added", "library", data.get("added_at_ms"))
        db_path = directory / novel_annotations.STORE
        if stamp(db_path):
            edition = novel_annotations.edition_id(key, data)
            with closing(sqlite3.connect(db_path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
                fields = {row[1] for row in db.execute("PRAGMA table_info(annotations)")}
                if not fields:
                    raise InvalidProgressStore()
                if "at_ms" in fields:
                    clause, args = page.window("annotation")
                    rows = db.execute("SELECT id,at_ms,title FROM annotations WHERE edition=? AND at_ms IS NOT NULL" +
                                      clause + f" ORDER BY at_ms {page.direction},id {page.direction} LIMIT ?",
                                      (edition, *args, page.limit+1))
                    for ident, at, title in rows:
                        page.add("annotation", ident, at, clean(title))
    path = Path(novel_api.BOOK_PROGRESS_FILE)
    row = index(path, stamp(path), "progress").get(key)
    if row is not None:
        if not isinstance(row, dict):
            raise InvalidProgressStore()
        if type(row.get("idx")) is int and row["idx"] > 0:
            page.add("progress", "latest", log.seconds(row.get("ts")), clean(row.get("name")) or f"第 {row['idx']} 章")
    bookmarks(page, Path(novel_api.DATA_DIR) / "novel_bookmarks.json", key)


def manga_evidence(page, work):
    src, key = work["source"], work["key"]
    path = Path(manga_api.MANGA_LIBRARY_FILE)
    rows = index(path, stamp(path), "library").get((src, key), [])
    joined = [row["added_at_ms"] for row in rows if log.valid_ms(row.get("added_at_ms"))]
    if rows:
        page.title = clean(rows[0].get("title"))
    if joined:
        page.add("added", "library", min(joined))
    downloaded = []
    for row in rows:
        at = row.get("downloaded_at_ms")
        legacy = not log.valid_ms(at)
        if legacy:
            at = log.legacy_local(row.get("downloaded_at"))
        if at:
            downloaded.append((at, legacy))
    if downloaded:
        at, legacy = max(downloaded)
        if not joined or at != min(joined):
            page.add("download", "latest", at, "旧记录按本机时区解释" if legacy else "")
    path = Path(manga_api.MANGA_HISTORY_FILE)
    history = index(path, stamp(path), "manga_progress").get((src, key), ())
    latest = max((r for r in history if log.seconds(r.get("ts"))), key=lambda r: r["ts"], default=None)
    if latest:
        page.title = page.title or clean(latest.get("title"))
        page.add("progress", "latest", log.seconds(latest["ts"]), clean(latest.get("pos") or latest.get("chapter_label")))
    bookmarks(page, Path(manga_api.MANGA_DIR) / "_bookmarks.json", f"{src}:{key}")


@bp.get("/api/book-activity")
def activity():
    work = identity(request.args.get("kind"), request.args.get("key"), request.args.get("source", ""))
    page = log.Page(work, request.args.get("order", "desc"), request.args.get("tz", "UTC"),
                    request.args.get("limit", "40"), request.args.get("cursor", ""))
    log.read_sessions(state.DATA_DIR, page)
    if work["kind"] == "novel":
        novel_evidence(page, work["key"])
    else:
        manga_evidence(page, work)
    return jsonify(ok=True, work=work, title=page.title, **page.result())


@bp.post("/api/book-activity/sessions")
def sessions():
    if request.content_length is not None and request.content_length > 4096:
        raise log.ActivityError("会话请求过大", 413)
    request.max_content_length = 4096
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise log.ActivityError("请提供阅读会话")
    work = identity(data.get("kind"), data.get("key"), data.get("source", ""))
    log.record(state.DATA_DIR, work, data.get("session_id"), data.get("at_ms"), data.get("mode"))
    return jsonify(ok=True)


@bp.get("/book-activity")
def activity_page():
    work = identity(request.args.get("kind"), request.args.get("key"), request.args.get("source", ""))
    return render_template("book_activity.html", work=work)
