"""Private reading preferences and edition-specific topic notes. Browsing never records a work."""
import hashlib
import json
import sqlite3
import unicodedata
from contextlib import closing, contextmanager
from pathlib import Path

from flask import Blueprint, jsonify, request

from engine.han_display import converter
from server import state

bp = Blueprint("content_advisories", __name__)
ORIGINS = ("publisher", "community", "source", "personal")
PREFERENCES = "preferences"
MAX_BODY = 8 << 20


def _text(value, limit, label):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label}需要 1 至 {limit} 个字符")
    if any(unicodedata.category(c) in ("Cc", "Cs") for c in value):
        raise ValueError(f"{label}含有无效字符")
    return value.strip()


def _canonical(label):
    normalized = " ".join(unicodedata.normalize("NFKC", label).casefold().split())
    if any("\u3400" <= c <= "\u9fff" for c in normalized):
        try:
            normalized = converter("t2s")(normalized)
        except (ImportError, OSError):
            pass  # Exact topic matching is still available on installations without OpenCC.
    return normalized


def _topics(values):
    if not isinstance(values, list) or len(values) > 64:
        raise ValueError("最多可设置 64 个题材")
    unique = {}
    for value in values:
        title = _text(value, 80, "题材")
        unique.setdefault(_canonical(title), title)
    return list(unique.values())


def _edition(work):
    if not isinstance(work, dict) or work.get("kind") not in ("manga", "novel"):
        raise ValueError("请选择小说或漫画的具体版本")
    kind = work["kind"]
    source = _text(work.get("source"), 512, "来源")
    work_id = _text(work.get("id"), 8192, "作品标识")
    if kind == "manga":
        work_id = state._norm_comic_id(source, work_id)
        source = state.manga_identity_source(source)
    return hashlib.sha256(f"{kind}\0{source}\0{work_id}".encode()).hexdigest()


def _evidence(work):
    values = work.get("evidence", [])
    if not isinstance(values, list) or len(values) > 128:
        raise ValueError("每部作品最多支持 128 条分类资料")
    by_topic = {}
    for item in values:
        if not isinstance(item, dict) or item.get("origin") not in ORIGINS[:-1]:
            raise ValueError("分类资料需要标明来源")
        key = _canonical(_text(item.get("topic"), 80, "分类"))
        by_topic.setdefault(key, set()).add(item["origin"])
    return by_topic


@contextmanager
def _store(write=False):
    path = Path(state.DATA_DIR) / "content_advisories.sqlite3"
    if not write and not path.exists():
        yield None
        return
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            if not write:
                yield None  # Another process is creating the first committed snapshot.
                return
            db.execute("CREATE TABLE topic_lists (key TEXT PRIMARY KEY, topics TEXT NOT NULL) WITHOUT ROWID")
            db.execute("PRAGMA user_version=1")
        elif version != 1:
            raise sqlite3.DatabaseError("unknown advisory store version")
        yield db


def _read(db, keys):
    if db is None:
        return {}
    slots = ",".join("?" for _ in keys)
    rows = db.execute(f"SELECT key, topics FROM topic_lists WHERE key IN ({slots})", keys)
    try:
        return {key: _topics(json.loads(value)) for key, value in rows}
    except (ValueError, TypeError, RecursionError) as exc:
        raise sqlite3.DatabaseError("invalid saved topic list") from exc


def _body():
    if not request.is_json:
        raise ValueError("需要 JSON 对象")
    raw = request.stream.read(MAX_BODY + 1)
    if len(raw) > MAX_BODY:
        raise ValueError("本次请求过大，请减少作品数量")
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ValueError("需要有效的 JSON 对象") from exc
    if not isinstance(value, dict):
        raise ValueError("需要 JSON 对象")  # noqa: TRY004 -- invalid request body returns HTTP 400
    return value


def _save(key, data):
    topics = _topics(data.get("topics"))
    previous = _topics(data["previous"]) if "previous" in data else None
    with _store(write=True) as db:
        current = _read(db, [key]).get(key, [])
        if previous is not None and current != previous and current != topics:
            return jsonify(error="其他页面已修改这些题材，请核对后再保存", topics=current), 409
        if current != topics:
            if topics:
                db.execute("INSERT OR REPLACE INTO topic_lists VALUES (?, ?)",
                           (key, json.dumps(topics, ensure_ascii=False)))
            else:
                db.execute("DELETE FROM topic_lists WHERE key=?", (key,))
    return jsonify(topics=topics)


@bp.after_request
def no_cache(response):
    response.cache_control.private = True
    response.cache_control.no_store = True
    return response


@bp.errorhandler(ValueError)
def invalid(exc):
    return jsonify(error=str(exc)), 400


@bp.errorhandler(OSError)
@bp.errorhandler(sqlite3.Error)
def unavailable(_exc):
    return jsonify(error="暂时无法读取或保存本地题材，请重试"), 503


@bp.route("/api/content-advisories/preferences", methods=["GET", "PUT"])
def preferences():
    if request.method == "PUT":
        data = _body()
        return _save(PREFERENCES, data)
    with _store() as db:
        return jsonify(topics=_read(db, [PREFERENCES]).get(PREFERENCES, []))


@bp.put("/api/content-advisories/personal")
def personal():
    data = _body()
    return _save(_edition(data), data)


@bp.post("/api/content-advisories/evaluate")
def evaluate():
    data = _body()
    works = data.get("works")
    if not isinstance(works, list) or len(works) > 200:
        raise ValueError("一次最多可核对 200 个作品版本")
    prepared = [(_edition(work), _evidence(work)) for work in works]
    with _store() as db:
        saved = _read(db, [PREFERENCES, *(key for key, _ in prepared)])
    topics = [(_canonical(label), label) for label in saved.get(PREFERENCES, [])]
    results = []
    for key, evidence in prepared:
        notes = saved.get(key, [])
        for label in notes:
            evidence.setdefault(_canonical(label), set()).add("personal")
        matches = [{"topic": label, "origins": [origin for origin in ORIGINS if origin in evidence[topic]]}
                   for topic, label in topics if topic in evidence]
        status = "unknown"
        if not topics:
            status = "off"
        elif matches:
            status = "matched"
        elif evidence:
            status = "unmatched"
        results.append({"status": status, "matches": matches, "personal": notes})
    return jsonify(enabled=bool(topics), results=results)
