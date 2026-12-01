"""A reader-selected pair, with comparison-only positions scoped to its entry edition."""
from collections import Counter
from functools import lru_cache
from pathlib import Path
import re

from flask import Blueprint, jsonify, request

from engine import novel_locations
from engine.app_utils import InvalidProgressStore, cache_key_of, file_fingerprint, read_progress_map, update_json
from server import state

bp = Blueprint("parallel_reading", __name__)


class CompareError(ValueError):
    def __init__(self, message, status=400, code="invalid"):
        super().__init__(message)
        self.status, self.code = status, code


def book_key(value):
    if (not isinstance(value, str) or not state._SAFE_SEG_RE.fullmatch(value) or value in (".", "")
            or ".." in value or any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in value)):
        raise CompareError("书库标识无效")
    return value


def catalog_file(key):
    folder = Path(state.BOOKS_DIR) / book_key(key)
    path = folder / "_state.json"
    if folder.is_symlink() or path.is_symlink() or not path.is_file():
        raise CompareError("这部作品已不在本地书库", 404, "book_missing")
    return path


@lru_cache(maxsize=16)
def _catalog(path, stamp):
    book = state.load_book_state(str(path))
    if not isinstance(book, dict) or not isinstance(book.get("chapters"), list):
        raise CompareError("本地目录无法读取", 503, "catalog_unavailable")
    chapters = book["chapters"]
    urls = novel_locations.chapter_urls(chapters)
    files = [cache_key_of(url) for url in urls]
    counts = Counter(files)
    return {url:(i, novel_locations.chapter_name(chapters[i - 1], i), path.parent / (filename + ".cache"))
            for i, (url, filename) in enumerate(zip(urls, files), 1) if url and counts[filename] == 1}


@lru_cache(maxsize=96)
def _body(path, stamp, name):
    text = path.read_text(encoding="utf-8")
    if not text.strip():
        return None, 0
    data = novel_locations.chapter_text(name, text)
    return data["revision"], len(novel_locations.visible_lines(data))


def _cursor(raw):
    if not isinstance(raw, dict):
        raise CompareError("对读位置无效")
    url, revision = raw.get("chapter_url"), raw.get("revision")
    if (not isinstance(url, str) or not 0 < len(url) <= 8192 or not isinstance(revision, str)
            or not re.fullmatch("[0-9a-f]{64}", revision)):
        raise CompareError("对读位置缺少原章节身份")
    for key, low, high in (("index", 1, 2**31-1), ("paragraph", -1, 2**31-1), ("fraction", 0, 1000)):
        if type(raw.get(key)) is not int or not low <= raw[key] <= high:
            raise CompareError("对读段落或章内位置无效")
    return {key:raw[key] for key in ("chapter_url", "revision", "index", "paragraph", "fraction")}


def checked_cursor(key, raw):
    cursor = _cursor(raw)
    path = catalog_file(key)
    row = _catalog(path, file_fingerprint(path.stat())).get(cursor["chapter_url"])
    if row:
        index, name, body = row
        try:
            if not body.is_symlink() and body.is_file():
                revision, count = _body(body, file_fingerprint(body.stat()), name)
                if revision == cursor["revision"] and cursor["paragraph"] < count:
                    return dict(cursor, index=index)
        except (FileNotFoundError, UnicodeError):
            pass
    raise CompareError("正文或目录已变化，请在这一侧重新选章", 409, "position_changed")


def _initial(key):
    return dict(left_key=key, right_key=None, active="left", revision=0, positions={})


def _pair(record):
    left, right, active = book_key(record["left_key"]), record["right_key"], record["active"]
    if right is not None:
        book_key(right)
    if left == right or active not in ("left", "right") or (active == "right" and right is None):
        raise CompareError("请选择两部不同作品，并指定有效的活动侧")


def _stored(data, anchor):
    if not data:
        return _initial(anchor)
    try:
        _pair(data)
        if type(data["revision"]) is not int or data["revision"] < 1 or not isinstance(data["positions"], dict):
            raise ValueError
        for key, cursor in data["positions"].items():
            book_key(key)
            _cursor(cursor)
    except (ValueError, KeyError, TypeError) as exc:
        raise InvalidProgressStore("对读记录无法读取") from exc
    return data


@bp.route("/api/books/<anchor>/parallel-reading", methods=["GET", "POST"])
def parallel_reading(anchor):
    try:
        catalog_file(anchor)
        path = str(Path(state.DATA_DIR) / "parallel_reading" / (novel_locations.digest(anchor) + ".json"))
        if request.method == "GET":
            record = _stored(read_progress_map(path), anchor)
        else:
            body = request.get_json(silent=True)
            if not isinstance(body, dict) or type(body.get("revision")) is not int or body["revision"] < 0:
                raise CompareError("请先读取对读记录与修订号")
            if not body.keys() <= {"revision", "left_key", "right_key", "active", "positions"}:
                raise CompareError("含未知的对读字段")
            changed = {}
            if "left_key" in body:
                changed["left_key"] = book_key(body["left_key"])
            if "right_key" in body:
                changed["right_key"] = None if body["right_key"] is None else book_key(body["right_key"])
            if "active" in body:
                changed["active"] = body["active"]
            positions = body.get("positions", {})
            if not isinstance(positions, dict) or len(positions) > 2:
                raise CompareError("只能更新本次对读作品的位置")
            for k in ("left_key", "right_key"):
                if k in changed and not (k == "right_key" and changed[k] is None):
                    catalog_file(changed[k])
            validated = {key:checked_cursor(key, cursor) for key, cursor in positions.items()}

            def merge(current):
                old = _stored(current, anchor)
                if old["revision"] != body["revision"]:
                    raise CompareError("对读记录已在另一窗口改变，请重新读取", 409, "session_changed")
                new = {**old, **changed}
                _pair(new)
                if any(key not in (new["left_key"], new["right_key"]) for key in validated):
                    raise CompareError("位置与所选版本不一致")
                new["positions"] = {**old["positions"], **validated}
                return dict(new, revision=old["revision"] + 1)

            record = update_json(path, merge, {}, require_mapping=True)
        selected = (record["left_key"], record["right_key"])
        result = {**record, "positions":{k:record["positions"][k] for k in selected if k in record["positions"]}}
        response = jsonify(ok=True, **result)
        response.cache_control.no_store = True
        return response
    except CompareError as exc:
        return jsonify(error=str(exc), code=exc.code), exc.status
    except (InvalidProgressStore, OSError, RecursionError):
        return jsonify(error="对读记录无法读取或保存，请检查书库存储后重试"), 503
