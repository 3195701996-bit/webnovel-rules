"""Personal shelves store references to editions independently of downloads and history."""
import json
import math
import os
import secrets
import unicodedata
from uuid import uuid4
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request

from engine.app_utils import InvalidProgressStore, book_key_of, read_progress_map, update_json
from server import state

bp = Blueprint("shelves", __name__)
BUILTIN = "later"


class ShelfError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@bp.errorhandler(ShelfError)
def _invalid(exc):
    return jsonify(error=str(exc)), exc.status


@bp.errorhandler(InvalidProgressStore)
def _broken(_exc):
    return jsonify(error="书架分组配置无法读取，请检查备份"), 409


def _text(value, limit, name):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ShelfError(f"{name}无效")
    return value.strip()


def _segment(value):
    value = _text(value, 1024, "作品标识")
    if value == "." or ".." in value or "/" in value or "\\" in value:
        raise ShelfError("作品标识无效")
    return value


def _entry(data):
    if not isinstance(data, dict):
        raise ShelfError("缺少作品")
    kind = data.get("kind")
    if kind == "manga":
        source = _segment(data.get("source"))
        key = state._norm_comic_id(source, _segment(data.get("key")))
        if not key:
            raise ShelfError("漫画标识无效")
        local = data.get("local", False)
        if type(local) is not bool:
            raise ShelfError("目录类型无效")
        identity = [kind, state.manga_identity_source(source), key]
        item = dict(source=source, local=local or source == "local_cbz")
    elif kind == "novel":
        item = {}
        if data.get("url"):
            source = _segment(data.get("source"))
            url = _text(data["url"], 8192, "书籍地址")
            try:
                parsed = urlsplit(url)
                valid = parsed.scheme in ("http", "https") and bool(parsed.hostname)
            except ValueError:
                valid = False
            if not valid:
                raise ShelfError("书籍地址无效")
            key = _segment(book_key_of(source, url))
            if data.get("key") and data["key"] != key:
                raise ShelfError("小说来源与本地标识不一致")
            item.update(source=source, url=url)
        else:
            key = _segment(data.get("key"))
        identity = [kind, key]
    else:
        raise ShelfError("作品类型无效")
    item.update(kind=kind, key=key)
    return json.dumps(identity, ensure_ascii=False, separators=(",", ":")), item


def _new(name):
    return dict(name=name, revision=0, entries={})


def _validate_entries(entries):
    for ident, item in entries.items():
        try:
            if (_entry(item)[0] != ident or not isinstance(item.get("title"), str)
                    or type(item.get("added")) is not int):
                raise InvalidProgressStore()
        except ShelfError as exc:
            raise InvalidProgressStore() from exc


def _groups(store):
    if store and (store.get("version") != 1 or not isinstance(store.get("groups"), dict)
                  or BUILTIN not in store["groups"]):
        raise InvalidProgressStore()
    if not store:
        store.update(version=1, groups={BUILTIN: _new("稍后读")})
    groups = store["groups"]
    for group in groups.values():
        if (not isinstance(group, dict) or not isinstance(group.get("name"), str)
                or type(group.get("revision")) is not int or type(group.get("hidden", False)) is not bool
                or not isinstance(group.get("entries"), dict)):
            raise InvalidProgressStore()
    return groups


def _path():
    return os.path.join(state.DATA_DIR, "personal_shelves.json")


def _get(groups, gid):
    if not isinstance(gid, str) or gid not in groups:
        raise ShelfError("该分组已移除，请返回分组列表", 404)
    return groups[gid]


def _summary(gid, group, ident):
    return dict(id=gid, name=group["name"], revision=group["revision"], count=len(group["entries"]),
                contains=ident in group["entries"], builtin=gid == BUILTIN, hidden=group.get("hidden", False))


@bp.get("/api/shelves")
def list_shelves():
    groups = _groups(read_progress_map(_path()))
    identity = {k: request.args[k] for k in ("kind", "key", "source", "url") if k in request.args}
    ident = _entry(identity)[0] if "kind" in identity else None
    include_hidden = request.args.get("include_hidden") == "1"
    return jsonify(groups=[_summary(gid, group, ident) for gid, group in groups.items()
                           if include_hidden or not group.get("hidden")],
                   hidden_count=sum(bool(group.get("hidden")) for group in groups.values()))


def _ordered_keys(group):
    entries = group["entries"]
    _validate_entries(entries)
    saved = group.get("order", [])
    if not isinstance(saved, list) or not all(isinstance(key, str) and key in entries for key in saved):
        raise InvalidProgressStore()
    known = set(saved)
    if len(known) != len(saved):
        raise InvalidProgressStore()
    # Works newly added, including by a transfer from another library, start at the front.
    recent = sorted((key for key in entries if key not in known), key=lambda key: entries[key]["added"], reverse=True)
    return recent + saved


