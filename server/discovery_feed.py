"""A first-page snapshot of each followed search or source category."""
import threading
import time
import uuid
from concurrent.futures import Future
from urllib.parse import urlencode, urlsplit

from flask import Blueprint, current_app, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from engine.app_utils import InvalidProgressStore, read_progress_map, update_json
from server import saved_searches as saved

bp = Blueprint("discovery_feed", __name__)
bp.register_error_handler(InvalidProgressStore, saved.unreadable)
TTL = 15 * 60
ROW_LIMIT = 20
_flights = {}
_lock = threading.Lock()


def _load():
    return saved._items(read_progress_map(saved._path()))


def _change(fn):
    def apply(store):
        fn(saved._items(store))
        return store
    return update_json(saved._path(), apply, default={}, require_mapping=True)


def _withdrawn(manga, source, key):
    if manga:
        from engine.manga.manager import local_only_work
        return local_only_work(source, key)
    from engine.source_mgr import withdrawn_novel_edition
    return withdrawn_novel_edition(source, key)


def _rows(payload, query):
    kind = query["kind"]
    manga = kind.startswith("manga")
    field = "results" if manga else "books" if kind == "novel_category" else "groups"
    if not isinstance(payload.get(field), list):
        raise ValueError("来源未返回有效列表")
    rows = []
    seen = set()
    for group in payload[field]:
        for edition in group.get("sources", [group]):
            title = group.get("title" if manga else "name") or ""
            source = edition.get("source" if manga else "source_uid") or query["source"]
            key = edition.get("id" if manga else "book_url")
            if not title or not source or key is None:
                continue
            key = str(key)
            if not key or (not manga and urlsplit(key).scheme not in ("http", "https")):
                continue
            if (source, key) in seen:
                continue
            seen.add((source, key))
            if _withdrawn(manga, source, key):
                continue
            rows.append(dict(key=key, source=source, title=title, author=group.get("author") or "",
                             source_name=edition.get("source_name") or source))
            if len(rows) == ROW_LIMIT:
                return rows
    if payload[field] and not seen:
        raise ValueError("来源返回的作品缺少可用的标识")
    return rows


def _lookup(query):
    from engine import explore
    from engine.source_mgr import get_by_uid, preferred_search_record
    from server import manga_api, novel_api

    kind, source = query["kind"], query["source"]
    if kind == "novel_category":
        src = get_by_uid(source)
        if not src or not src.get("enabled", True) or query["category"] not in {
            item["url"] for item in explore.parse_explore(src)
        }:
            raise ValueError("书源或订阅的榜单已不可用")
        try:
            return {"books": explore.explore(src, query["category"], page=1)}
        except explore.ExploreError as exc:
            raise ValueError("书源暂时无法读取榜单") from exc
    if kind == "novel":
        src = preferred_search_record(get_by_uid(source)) if source else None
        if source and (not src or not src.get("enabled", True)):
            raise ValueError("指定书源已停用或移除")
        response = novel_api._novel_search_response(query["q"], source, query["sort"], query["type"],
                                                    source_record=src)
    elif kind == "manga_category":
        response = manga_api._browse_manga_response(source, query["category"], 1, query)
    else:
        response = manga_api._manga_search_response(query["q"], source, 1, query.get("order", ""))
    response = current_app.make_response(response)
    data = response.get_json()
    if response.status_code >= 400 or not data or data.get("error"):
        raise ValueError((data or {}).get("error") or "来源请求失败")
    return data


def _read_snapshot(item):
    try:
        data = _lookup(item["query"])
        rows = _rows(data, item["query"])
        failed = data.get("errors") or {}
        if data.get("network_down"):
            raise ValueError("当前网络无法连接来源")
        if failed or data.get("partial") or data.get("timed_out_sources"):
            if not rows:
                raise ValueError("部分或全部来源未返回，暂时无法确认结果")
            seen = {(row["source"], row["key"]) for row in rows}
            for row in item["subscription"]["rows"]:
                if ((not failed or row["source"] in failed) and (row["source"], row["key"]) not in seen
                        and not _withdrawn(item["query"]["kind"].startswith("manga"), row["source"], row["key"])):
                    rows.append(row)
            return rows[:ROW_LIMIT], "部分来源未返回"
        return rows, ""
    except ValueError as exc:
        return None, str(exc)
    except HTTPException as exc:
        return None, "来源不可用（HTTP %s）" % exc.code
    except Exception:
        current_app.logger.exception("Failed to refresh discovery subscription")
        return None, "读取来源失败，请重试"


