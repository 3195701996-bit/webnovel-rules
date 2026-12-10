"""Private feed subscriptions and their offline text, separate from the user's books."""
import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from tempfile import SpooledTemporaryFile
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile

from flask import Blueprint, Response, jsonify, render_template, request, send_file

from engine import rss, rss_opml
from server import rss_audio, rss_fulltext, state
from server.rss_issue import IssueError, IssueRules, make_issue

bp = Blueprint("rss", __name__)
bp.register_blueprint(rss_audio.bp)

_BASE_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS feeds (
        id TEXT PRIMARY KEY, url TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
        updated_at TEXT NOT NULL, last_checked TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
        generation INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE IF NOT EXISTS articles (
        feed TEXT NOT NULL REFERENCES feeds(id) ON DELETE CASCADE, id TEXT NOT NULL,
        title TEXT NOT NULL, author TEXT NOT NULL, published TEXT NOT NULL, link TEXT NOT NULL,
        text TEXT NOT NULL, ordinal INTEGER NOT NULL, read INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY(feed, id)
    )""",
    "CREATE INDEX IF NOT EXISTS rss_order ON articles(feed, published DESC, ordinal DESC)",
    "CREATE INDEX IF NOT EXISTS rss_read_order ON articles(feed, read, published DESC, ordinal DESC)",
)

# Article IDs are nonempty hashes. The empty ID represents a channel-wide declaration.
_ISSUE_SCHEMA = (
    """CREATE TABLE IF NOT EXISTS rss_issue_exclusions (
        feed TEXT NOT NULL REFERENCES feeds(id) ON DELETE CASCADE, id TEXT NOT NULL,
        PRIMARY KEY(feed,id)
    ) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS rss_issue_catalog_ids (
        feed TEXT NOT NULL, id TEXT NOT NULL, catalog_id TEXT NOT NULL,
        PRIMARY KEY(feed,id), FOREIGN KEY(feed,id) REFERENCES articles(feed,id) ON DELETE CASCADE
    ) WITHOUT ROWID""",
)

_FEEDS = """
SELECT f.full_text,f.id, f.url, f.title, f.updated_at, f.last_checked, f.error,
       (SELECT count(*) FROM articles WHERE feed=f.id) AS count,
       (SELECT count(*) FROM articles WHERE feed=f.id AND read=0) AS unread
FROM feeds f
"""
_FIELDS = ("id, title, author, published, link, read, origin_failed, "
           + rss_fulltext.LABEL + " AS source_label, " + rss_audio.HAS_AUDIO + " AS has_audio")


def _migrate(db):
    if db.execute("PRAGMA user_version").fetchone()[0] >= 5:
        return
    with db:
        # Two requests may see v2 simultaneously. Recheck after acquiring the write lock.
        db.execute("BEGIN IMMEDIATE")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version < 2:
            for statement in _BASE_SCHEMA:
                db.execute(statement)
            db.execute("PRAGMA user_version=2")
        if version < 3:
            for statement in _ISSUE_SCHEMA:
                db.execute(statement)
            db.execute("""INSERT OR IGNORE INTO rss_issue_exclusions(feed,id)
                          SELECT id,'' FROM feeds WHERE error=?""", (rss.EXCLUDED_CHANNEL,))
            db.execute("PRAGMA user_version=3")
        if version < 4:
            rss_fulltext.migrate(db)
            db.execute("PRAGMA user_version=4")
        if version < 5:
            rss_audio.migrate(db)
            db.execute("PRAGMA user_version=5")


@contextmanager
def _database(write=False, *, audio_shelf=False):
    os.makedirs(state.DATA_DIR, exist_ok=True)
    with closing(sqlite3.connect(os.path.join(state.DATA_DIR, "rss.sqlite3"), timeout=10)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        _migrate(db)
        if audio_shelf:
            # BEGIN IMMEDIATE must reserve both stores. Attaching after BEGIN
            # leaves audio writes as an unsafe deferred read-to-write upgrade.
            rss_audio._attach(db)
        with db:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db


class Missing(Exception):
    pass


@bp.errorhandler(Missing)
def missing(error):
    return jsonify(error="订阅或文章已移除"), 404


@bp.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 400


@bp.errorhandler(rss.FeedUnavailable)
def upstream(error, **details):
    status = 422 if isinstance(error, rss.ExcludedReadership) else 502
    return jsonify(error=str(error), **details), status


def _feed(db, fid):
    row = db.execute(_FEEDS + " WHERE f.id=?", (fid,)).fetchone()
    if row is None:
        raise Missing
    return dict(dict(row), full_text=bool(row["full_text"]))


def _article(row):
    if row is None:
        raise Missing
    return dict(dict(row), has_audio=bool(row["has_audio"]), read=bool(row["read"]), origin_failed=bool(row["origin_failed"]))


def _require_object(data):
    if not isinstance(data, dict):
        raise ValueError("请提供有效的请求内容")  # noqa: TRY004 -- HTTP 400 for invalid JSON


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _store(db, fid, title, items):
    # New undated items have a stable order even after they rotate off the publisher's feed.
    ordinal = db.execute("SELECT coalesce(max(ordinal),0) FROM articles WHERE feed=?", (fid,)).fetchone()[0]
    before = db.total_changes
    db.executemany("""
        INSERT INTO articles(feed,id,title,author,published,link,text,ordinal,feed_kind)
        VALUES (:feed,:id,:title,:author,:published,:link,:text,:ordinal,:feed_kind)
        ON CONFLICT(feed,id) DO UPDATE SET
            title=excluded.title, author=excluded.author, published=excluded.published,
            origin_text=CASE WHEN (link,text,feed_kind) IS (excluded.link,excluded.text,excluded.feed_kind)
                             THEN origin_text ELSE '' END,
            origin_failed=CASE WHEN (link,text,feed_kind) IS (excluded.link,excluded.text,excluded.feed_kind)
                               THEN origin_failed ELSE 0 END,
            retry_after=CASE WHEN (link,text,feed_kind) IS (excluded.link,excluded.text,excluded.feed_kind)
                             THEN retry_after ELSE 0 END,
            link=excluded.link, text=excluded.text, feed_kind=excluded.feed_kind
        WHERE (title,author,published,link,text,feed_kind) IS NOT
              (excluded.title,excluded.author,excluded.published,excluded.link,excluded.text,excluded.feed_kind)
    """, (dict(item, feed=fid, ordinal=ordinal + index, feed_kind=item.get("feed_kind", "legacy"))
          for index, item in enumerate(reversed(items), 1)))
    rss_audio.store_declarations(db, fid, items)
    changed = db.total_changes != before
    db.execute("DELETE FROM rss_issue_exclusions WHERE feed=? AND id=''", (fid,))
    db.executemany("DELETE FROM rss_issue_exclusions WHERE feed=? AND id=?",
                   ((fid, item["id"]) for item in items))
    db.executemany("""
        INSERT INTO rss_issue_catalog_ids(feed,id,catalog_id) VALUES (?,?,?)
        ON CONFLICT(feed,id) DO UPDATE SET catalog_id=excluded.catalog_id
        WHERE catalog_id!=excluded.catalog_id
    """, ((fid, item["id"], item["catalog_id"]) for item in items if item.get("catalog_id")))
    # A rotated entry can still be read or exported. Withhold only an identified
    # cached record that the publisher now explicitly excludes.
    db.executemany("""INSERT OR IGNORE INTO rss_issue_exclusions(feed,id)
                      SELECT feed,id FROM articles WHERE feed=? AND id=?""",
                   ((fid, eid) for eid in getattr(items, "withheld_ids", ())))
    now = _now()
    db.execute("""UPDATE feeds SET updated_at=CASE WHEN title!=? OR ? THEN ? ELSE updated_at END,
                  title=?,last_checked=?,error='' WHERE id=?""", (title, changed, now, title, now, fid))


@bp.get("/rss")
def page():
    return render_template("rss.html")


@bp.errorhandler(IssueError)
def issue_error(error):
    return jsonify(error=str(error)), error.status


@bp.get("/api/rss/issue/preview")
def issue_preview():
    rules = IssueRules.from_query(request.args)
    with _database() as db:
        response = jsonify(make_issue(db, rules))
    response.cache_control.no_store = True
    return response


@bp.get("/api/rss/issue.epub")
def issue_epub():
    rules = IssueRules.from_query(request.args)
    revision = request.args.get("revision", "")
    if not re.fullmatch(r"[0-9a-f]{64}", revision):
        raise ValueError("请先预览本期内容")
    artifact = SpooledTemporaryFile(max_size=2 << 20)  # noqa: SIM115 -- the response owns the stream on success
    try:
        with _database() as db, ZipFile(artifact, "w", ZIP_DEFLATED) as archive:
            make_issue(db, rules, archive=archive, revision=revision)
        length = artifact.tell()
        artifact.seek(0)
        name = re.sub(r'[/\\:*?"<>|]', "_", rules.title).strip(" .") or "阅读期刊"
        response = send_file(artifact, mimetype="application/epub+zip", as_attachment=True,
                             download_name=name + ".epub", conditional=False, etag=False)
        response.content_length = length
        response.cache_control.no_store = True
        return response
    except BaseException:
        artifact.close()
        raise


@bp.get("/api/rss")
def subscriptions():
    with _database() as db:
        return jsonify(feeds=[dict(dict(row), full_text=bool(row["full_text"])) for row in db.execute(
            _FEEDS + " ORDER BY f.updated_at DESC, f.title, f.id")])


@bp.route("/api/rss", methods=["POST"])
def subscribe():
    data = request.get_json(silent=True)
    _require_object(data)
    row, added = _subscribe(rss.subscription_url(data.get("url")))
    return jsonify(feed=row, added=added), 201 if added else 200


def _opml_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS opml_folders (
        feed TEXT NOT NULL REFERENCES feeds(id) ON DELETE CASCADE,
        folder TEXT NOT NULL, alias TEXT NOT NULL, PRIMARY KEY(feed,folder)) WITHOUT ROWID""")


