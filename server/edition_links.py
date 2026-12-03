"""Reader-managed edition relationships. A relation never changes a reader position."""
import json
import re
import sqlite3
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from flask import Blueprint, jsonify, request

from server import issue_coverage, shelves, state

bp = Blueprint("edition_links", __name__)


@bp.errorhandler(shelves.ShelfError)
def invalid(exc):
    return jsonify(error=str(exc)), exc.status


@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
def unavailable(_exc):
    return jsonify(error="无法读取或保存作品版本，请检查书库后重试"), 503


@bp.after_request
def private_response(response):
    response.headers["Cache-Control"] = "no-store"
    return response


def _clean_text(value, limit, name):
    value = shelves._text(value, limit, name)
    if any(unicodedata.category(char) in ("Cc", "Cs") for char in value):
        raise shelves.ShelfError(f"{name}无效")
    return value


def _work(raw):
    if isinstance(raw, dict):
        for field in ("source", "key", "url"):
            if field in raw and isinstance(raw[field], str) and any(
                unicodedata.category(char) in ("Cs", "Cc") for char in raw[field]
            ):
                raise shelves.ShelfError("作品标识含无效字符")
    ident, route = shelves._entry(raw)
    if route["kind"] == "manga" and shelves.local_only_work(route["source"], route["key"]):
        if not route["local"]:
            raise shelves.ShelfError("该漫画已退出在线书目，请从本地书库打开", 409)
    title = raw.get("title") or route["key"]
    route.update(title=_clean_text(title, 1024, "书名"), label="", owned=False, preferred=False)
    return ident, route


@contextmanager
def _database(write):
    path = Path(state.DATA_DIR) / "edition_links.sqlite3"
    if not write and not path.exists():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    uri = path.resolve().as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, timeout=10)) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        version, = db.execute("PRAGMA user_version").fetchone()
        if version == 0:
            if not write:
                yield None
                return
            db.execute("""CREATE TABLE editions (
                id TEXT PRIMARY KEY, revision TEXT NOT NULL, entry TEXT NOT NULL) WITHOUT ROWID""")
            db.execute("CREATE INDEX edition_groups ON editions(revision)")
            db.execute("PRAGMA user_version=1")
        elif version != 1:
            raise sqlite3.DatabaseError("unknown edition store version")
        yield db


def version_labels():
    """Explicit reader labels keyed by the saved edition, independent of its preferred sibling."""
    with _database(False) as db:
        if db is None:
            return {}
        labels = {}
        for ident, entry in db.execute("SELECT id, entry FROM editions"):
            label = json.loads(entry).get("label")
            if label:
                labels[ident] = label
        return labels


def manga_version_labels():
    labels = {}
    for ident, label in version_labels().items():
        route = json.loads(ident)
        if route[0] == "manga":
            labels[(route[1], route[2])] = label
    return labels


def _group(db, ident, work):
    """One snapshot for the selected edition and its siblings; unseen editions stay virtual."""
    rows = () if db is None else db.execute(
        "SELECT id, revision, entry FROM editions WHERE revision=(SELECT revision FROM editions WHERE id=?)",
        (ident,))
    members = {}
    revision = "0"
    try:
        for key, revision, entry in rows:
            member = json.loads(entry)
            if (shelves._entry(member)[0] != key or member["kind"] != work["kind"]
                    or not isinstance(member["title"], str) or not isinstance(member["label"], str)
                    or type(member["owned"]) is not bool or type(member["preferred"]) is not bool):
                raise ValueError("invalid edition")
            members[key] = member
        if sum(member["preferred"] for member in members.values()) > 1:
            raise ValueError("invalid preferred edition")
    except (ValueError, TypeError, KeyError, RecursionError) as exc:
        raise sqlite3.DatabaseError("invalid stored editions") from exc
    if not members:
        members[ident] = work
    return revision, members


def _save(db, members):
    # Each membership or attribute change invalidates all snapshots of this group.
    if len(members) == 1:
        ident, row = next(iter(members.items()))
        if not (row["owned"] or row["preferred"] or row["label"] or row.get("known_issues")):
            db.execute("DELETE FROM editions WHERE id=?", (ident,))
            return "0"
    revision = uuid4().hex
    db.executemany("INSERT OR REPLACE INTO editions VALUES (?, ?, ?)",
                   [(key, revision, json.dumps(member, ensure_ascii=False)) for key, member in members.items()])
    return revision


def _view(revision, members, ident):
    result = []
    for key in [ident, *(k for k in members if k != ident)]:
        row = {k: v for k, v in members[key].items() if k not in ("issue_starts", "known_issues")}
        result.append(dict(shelves._display_entry(row), current=key == ident))
    return jsonify(revision=revision, editions=result)


