"""Edition-scoped interactive lookup, selected-field writes and persistent one-step undo."""
import base64
import hashlib
import json
import os
import secrets
import tempfile
import threading
import time
from collections import OrderedDict
from pathlib import Path

from flask import Blueprint, Response, jsonify, request, url_for

from engine import novel_metadata, open_library as ol
from engine.app_utils import atomic_write, text_write_lock
from engine.epub_assets import MEDIA_TYPES, asset_path
from server import manga_metadata as manga, state

bp = Blueprint("catalog_match", __name__)
_tokens = OrderedDict()
_lock = threading.Lock()
LABEL = dict(title="书名", author="作者", description="简介", cover="封面")
NOVEL = dict(title="name", author="author", description="intro", cover="epub_cover")
MANGA = dict(title="title", description="description", cover="cover_b64")


class Conflict(Exception):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def issue(target, role, data):
    with _lock:
        token = secrets.token_urlsafe(24)
        _tokens[token] = (time.monotonic() + 900, target, role, data)
        while len(_tokens) > 512:
            _tokens.popitem(last=False)
        return token


def recall(token, target, role):
    with _lock:
        row = _tokens.get(token) if isinstance(token, str) else None
        if not row or row[0] < time.monotonic() or row[1:3] != (target, role):
            raise Conflict("预览已过期，请重新搜索并选择版本")
        return row[3]


def read(path):
    if path.parent.is_symlink() or path.is_symlink():
        raise OSError("资料路径异常")
    try:
        with path.open(encoding="utf-8") as stream:
            return json.load(stream)
    except FileNotFoundError:
        return None


class Edition:
    def __init__(self, key, source):
        if source:
            state._safe_seg(source)
            source, key = manga.identity(source, state._safe_comic_id(source, key))
        else:
            state._safe_seg(key, "书籍")
        self.target = (source, key)
        self.novel = not source
        self.fields = NOVEL if self.novel else MANGA
        if self.novel:
            folder = Path(state.BOOKS_DIR, key)
            self.guard = folder / "_state.json"
            if folder.is_symlink() or self.guard.is_symlink():
                raise ValueError("作品路径异常")
            self.record = folder / novel_metadata.FILENAME
            self.journal = folder / "_catalog_match_undo.json"
        else:
            self.guard = self.record = manga.record_path(source, key)
            self.journal = self.record.parent.parent / "_catalog_match_undo" / self.record.name

    def write_lock(self):
        if not self.novel:
            self.guard.parent.mkdir(parents=True, exist_ok=True)
        return novel_metadata.edition_write_lock(self.guard)

    def snapshot(self):
        record = read(self.record)
        if self.novel:
            info, rev = novel_metadata.metadata_snapshot(self.guard)
            book = info["book"]
            if not book.get("book_url"):
                raise ValueError("本书缺少稳定版本标识")
            record = record or dict(version=1, book_url=book["book_url"], metadata={})
            current = {f: book.get(k) or "" for f, k in self.fields.items()}
            if not current["cover"] and book.get("cover"):
                current["cover"] = "原书封面"
            return record, current, rev
        source, key = self.target
        if record is not None:
            manga.validate_record(record, source, key)
        record = record or dict(source=source, comic_id=key, revision=0, title="", description="", cover_b64="")
        originals = manga.source_fields(source, key)
        current = {f: record.get(k) or originals.get(f, "") for f, k in self.fields.items()}
        return record, current, digest([record, originals])

    def values(self, record):
        return record.get("catalog_fields", {}) if self.novel else record

    def updated(self, record, fields):
        if self.novel:
            extra = dict(record.get("catalog_fields", {}))
            for key, value in fields.items():
                if value is None:
                    extra.pop(key, None)
                else:
                    extra[key] = value
            result = {**record, "catalog_fields": extra}
            if not extra:
                result.pop("catalog_fields")
                if not result["metadata"] and not result.get("bulk_receipts"):
                    return None
            if not novel_metadata._valid_record(result, result["book_url"]):
                raise ValueError("小说资料格式无效")
            return result
        result = {**record, **fields, "revision": record["revision"] + 1}
        if result.get("series") is None:
            result.pop("series", None)
        manga.validate_record(result, *self.target)
        return result

    def write(self, result):
        if result is None:
            self.record.unlink(missing_ok=True)
        else:
            atomic_write(self.record, result)

    def image_value(self, preview):
        name, image = ol.cover(preview["edition"]["cover_id"])
        if name != preview["image"]:
            raise Conflict("版本封面已更新，请重新预览")
        if not self.novel:
            return base64.b64encode(image).decode()
        path = asset_path(self.record.parent, name)
        path.parent.mkdir(exist_ok=True)
        if path.exists():
            if path.is_symlink() or path.read_bytes() != image:
                raise Conflict("本地同名封面内容异常")
        else:
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
                temp = Path(f.name)
                try:
                    f.write(image)
                    f.flush()
                    os.fsync(f.fileno())
                    os.replace(temp, path)
                finally:
                    temp.unlink(missing_ok=True)
        return name

    def active(self, record):
        log = read(self.journal) or {}
        if log and log.get("identity") != self.identity(record):
            return None
        pending = log.get("pending")
        if pending and pending["expected"] == digest(record):
            return pending["change"]
        return log.get("active")

    def identity(self, record):
        return record["book_url"] if self.novel else list(self.target)

    def commit(self, old, new, change):
        # Prepare recovery before replacing the edition. On interrupted finalization
        # the exact resulting record digest selects the committed recovery point.
        expected = new if new is not None else dict(version=1, book_url=old["book_url"], metadata={})
        identity = self.identity(old)
        atomic_write(self.journal, dict(identity=identity, active=self.active(old),
                                        pending=dict(expected=digest(expected), change=change)))
        self.write(new)
        # Once the edition commits, the pending receipt is sufficient even if
        # the final journal compaction runs out of storage.
        try:
            atomic_write(self.journal, dict(identity=identity, active=change))
        except OSError:
            pass

    def status(self):
        record, current, rev = self.snapshot()
        undo = self.active(record)
        return dict(revision=rev, matched=undo["label"] if undo else "", restorable=bool(undo),
                    current={k: ("已有封面" if v else "") if k == "cover" else v for k, v in current.items()})