def _store_folders(db, fid, locations):
    if locations:
        _opml_table(db)
        db.executemany("INSERT OR IGNORE INTO opml_folders VALUES(?,?,?)",
                       ((fid, json.dumps(item["folders"], ensure_ascii=False), item["title"]) for item in locations))


def _subscribe(url, locations=()):
    with _database(write=bool(locations)) as db:
        existing = db.execute("SELECT id FROM feeds WHERE url=?", (url,)).fetchone()
        if existing:
            _store_folders(db, existing["id"], locations)
            return _feed(db, existing["id"]), False
    title, items = rss.fetch(url)
    with _database(write=True) as db:
        fid = uuid4().hex
        now = _now()
        inserted = db.execute("""INSERT INTO feeds(id,url,title,updated_at,last_checked) VALUES (?,?,?,?,?)
                                 ON CONFLICT(url) DO NOTHING""", (fid, url, title, now, now)).rowcount
        if inserted:
            _store(db, fid, title, items)
        else:
            fid = db.execute("SELECT id FROM feeds WHERE url=?", (url,)).fetchone()["id"]
        _store_folders(db, fid, locations)
        return _feed(db, fid), bool(inserted)


@bp.get("/rss/opml")
def opml_page():
    return render_template("rss_opml.html")


@bp.post("/api/rss/opml/preview")
def opml_preview():
    if request.content_length and request.content_length > rss_opml.MAX_BYTES:
        raise ValueError("请选择 1 MiB 以内的 OPML 文件")
    result = rss_opml.parse(request.stream.read(rss_opml.MAX_BYTES + 1))
    with _database() as db:
        existing = {r["url"] for r in db.execute("SELECT url FROM feeds")}
    for item in result["items"]:
        item["subscribed"] = item["url"] in existing
    return jsonify(result)