def linked_works(works, kind):
    manga = kind.startswith("manga")
    rows = []
    for work in works:
        params = {"source": work["source"], "id": work["key"]} if manga else {
            "source_uid": work["source"], "book_url": work["key"], "name": work["title"]}
        href = ("/manga_detail?" if manga else "/novel_detail?") + urlencode(params)
        rows.append(dict(work, href=href))
    return rows


def _public(key, item):
    result = saved._present(key, item)
    feed = item["subscription"]
    kind = item["query"]["kind"]
    manga = kind.startswith("manga")
    works = [row for row in feed["rows"] if not _withdrawn(manga, row["source"], row["key"])]
    error = feed["error"]
    if not works and feed["rows"] and not error:
        error = "上次结果中的作品已移出内置书目"
    result.update(rows=linked_works(works, kind), checked=feed["checked"], success=feed["success"], error=error)
    return result


@bp.get("/discovery-feed")
def page():
    return render_template("discovery_feed.html")


def _ordered(store):
    return sorted((key for key in store if "subscription" in store[key]),
                  key=lambda key: store[key]["subscription"].get("position", 0))


@bp.get("/api/discovery-feed")
def list_feed():
    store = _load()
    return jsonify(items=[_public(k, store[k]) for k in _ordered(store)],
                   ttl_seconds=TTL)


@bp.route("/api/discovery-feed/<key>/subscription", methods=["POST"])
def subscribe(key):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or type(body.get("follow")) is not bool:
        return jsonify(error="订阅状态无效"), 400

    def apply(store):
        if key not in store:
            return
        if body["follow"]:
            if "subscription" not in store[key]:
                previous = _ordered(store)
                position = store[previous[-1]]["subscription"].get("position", 0) + 1 if previous else 0
                store[key]["subscription"] = dict(epoch=uuid.uuid4().hex, position=position,
                                                  checked=0, success=0, error="", rows=[])
        else:
            store[key].pop("subscription", None)

    items = _change(apply)
    if key not in items:
        return jsonify(error="保存的条件已移除"), 404
    return jsonify(item=saved._present(key, items[key]))


@bp.route("/api/discovery-feed/<key>/move", methods=["POST"])
def move(key):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("direction") not in ("up", "down"):
        return jsonify(error="移动方向无效"), 400

    def apply(store):
        keys = _ordered(store)
        if key in keys:
            index = keys.index(key)
            target = index + (-1 if body["direction"] == "up" else 1)
            if 0 <= target < len(keys):
                keys[index], keys[target] = keys[target], keys[index]
                for position, identity in enumerate(keys):
                    store[identity]["subscription"]["position"] = position
    store = _change(apply)
    if key not in store or "subscription" not in store[key]:
        return jsonify(error="订阅已移除"), 404
    return jsonify(ids=_ordered(store))


@bp.route("/api/discovery-feed/<key>/refresh", methods=["POST"])
def refresh(key):
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or type(body.get("force")) is not bool:
        return jsonify(error="刷新选项无效"), 400
    # The read and flight registration share a lock. A concurrent automatic refresh
    # cannot start a second request using an already-outdated disk snapshot.
    with _lock:
        item = _load().get(key)
        if not item or "subscription" not in item:
            return jsonify(error="订阅已移除"), 404
        feed = item["subscription"]
        token = saved._path(), key, feed["epoch"]
        flight = _flights.get(token)
        leader = flight is None
        if leader:
            if not body["force"] and 0 <= time.time() - feed["checked"] < TTL:
                return jsonify(item=_public(key, item))
            flight = _flights[token] = Future()
    if leader:
        try:
            rows, error = _read_snapshot(item)
            def commit(store):
                current = store.get(key, {}).get("subscription")
                if current and current["epoch"] == token[2]:
                    current.update(checked=int(time.time()), error=error)
                    if rows is not None:
                        current.update(rows=rows, success=current["checked"])
            items = _change(commit)
            current = items.get(key, {})
            same = current.get("subscription", {}).get("epoch") == token[2]
            flight.set_result(_public(key, current) if same else None)
        except Exception as exc:
            flight.set_exception(exc)
        finally:
            with _lock:
                _flights.pop(token, None)
    result = flight.result()
    if result is None:
        return jsonify(error="订阅已更改，请刷新列表"), 409
    return jsonify(item=result)