def matches(target, rows):
    return [{**row, "candidate": issue(target, "candidate", row)} for row in rows]


def preview(book, row):
    edition = ol.details(row)
    proposed = {k: edition[k] for k in book.fields if k != "cover" and edition.get(k)}
    notice = "简介来自同作书目。" if edition["description"] and edition["description_scope"] == "work" else ""
    name = ""
    if edition["cover_id"]:
        try:
            name, _ = ol.cover(edition["cover_id"])
            proposed["cover"] = "此版本封面"
        except ol.CatalogUnavailable as e:
            notice += str(e) + "。可继续使用文字字段。"
    with text_write_lock(book.guard):
        status = book.status()
    token = issue(book.target, "preview", dict(edition=edition, image=name, fields=proposed, revision=status["revision"]))
    url = url_for("catalog_match.cover", token=token) if name else ""
    return dict(**status, edition=edition, fields=proposed, token=token, cover=url, notice=notice)


def apply_catalog_fields(data, book):
    approved = recall(data.get("token"), book.target, "preview")
    keys = data.get("fields")
    if (not isinstance(keys, list) or not keys or not all(isinstance(k, str) for k in keys)
            or len(set(keys)) != len(keys) or set(keys) - approved["fields"].keys()):
        raise ValueError("请选择此次预览中的字段")
    edits = data.get("edits", {})
    limits = {"title": 256, "author": 300, "description": 8000}
    if not isinstance(edits, dict) or any(k not in keys or k not in limits or not isinstance(v, str)
            or not v.strip() or len(v) > limits[k] for k, v in edits.items()):
        raise ValueError("校订文字为空、过长或不属于选中字段")
    record, _, revision = book.snapshot()
    if revision != approved["revision"]:
        raise Conflict("本地资料已变化，请重新预览")
    new = {}
    for key in keys:
        new[book.fields[key]] = book.image_value(approved) if key == "cover" else edits.get(key, approved["fields"][key]).strip()
    old = book.values(record)
    new = {k: v for k, v in new.items() if old.get(k) != v}
    if not new:
        return dict(**book.status(), unchanged=True)
    result = book.updated(record, new)
    ed = approved["edition"]
    change = dict(label=" · ".join(filter(None, [ed["title"], ed["publisher"], ed["date"], ed["edition"]])),
                  before={k: old.get(k) for k in new}, after={k: digest(v) for k, v in new.items()})
    book.commit(record, result, change)
    return book.status()


