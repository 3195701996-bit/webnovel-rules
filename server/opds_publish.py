"""Owner-managed OPDS 1.2 acquisition catalog. Reader credentials authorize only GET/HEAD."""
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4, uuid5
from xml.etree import ElementTree as ET

from flask import Blueprint, Response, abort, g, jsonify, request, url_for

from engine.app_utils import InvalidProgressStore
from server import opds_publications as books
from server import shelves, state

bp = Blueprint("opds_publish", __name__)
FEED = "/opds/library"
TYPE = "application/atom+xml;profile=opds-catalog;kind=acquisition"
PAGE_SIZE = 40
_EDITION = r"[0-9a-f]{64}"
_FILE = re.compile(re.escape(FEED) + r"/" + _EDITION + r"\.(?:epub|txt|cbz)")
_READER_ENDPOINTS = {"opds_publish.feed", "opds_publish.acquire"}


def reader_path(method, path):
    return method in ("GET", "HEAD") and (path == FEED or _FILE.fullmatch(path) is not None)


def reader_request():
    return request.endpoint in _READER_ENDPOINTS and reader_path(request.method, request.path)


@contextmanager
def _database(write=False):
    path = Path(state.DATA_DIR) / "opds_publish.sqlite3"
    if not write and not path.exists():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    uri = path.absolute().as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if write:
            db.execute("""CREATE TABLE IF NOT EXISTS publication (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1), revision TEXT NOT NULL,
                library TEXT NOT NULL, updated TEXT NOT NULL, digest TEXT NOT NULL, selected TEXT NOT NULL)""")
        yield db


def _settings(db):
    if db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='publication'").fetchone():
        row = db.execute("SELECT * FROM publication WHERE singleton=1").fetchone()
        if row:
            return dict(dict(row), selected=json.loads(row["selected"]))
    return {"revision": "0", "selected": [], "digest": "", "library": "", "updated": ""}


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
@bp.errorhandler(InvalidProgressStore)
def unavailable(_exc):
    return jsonify(ok=False, error="无法读取或保存发布书库，请检查本地存储"), 503


@bp.errorhandler(shelves.ShelfError)
def invalid(exc):
    return jsonify(ok=False, error=str(exc)), exc.status


@bp.before_request
def authenticate_reader():
    if request.endpoint not in _READER_ENDPOINTS:
        return
    if not reader_request():
        abort(404)
    with _database() as db:
        config = _settings(db)
    if not config["digest"]:
        abort(404)
    auth = request.authorization
    if not (auth and auth.type.lower() == "basic" and auth.username == "reader" and auth.password and
            hmac.compare_digest(config["digest"], hashlib.sha256(auth.password.encode()).hexdigest())):
        return Response(status=401, headers={"WWW-Authenticate": 'Basic realm="OPDS", charset="UTF-8"'})
    g.opds = config


def _item(edition, row, fmt, available):
    return {"id": edition, "title": row["title"], "author": row["author"], "kind": row["kind"],
                "format": fmt, "available": available}