@bp.post("/api/rss/opml/import")
def opml_import():
    if request.content_length and request.content_length > rss_opml.MAX_BYTES:
        raise ValueError("订阅分组超过上限")
    data = request.get_json(silent=True)
    _require_object(data)
    row, added = _subscribe(rss.subscription_url(data.get("url")), rss_opml.locations(data.get("locations")))
    return jsonify(feed=row, added=added), 201 if added else 200


@bp.get("/api/rss/opml/export")
def opml_export():
    with _database(write=True) as db:
        _opml_table(db)
        rows = db.execute("""SELECT f.url,f.title,g.folder,g.alias FROM feeds f
            LEFT JOIN opml_folders g ON f.id=g.feed ORDER BY g.folder,f.title,f.url""")
        raw = rss_opml.export(rows)
    return Response(raw, mimetype="text/x-opml",
                    headers={"Content-Disposition": 'attachment; filename="subscriptions.opml"', "Cache-Control": "no-store"})


@bp.route("/api/rss/<fid>/refresh", methods=["POST"])
def refresh(fid):
    with _database(write=True) as db:
        if not db.execute("UPDATE feeds SET generation=generation+1 WHERE id=?", (fid,)).rowcount:
            raise Missing
        url, generation = db.execute("SELECT url,generation FROM feeds WHERE id=?", (fid,)).fetchone()
    try:
        title, items = rss.fetch(url)
        failure = None
    except rss.FeedUnavailable as exc:
        failure = exc
    # A later refresh or an unsubscribe takes precedence over a slow network response.
    with _database(write=True) as db:
        current = db.execute("SELECT generation FROM feeds WHERE id=?", (fid,)).fetchone()
        if current is None:
            raise Missing
        if current[0] == generation:
            if failure is not None:
                if isinstance(failure, rss.ExcludedReadership):
                    db.execute("INSERT OR IGNORE INTO rss_issue_exclusions(feed,id) VALUES (?,'')", (fid,))
                db.execute("UPDATE feeds SET last_checked=?,error=? WHERE id=?", (_now(), str(failure), fid))
                return upstream(failure, feed=_feed(db, fid))
            _store(db, fid, title, items)
        feed = _feed(db, fid)
    if current[0] == generation and feed["full_text"]:
        rss_fulltext.supplement(_database, fid, generation)
    with _database() as db:
        return jsonify(feed=_feed(db, fid))