def restorable_fields(before, after, current):
    return {key: value for key, value in before.items() if digest(current.get(key)) == after[key]}


def restore_catalog_fields(data, book):
    old, _, rev = book.snapshot()
    active = book.active(old)
    if data.get("revision") != rev or not active:
        raise Conflict("恢复点或本地资料已变化，请重新读取")
    current = book.values(old)
    same = restorable_fields(active["before"], active["after"], current)
    if not same:
        raise Conflict("匹配过的字段已有新编辑，已保留当前资料")
    result = book.updated(old, same)
    book.commit(old, result, None)
    return dict(**book.status(), kept=[LABEL[f] for f, key in book.fields.items() if key in active["before"] and key not in same])


@bp.get("/api/catalog-match/cover/<token>")
def cover(token):
    with _lock:
        entry = _tokens.get(token)
    if not entry:
        return jsonify(error="封面预览已过期"), 404
    try:
        p = recall(token, entry[1], "preview")
        if not p["image"]:
            raise Conflict("该版本没有可用封面")
        name, image = ol.cover(p["edition"]["cover_id"])
        if name != p["image"]:
            raise Conflict("封面已变化")
        return Response(image, mimetype=MEDIA_TYPES[name.split(".")[-1]], headers={"Cache-Control": "no-store"})
    except (Conflict, ol.CatalogUnavailable) as e:
        return jsonify(error=str(e)), 409


@bp.route("/api/books/<key>/catalog-match", defaults={"source": None}, methods=["GET", "POST"])
@bp.route("/api/manga/<source>/<key>/catalog-match", methods=["GET", "POST"])
def match(key, source):
    try:
        book = Edition(key, source)
        if request.method == "GET":
            with text_write_lock(book.guard):
                result = book.status()
        else:
            data = request.get_json(silent=True)
            if not isinstance(data, dict):
                raise ValueError("请提交书目操作")
            action = data.get("action")
            if action == "search":
                terms = (data.get("isbn", ""), data.get("title", ""), data.get("author", ""))
                if not all(isinstance(x, str) and len(x) <= 300 for x in terms):
                    raise ValueError("查询字段过长")
                result = dict(items=matches(book.target, ol.search(*(x.strip() for x in terms))))
            elif action == "editions":
                if data.get("page"):
                    row, offset = recall(data["page"], book.target, "editions")
                else:
                    row, offset = recall(data.get("candidate"), book.target, "candidate"), 0
                rows, more = ol.editions(row, offset)
                result = dict(items=matches(book.target, rows),
                              next=issue(book.target, "editions", (row, offset + 12)) if more else "")
            elif action == "preview":
                result = preview(book, recall(data.get("candidate"), book.target, "candidate"))
            elif action in ("apply", "restore"):
                with book.write_lock():
                    result = apply_catalog_fields(data, book) if action == "apply" else restore_catalog_fields(data, book)
            else:
                raise ValueError("未知书目操作")
        return jsonify(ok=True, **result), 200, {"Cache-Control": "no-store"}
    except FileNotFoundError:
        return jsonify(ok=False, error="找不到本地版本"), 404
    except Conflict as e:
        return jsonify(ok=False, error=str(e)), 409
    except ol.CatalogUnavailable as e:
        return jsonify(ok=False, error=str(e)), 503
    except (ValueError, TypeError) as e:
        return jsonify(ok=False, error=str(e)), 400
    except (OSError, KeyError, AttributeError):
        return jsonify(ok=False, error="书目或本地资料无法读取，请重试或检查存储"), 503
