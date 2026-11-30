"""Reader-defined groups of installed novel and manga sources."""
import os
import uuid

from flask import Blueprint, jsonify, render_template, request

from engine import adapters, source_mgr
from engine.app_utils import InvalidProgressStore, read_progress_map, update_json
from server import capabilities, discovery_feed, manga_api, saved_searches, state

bp = Blueprint("source_groups", __name__)


def _path():
    return os.path.join(state.DATA_DIR, "source_groups.json")


def _catalog():
    sources = {}
    for source in source_mgr.load_all():
        key = source.get("uid")
        if (not isinstance(key, str) or not key or len(key) > 100 or key != key.strip()
                or any(ord(c) < 32 for c in key)):
            continue
        earlier = sources.get(("novel", key))
        if earlier and (earlier["state"] != "disabled" or not source.get("enabled", True)):
            continue
        availability = "ready" if adapters.supports_search(source) else "unsupported"
        sources["novel", key] = dict(kind="novel", key=key, name=source["bookSourceName"] if isinstance(source.get("bookSourceName"), str) and source["bookSourceName"] else key,
                                     state=availability if source.get("enabled", True) else "disabled")
    caps = capabilities.probe()
    comics, _ = manga_api.selectable_sources(caps, include="copymanga")
    for source in comics:
        key = source["key"]
        status = capabilities.source_status(key, caps)["status"]
        sources["manga", key] = dict(kind="manga", key=key, name=source["name"],
                                     state="unsupported" if status == "unsupported" else "ready")
    return sources


def _identity(row):
    return row["kind"], row["key"]


def _store(raw):
    for group in raw.values():
        try:
            revision = group["revision"]
            valid_revision = type(revision) is int or (isinstance(revision, str) and len(revision) == 32
                                                        and all(c in "0123456789abcdef" for c in revision))
            for member in group["members"]:
                if type(member.get("name")) in (int, float) and isinstance(member.get("key"), str):
                    member["name"] = member["key"]
            if not (isinstance(group["name"], str) and valid_revision
                    and isinstance(group["members"], list)
                    and all(m["kind"] in ("novel", "manga") and isinstance(m["key"], str)
                            and isinstance(m["name"], str) for m in group["members"])):
                raise InvalidProgressStore()
        except (AttributeError, TypeError, KeyError) as exc:
            raise InvalidProgressStore() from exc
    return raw


@bp.errorhandler(InvalidProgressStore)
def unreadable(_error):
    return jsonify(error="来源分组文件无法读取，请检查备份"), 409


@bp.get("/sources/groups")
def page():
    return render_template("source_groups.html")


@bp.get("/api/source-groups")
def listing():
    sources = _catalog()
    groups = [dict(group, id=key, members=[sources.get(_identity(m), dict(m, state="missing"))
                                          for m in group["members"]])
              for key, group in _store(read_progress_map(_path())).items()]
    return jsonify(groups=groups, sources=list(sources.values()))


class GroupError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@bp.errorhandler(GroupError)
def invalid(exc):
    return jsonify(error=str(exc)), exc.status


@bp.route("/api/source-groups", methods=["POST"])
def change():
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or body.get("op") not in ("save", "remove"):
        raise GroupError("分组操作无效")
    group_id = body.get("id", "")
    if not isinstance(group_id, str) or (not group_id and body["op"] == "remove"):
        raise GroupError("分组标识无效")
    key = group_id or uuid.uuid4().hex
    next_revision = uuid.uuid4().hex
    catalog = _catalog() if body["op"] == "save" else {}

    def apply(raw):
        groups = _store(raw)
        previous = groups.get(key)
        if group_id and not previous:
            raise GroupError("此分组已删除", 404)
        if previous and (type(body.get("revision")) not in (str, int) or str(body["revision"]) != str(previous["revision"])):
            raise GroupError("分组已更改，请重新打开后编辑", 409)
        if body["op"] == "remove":
            del groups[key]
            return groups
        name = body.get("name")
        if not isinstance(name, str) or not (1 <= len(name.strip()) <= 64) or any(ord(c) < 32 for c in name):
            raise GroupError("请输入 1 至 64 个字符的分组名称")
        name = name.strip()
        if any(k != key and g["name"].casefold() == name.casefold() for k, g in groups.items()):
            raise GroupError("已有同名分组", 409)
        if not isinstance(body.get("members"), list):
            raise GroupError("来源列表无效")
        known = {_identity(m): m for m in previous["members"]} if previous else {}
        members = {}
        for m in body["members"]:
            if not isinstance(m, dict) or m.get("kind") not in ("novel", "manga") or not isinstance(m.get("key"), str):
                raise GroupError("来源标识无效")
            identity = _identity(m)
            record = catalog.get(identity) or known.get(identity)
            if not record:
                raise GroupError("所选来源已移除，请重新选择", 409)
            members[identity] = {k: record[k] for k in ("kind", "key", "name")}
        groups[key] = dict(name=name, revision=next_revision,
                           members=list(members.values()))
        return groups
    update_json(_path(), apply, default={}, require_mapping=True)
    return jsonify(id=key, revision=next_revision if body["op"] == "save" else None)


@bp.get("/api/source-groups/<key>/search")
def search(key):
    group = _store(read_progress_map(_path())).get(key)
    if not group:
        raise GroupError("此分组已删除", 404)
    identity = request.args.get("kind"), request.args.get("source")
    if not any(_identity(m) == identity for m in group["members"]):
        raise GroupError("此来源不在分组中", 404)
    source = _catalog().get(identity)
    if not source or source["state"] != "ready":
        raise GroupError("此来源当前无法搜索", 409)
    try:
        query = saved_searches._conditions(dict(kind=identity[0], source=identity[1], q=request.args.get("q", "")))
    except ValueError as exc:
        raise GroupError(str(exc)) from exc
    rows, issue = discovery_feed._read_snapshot(dict(query=query, subscription={"rows": []}))
    if rows is None:
        raise GroupError(issue, 502)
    if any(row["source"] != identity[1] for row in rows):
        raise GroupError("来源返回的作品版本不匹配，请重试", 502)
    replay = saved_searches._present("", dict(query=query, name=source["name"]))["href"]
    return jsonify(rows=discovery_feed.linked_works(rows, identity[0]), warning=issue, href=replay, query=query)