def _display_entry(item):
    row = item.copy()
    if row["kind"] == "novel":
        row["cached"] = os.path.isfile(os.path.join(state.BOOKS_DIR, _segment(row["key"]), "_state.json"))
    return row


def _query():
    return request.args.get("q", "").casefold().strip()


@bp.get("/api/shelves/<gid>/pick")
def pick_from_shelf(gid):
    group = _get(_groups(read_progress_map(_path())), gid)
    entries = group["entries"]
    _validate_entries(entries)
    query = _query()
    choices = [item for item in entries.values() if query in item["title"].casefold()]
    return jsonify(entry=_display_entry(secrets.choice(choices)) if choices else None, total=len(choices))


@bp.get("/api/shelves/<gid>")
def shelf_contents(gid):
    group = _get(_groups(read_progress_map(_path())), gid)
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        raise ShelfError("页码无效")
    query = _query()
    entries = group["entries"]
    items = [entries[key] for key in _ordered_keys(group) if query in entries[key]["title"].casefold()]
    pages = max(1, math.ceil(len(items) / 40))
    page = min(page, pages)
    start = (page - 1) * 40
    output = [_display_entry(item) for item in items[start:start + 40]]
    return jsonify(group=_summary(gid, group, None), entries=output, total=len(items), offset=start, page=page, pages=pages)


@bp.route("/api/shelves", methods=["POST"])
def change_shelves():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ShelfError("分组请求无效")
    op, gid = data.get("op"), data.get("id")
    if op not in ("create", "rename", "delete", "add", "remove", "visibility", "move"):
        raise ShelfError("分组操作无效")
    if op in ("add", "remove", "move"):
        ident, item = _entry(data.get("item"))
        if op == "add":
            item["title"] = _text(data["item"].get("title"), 1024, "书名")
    if op in ("create", "rename"):
        name = unicodedata.normalize("NFC", _text(data.get("name"), 48, "分组名"))
    position = data.get("position")
    if (op == "move" or (op == "add" and position is not None)) and (type(position) is not int or position < 1):
        raise ShelfError("请输入有效的位置")
    if op == "visibility" and type(data.get("hidden")) is not bool:
        raise ShelfError("分组可见性无效")
    result = {}

    def mutate(store):
        groups = _groups(store)
        target = gid
        if op == "create":
            existing = next((k for k, v in groups.items() if v["name"].casefold() == name.casefold()), None)
            target = existing or uuid4().hex
            if existing is None:
                groups[target] = _new(name)
        group = _get(groups, target)
        entries = group["entries"]
        if op in ("add", "remove") and ident in entries:
            _validate_entries({ident: entries[ident]})
        if op in ("rename", "delete") and target == BUILTIN:
            raise ShelfError("稍后读是内置分组")
        if op in ("rename", "delete", "visibility", "move"):
            if type(data.get("revision")) is not int or data["revision"] != group["revision"]:
                raise ShelfError("分组已变化，请刷新后重试", 409)
        if op == "visibility":
            if group.get("hidden", False) != data["hidden"]:
                group["hidden"] = data["hidden"]
                group["revision"] += 1
        elif op == "move":
            if ident not in entries or position > len(entries):
                raise ShelfError("作品或位置已变化，请刷新后重试", 409)
            order = _ordered_keys(group)
            if order[position - 1] != ident:
                order.remove(ident)
                order.insert(position - 1, ident)
                group["order"] = order
                group["revision"] += 1
        elif op in ("rename", "delete"):
            if op == "delete":
                _validate_entries(entries)
                del groups[target]
            else:
                if any(k != target and v["name"].casefold() == name.casefold() for k, v in groups.items()):
                    raise ShelfError("已有同名分组", 409)
                group["name"] = name
                group["revision"] += 1
        elif op == "add" and ident not in entries:
            if position is not None:
                order = _ordered_keys(group)
                order.insert(min(position - 1, len(order)), ident)
                group["order"] = order
            entries[ident] = dict(item, added=group["revision"] + 1)
            group["revision"] += 1
        elif op == "add" and item.get("url") and not entries[ident].get("url"):
            entries[ident].update(source=item["source"], url=item["url"])
            group["revision"] += 1
        elif op == "remove" and ident in entries:
            order = _ordered_keys(group)
            result["removed_position"] = order.index(ident) + 1
            if ident in group.get("order", []):
                group["order"].remove(ident)
            del entries[ident]
            group["revision"] += 1
        result.update(id=target, revision=group["revision"])
        return store

    try:
        update_json(_path(), mutate, default={}, require_mapping=True)
    except OSError:
        raise ShelfError("保存分组失败，请检查可用存储空间", 500)
    return jsonify(ok=True, **result)