@bp.get("/api/opds/publish")
def manage():
    try:
        page = max(1, int(request.args.get("page", "1")))
    except ValueError:
        raise shelves.ShelfError("页码无效")
    q = request.args.get("q", "").strip().casefold()
    candidates = books.candidates()
    rows = sorted(((edition, row) for edition, row in candidates.items()
                   if not q or any(q in row[field].casefold() for field in ("title", "author"))),
                  key=lambda pair: (pair[1]["title"].casefold(), pair[0]))
    pages = max(1, (len(rows) + PAGE_SIZE - 1) // PAGE_SIZE)
    page = min(page, pages)
    items = []
    for edition, row in rows[(page - 1) * PAGE_SIZE:page * PAGE_SIZE]:
        fmt, stamp = books.availability(row)
        items.append(_item(edition, row, fmt, stamp is not None))
    with _database() as db:
        config = _settings(db)
    return jsonify(ok=True, enabled=bool(config["digest"]), revision=config["revision"], username="reader",
                   feed_url=FEED, selected=config["selected"],
                   missing_selected=[i for i in config["selected"] if i not in candidates],
                   items=items, page=page, pages=pages, total=len(rows))


@bp.post("/api/opds/publish")
def publish():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise shelves.ShelfError("请选择发布范围")
    revision, enabled, selected = body.get("revision"), body.get("enabled"), body.get("selected")
    rotate = body.get("rotate", False)
    if (not isinstance(revision, str) or type(enabled) is not bool or type(rotate) is not bool
            or (rotate and not enabled) or not isinstance(selected, list)
            or not all(isinstance(i, str) and re.fullmatch(_EDITION, i) for i in selected)
            or len(set(selected)) != len(selected)):
        raise shelves.ShelfError("发布参数无效")
    with _database(True) as db:
        old = _settings(db)
        if revision != old["revision"]:
            raise shelves.ShelfError("发布设置已更改，请刷新", 409)
        additions = set(selected).difference(old["selected"])
        if additions and not additions.issubset(books.candidates()):
            raise shelves.ShelfError("可选作品已更改，请刷新", 409)
        digest = old["digest"] if enabled else ""
        reply = {"ok": True, "revision": uuid4().hex}
        if enabled and (rotate or not digest):
            password = secrets.token_urlsafe(32)
            digest = hashlib.sha256(password.encode()).hexdigest()
            reply["password"] = password
        db.execute("INSERT OR REPLACE INTO publication VALUES(1,?,?,?,?,?)",
                   (reply["revision"], old["library"] or str(uuid4()), datetime.now(timezone.utc).isoformat(),
                    digest, json.dumps(selected)))
    return jsonify(reply)


def _xml_text(text):
    return re.sub(r"[^\x09\x0a\x0d\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", "", text)


@bp.get(FEED)
def feed():
    config = g.opds
    library = UUID(config["library"])
    catalog = books.candidates()
    entries = []
    for edition in config["selected"]:
        row = catalog.get(edition)
        if row is not None:
            fmt, stamp = books.availability(row)
            if stamp is not None:
                updated = max(datetime.fromtimestamp(stamp, timezone.utc), datetime.fromisoformat(config["updated"]))
                entries.append((updated, edition, row, fmt))
    root = ET.Element("feed", xmlns="http://www.w3.org/2005/Atom")
    ET.SubElement(root, "id").text = library.urn
    ET.SubElement(root, "title").text = "个人书库"
    ET.SubElement(root, "updated").text = max((e[0].isoformat() for e in entries), default=config["updated"])
    ET.SubElement(ET.SubElement(root, "author"), "name").text = "个人书库"
    for rel in ("self", "start", "http://opds-spec.org/crawlable"):
        ET.SubElement(root, "link", rel=rel, href=url_for(".feed"), type=TYPE)
    ET.SubElement(root, "complete", xmlns="http://purl.org/syndication/history/1.0")
    for updated, edition, row, fmt in sorted(entries, key=lambda item: (item[0], item[1]), reverse=True):
        entry = ET.SubElement(root, "entry")
        ET.SubElement(entry, "id").text = uuid5(library, edition).urn
        ET.SubElement(entry, "title").text = _xml_text(row["title"])
        ET.SubElement(entry, "updated").text = updated.isoformat()
        if row["author"]:
            ET.SubElement(ET.SubElement(entry, "author"), "name").text = _xml_text(row["author"])
        ET.SubElement(entry, "content", type="text").text = f"本地可读的 {fmt.upper()} 副本"
        ET.SubElement(entry, "link", rel="http://opds-spec.org/acquisition", type=books.MEDIA[fmt],
                      href=url_for(".acquire", edition=edition, fmt=fmt))
    return Response(ET.tostring(root, encoding="utf-8", xml_declaration=True), content_type=TYPE)


@bp.get(FEED + "/<edition>.<fmt>")
def acquire(edition, fmt):
    if edition not in g.opds["selected"]:
        abort(404)
    row = books.candidates().get(edition)
    if row is None:
        abort(404)
    try:
        return books.download(row, fmt)
    except FileNotFoundError:
        abort(404)
    except ValueError:
        return jsonify(ok=False, error="本地副本已变化或无法读取，请检查书库"), 409
