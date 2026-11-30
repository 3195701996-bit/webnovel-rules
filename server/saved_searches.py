"""Persist replayable discovery conditions independently of ephemeral search results."""
import hashlib
import json
import os
from urllib.parse import urlencode

from flask import Blueprint, jsonify, render_template, request

from engine.app_utils import InvalidProgressStore, read_progress_map, update_json
from server import state

bp = Blueprint("saved_searches", __name__)
PATHS = {"novel": "/", "manga": "/manga", "novel_category": "/explore", "manga_category": "/manga"}


def _path():
    return os.path.join(state.DATA_DIR, "saved_searches.json")


def _text(value, key, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ValueError("无效的搜索条件：" + key)
    value = value.strip()
    if required and not value:
        raise ValueError("缺少搜索条件：" + key)
    return value


def _field(data, key, limit, required=False):
    return _text(data.get(key, ""), key, limit, required)


def _choice(data, key, choices):
    value = _field(data, key, 32) or choices[0]
    if value not in choices:
        raise ValueError("不支持的搜索条件：" + key)
    return value


def _conditions(data):
    if not isinstance(data, dict) or data.get("kind") not in tuple(PATHS):
        raise ValueError("请选择有效的搜索或分类")
    kind = data["kind"]
    category = kind.endswith("_category")
    query = dict(kind=kind, source=_field(data, "source", 256, category))
    if category:
        query["category"] = _field(data, "category", 4096, True)
    else:
        query["q"] = _field(data, "q", 200, True)
    if kind == "novel":
        query["type"] = _choice(data, "type", ("all", "name", "author"))
        query["sort"] = _choice(data, "sort", ("default", "update", "word"))
    elif kind == "manga" and query["source"] == "jm":
        query["order"] = _choice(data, "order", ("mr", "mv", "mp", "tf", "tr", "md"))
    elif kind == "manga_category" and query["source"] == "copymanga":
        query["region"] = _choice(data, "region", ("", "0", "1", "2"))
        query["status"] = _choice(data, "status", ("", "0", "1", "2"))
        query["ordering"] = _choice(data, "ordering", ("-datetime_updated", "datetime_updated", "-popular", "popular"))
    return query


def _identity(query):
    encoded = json.dumps(query, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def _items(store):
    for key, item in store.items():
        try:
            query = _conditions(item["query"])
            name = _field(item, "name", 512, True)
            _field(item, "source_name", 256)
            if "subscription" in item:
                feed = item["subscription"]
                if not (isinstance(feed, dict) and isinstance(feed.get("epoch"), str) and feed["epoch"]
                        and all(type(feed.get(k)) is int for k in ("checked", "success"))
                        and isinstance(feed.get("error"), str) and isinstance(feed.get("rows"), list)
                        and type(feed.get("position", 0)) is int
                        and all(isinstance(row, dict) and all(isinstance(row.get(k), str)
                                for k in ("source", "key", "title", "author", "source_name"))
                                for row in feed["rows"])):
                    raise InvalidProgressStore()
            if query != item["query"] or _identity(query) != key or not name:
                raise InvalidProgressStore()
        except (TypeError, KeyError, ValueError) as exc:
            raise InvalidProgressStore() from exc
    return store


LABELS = {
    "kind": {"novel": "小说搜索", "manga": "漫画搜索", "novel_category": "小说榜单", "manga_category": "漫画分类"},
    "type": {"name": "书名", "author": "作者"}, "sort": {"word": "字数最多", "update": "最近更新"},
    "order": {"mr": "最近更新", "mv": "最多观看", "mp": "最多图片", "tf": "最多点赞", "tr": "评分", "md": "评论"},
    "region": {"0": "日漫", "1": "韩漫", "2": "美漫"}, "status": {"0": "连载中", "1": "已完结", "2": "短篇"},
    "ordering": {"-datetime_updated": "时间倒序", "datetime_updated": "时间正序", "-popular": "热度倒序", "popular": "热度正序"},
}


def _present(key, item):
    query = item["query"]
    params = {k: v for k, v in query.items() if k != "kind"}
    params["replay"] = "1"
    labels = [LABELS["kind"][query["kind"]], item.get("source_name") or query["source"] or "全部源"]
    labels.extend(choices[query[k]] for k, choices in LABELS.items() if k != "kind" and query.get(k) in choices)
    return dict(id=key, query=query, name=item["name"], source_name=item.get("source_name", ""),
                subscribed="subscription" in item, description=" · ".join(labels), href=PATHS[query["kind"]] + "?" + urlencode(params))


@bp.errorhandler(InvalidProgressStore)
def unreadable(_exc):
    return jsonify(error="已保存的搜索无法读取，请检查备份"), 409


@bp.get("/saved-searches")
def page():
    return render_template("saved_searches.html")


@bp.get("/api/saved-searches")
def list_saved():
    items = _items(read_progress_map(_path()))
    return jsonify(items=[_present(k, v) for k, v in reversed(items.items())])


@bp.route("/api/saved-searches", methods=["POST"])
def save():
    data = request.get_json(silent=True)
    try:
        if not isinstance(data, dict):
            raise ValueError("缺少搜索条件")
        query = _conditions(data.get("query"))
        source_name = _text(data.get("source_name", ""), "source_name", 256)
        name = _text(data.get("name", ""), "name", 512) or query.get("q") or query["category"][:512]
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    key = _identity(query)

    def add(store):
        _items(store).setdefault(key, dict(query=query, name=name, source_name=source_name))
        return store

    items = update_json(_path(), add, default={}, require_mapping=True)
    return jsonify(item=_present(key, items[key]))


@bp.delete("/api/saved-searches/<key>")
def remove(key):
    def discard(store):
        _items(store).pop(key, None)
        return store

    update_json(_path(), discard, default={}, require_mapping=True)
    return jsonify(ok=True)