@bp.post("/api/rss/<fid>/full-text")
def full_text(fid):
    data = request.get_json(silent=True)
    _require_object(data)
    enabled = data.get("enabled")
    if type(enabled) is not bool:
        raise ValueError("请选择是否补取全文")
    with _database(write=True) as db:
        feed = _feed(db, fid)
        if feed["full_text"] == enabled:
            return jsonify(feed=feed)
        db.execute("UPDATE feeds SET full_text=?, generation=generation+1 WHERE id=?", (enabled, fid))
        generation = db.execute("SELECT generation FROM feeds WHERE id=?", (fid,)).fetchone()[0]
    if enabled:
        rss_fulltext.supplement(_database, fid, generation)
    with _database() as db:
        return jsonify(feed=_feed(db, fid))


@bp.route("/api/rss/<fid>", methods=["DELETE"])
def unsubscribe(fid):
    with _database(write=True) as db:
        if not db.execute("DELETE FROM feeds WHERE id=?", (fid,)).rowcount:
            raise Missing
    return jsonify(ok=True)


@bp.get("/api/rss/<fid>/entries")
def entries(fid):
    try:
        offset = int(request.args.get("offset", 0))
        limit = int(request.args.get("limit", 30))
    except ValueError:
        raise ValueError("页码或分页数量无效") from None
    unread = request.args.get("unread", "0")
    if not 0 <= offset <= 2**63 - 1 or not 1 <= limit <= 200 or unread not in ("0", "1"):
        raise ValueError("页码、分页数量或未读筛选无效")
    with _database() as db:
        feed = _feed(db, fid)
        condition = " AND read=0" if unread == "1" else ""
        rows = db.execute(f"SELECT {_FIELDS} FROM articles WHERE feed=?" + condition +
                          " ORDER BY published DESC, ordinal DESC LIMIT ? OFFSET ?",
                          (fid, limit + 1, offset)).fetchall()
        return jsonify(feed=feed, items=[_article(row) for row in rows[:limit]],
                       next_offset=offset + limit if len(rows) > limit else None)


@bp.get("/api/rss/<fid>/entries/<eid>")
def article(fid, eid):
    with _database() as db:
        row = db.execute(f"SELECT {_FIELDS},{rss_fulltext.TEXT} AS text FROM articles WHERE feed=? AND id=?", (fid, eid)).fetchone()
        return jsonify(entry=_article(row), feed=_feed(db, fid))


@bp.route("/api/rss/<fid>/entries/<eid>/read", methods=["POST"])
def set_read(fid, eid):
    data = request.get_json(silent=True)
    _require_object(data)
    read = data.get("read")
    if not isinstance(read, bool):
        raise ValueError("已读状态需为布尔值")  # noqa: TRY004 -- HTTP 400 for invalid JSON
    with _database(write=True) as db:
        db.execute("UPDATE articles SET read=? WHERE feed=? AND id=?", (read, fid, eid))
        row = db.execute(f"SELECT {_FIELDS} FROM articles WHERE feed=? AND id=?", (fid, eid)).fetchone()
        return jsonify(entry=_article(row), feed=_feed(db, fid))