def _check_revision(expected, actual):
    if not isinstance(expected, str) or not re.fullmatch(r"(?:0|[0-9a-f]{32})", expected):
        raise shelves.ShelfError("请先查看当前版本信息")
    if expected != actual:
        raise shelves.ShelfError("版本资料已改变，请刷新后再操作", 409)


def _linkable(work):
    if work.get("url") and shelves.withdrawn_novel_edition(work["source"], work["url"]):
        raise shelves.ShelfError("该在线版本已退出内置书目", 409)


def _query_work():
    raw = request.args.to_dict()
    if "local" in raw:
        if raw["local"] not in ("1", "0", "true", "false"):
            raise shelves.ShelfError("目录类型无效")
        raw["local"] = raw["local"] in ("1", "true")
    return _work(raw)


@bp.get("/api/edition-links")
def edition_group():
    ident, work = _query_work()
    with _database(False) as db:
        revision, members = _group(db, ident, work)
    return _view(revision, members, ident)


@bp.post("/api/edition-links")
def change_editions():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise shelves.ShelfError("需要作品版本信息")
    ident, work = _work(data.get("work"))
    action = data.get("action")
    with _database(True) as db:
        revision, members = _group(db, ident, work)
        _check_revision(data.get("revision"), revision)
        current = members[ident]
        if action == "link":
            other_id, other = _work(data.get("other"))
            if other_id == ident or other["kind"] != work["kind"]:
                raise shelves.ShelfError("请选择同类型的另一个版本")
            _linkable(work)
            _linkable(other)
            other_rev, others = _group(db, other_id, other)
            _check_revision(data.get("other_revision"), other_rev)
            # Local and online novel routes can address the same saved member.
            _linkable(current)
            _linkable(others[other_id])
            if other_id not in members:
                if any(m["preferred"] for m in members.values()):
                    for member in others.values():
                        member["preferred"] = False
                members.update(others)
                if work["kind"] == "manga":
                    issue_coverage.share_catalog(members, issue_coverage.series(members))
                revision = _save(db, members)
        elif action == "unlink":
            if len(members) > 1:
                members.pop(ident)
                _save(db, members)
                members = {ident: current}
                revision = _save(db, members)
        elif action == "prefer":
            if not current["preferred"]:
                for key, member in members.items():
                    member["preferred"] = key == ident
                revision = _save(db, members)
        elif action in ("own", "label", "clear_preferred"):
            if action == "own":
                field, value = "owned", data.get("owned")
                if type(value) is not bool:
                    raise shelves.ShelfError("持有状态无效")
            elif action == "label":
                field, value = "label", data.get("label")
                if value != "":
                    value = _clean_text(value, 120, "版本名称")
            else:
                field, value = "preferred", False
            if current[field] != value:
                current[field] = value
                revision = _save(db, members)
        else:
            raise shelves.ShelfError("未知版本操作")
    return _view(revision, members, ident)


@bp.get("/api/edition-links/issues")
def issue_report():
    ident, work = _query_work()
    if work["kind"] != "manga":
        raise shelves.ShelfError("收录期号仅用于漫画版本")
    with _database(False) as db:
        revision, members = _group(db, ident, work)
        return jsonify(issue_coverage.report(revision, members, ident))


@bp.post("/api/edition-links/issues")
def change_issue_report():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise shelves.ShelfError("需要收录资料")
    ident, work = _work(data.get("work"))
    if work["kind"] != "manga":
        raise shelves.ShelfError("收录期号仅用于漫画版本")
    with _database(True) as db:
        revision, members = _group(db, ident, work)
        _check_revision(data.get("revision"), revision)
        issue_coverage.update(data, members, ident)
        revision = _save(db, members)
        return jsonify(issue_coverage.report(revision, members, ident))


@bp.get("/api/edition-links/issues/open")
def open_issue():
    ident, work = _query_work()
    if work["kind"] != "manga":
        raise shelves.ShelfError("请选择漫画副本")
    with _database(False) as db:
        revision, members = _group(db, ident, work)
        _check_revision(request.args.get("revision"), revision)
        row = members[ident]
        item = row.get("issue_starts", {}).get(request.args.get("issue"))
        if not row["owned"] or not item or item["evidence"] == "pending" or not item["chapter_id"]:
            raise shelves.ShelfError("此期尚无已确认的本地阅读位置", 409)
        return jsonify(issue_coverage.locate(row, item["chapter_id"], item["page"]))
