"""Personal shelves store references to editions independently of downloads and history."""
import json
import math
import os
import re
import secrets
import unicodedata
from uuid import uuid4
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request

from engine.app_utils import InvalidProgressStore, book_key_of, read_progress_map, update_json
from engine.manga.manager import local_only_work
from engine.source_mgr import withdrawn_novel_edition
from server import manga_metadata, shelf_rules, state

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


def _shelf_metadata(item):
    metadata = {}
    if author := item.get("author"):
        metadata["author"] = _text(author, 1024, "作者")
    tags = item.get("tags")
    if tags:
        if isinstance(tags, str) and len(tags) <= 4096:
            tags = [part.strip() for part in re.split(r"[,，、;；|]", tags) if part.strip()]
        if not isinstance(tags, list) or len(tags) > 64:
            raise ShelfError("作品标签无效")
        metadata["tags"] = list(dict.fromkeys(_text(tag, 150, "标签") for tag in tags))
    return metadata


def _new(name):
    return dict(name=name, revision=0, entries={})


def _validate_entries(entries):
    for ident, item in entries.items():
        try:
            if (_entry(item)[0] != ident or not isinstance(item.get("title"), str)
                    or type(item.get("added")) is not int):
                raise InvalidProgressStore()
            _shelf_metadata(item)
        except ShelfError as exc:
            raise InvalidProgressStore() from exc


def _groups(store):
    if store and (store.get("version") != 1 or not isinstance(store.get("groups"), dict)
                  or BUILTIN not in store["groups"]):
        raise InvalidProgressStore()
    if not store:
        store.update(version=1, groups={BUILTIN: _new("稍后读")})
    groups = store["groups"]
    for gid, group in groups.items():
        if (not isinstance(group, dict) or not isinstance(group.get("name"), str)
                or type(group.get("revision")) is not int or type(group.get("hidden", False)) is not bool
                or not isinstance(group.get("entries"), dict)):
            raise InvalidProgressStore()
        if "rule" in group:
            try:
                group["rule"] = shelf_rules.validate_rule(group["rule"])
            except ValueError as exc:
                raise InvalidProgressStore() from exc
            if gid == BUILTIN or group["entries"] or group.get("order"):
                raise InvalidProgressStore()
    return groups


def _path():
    return os.path.join(state.DATA_DIR, "personal_shelves.json")


def _get(groups, gid):
    if not isinstance(gid, str) or gid not in groups:
        raise ShelfError("该分组已移除，请返回分组列表", 404)
    return groups[gid]


def _rule(data):
    try:
        return shelf_rules.validate_rule(data)
    except ValueError as exc:
        raise ShelfError(str(exc)) from exc


def _catalog(groups):
    # shelf_catalog also uses the edition-identity and validation helpers in this module.
    from server.shelf_catalog import catalog_entries
    return catalog_entries(groups)


def _matching(catalog, rule):
    return {ident: item for ident, item in catalog.items() if shelf_rules.matches(rule, item)}


def _summary(gid, group, ident, entries):
    summary = dict(id=gid, name=group["name"], revision=group["revision"], count=len(entries),
                   contains=ident in entries, builtin=gid == BUILTIN, hidden=group.get("hidden", False))
    if "rule" in group:
        summary["rule"] = group["rule"]
    return summary


@bp.get("/api/shelves")
def list_shelves():
    groups = _groups(read_progress_map(_path()))
    identity = {k: request.args[k] for k in ("kind", "key", "source", "url") if k in request.args}
    ident = _entry(identity)[0] if "kind" in identity else None
    manual_only = request.args.get("manual_only") == "1"
    include_hidden = not manual_only and request.args.get("include_hidden") == "1"
    catalog = None
    summaries = []
    for gid, group in groups.items():
        if (manual_only and "rule" in group) or (group.get("hidden") and not include_hidden):
            continue
        entries = group["entries"]
        if "rule" in group:
            if catalog is None:
                catalog = _catalog(groups)
            entries = _matching(catalog, group["rule"])
        summaries.append(_summary(gid, group, ident, entries))
    return jsonify(groups=summaries, hidden_count=sum(bool(group.get("hidden")) for group in groups.values()))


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
        if "cached" not in row:
            row["cached"] = os.path.isfile(os.path.join(state.BOOKS_DIR, _segment(row["key"]), "_state.json"))
        if row.get("url") and withdrawn_novel_edition(row["source"], row["url"]):
            del row["source"], row["url"]
    elif local_only_work(row["source"], row["key"]):
        row["local"] = True
    return row


def _query():
    return request.args.get("q", "").casefold().strip()


def _page(items):
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        raise ShelfError("页码无效")
    pages = max(1, math.ceil(len(items) / 40))
    page = min(page, pages)
    start = (page - 1) * 40
    return dict(entries=[_display_entry(item) for item in items[start:start + 40]],
                total=len(items), offset=start, page=page, pages=pages)


def _alphabetical(entries):
    return [item for _, item in sorted(entries.items(), key=lambda pair: (pair[1]["title"].casefold(), pair[0]))]


@bp.get("/api/shelves/search")
def search_library():
    rule = _rule({key: request.args.get(key, "") for key in ("q", "kind", "status")})
    groups = _groups(read_progress_map(_path()))
    return jsonify(_page(_alphabetical(_matching(_catalog(groups), rule))))


def _members(groups, group):
    if "rule" in group:
        entries = _matching(_catalog(groups), group["rule"])
        return entries, _alphabetical(entries)
    entries = group["entries"]
    items = [entries[key] for key in _ordered_keys(group)]
    overrides = manga_metadata.collection_values()
    for index, item in enumerate(items):
        if item["kind"] == "manga":
            values = overrides(item["source"], item["key"])
            if values["revision"]:
                items[index] = manga_metadata.display_row(item["source"], item["key"], item.copy(), values=values)
    return entries, items


@bp.get("/api/shelves/<gid>/pick")
def pick_from_shelf(gid):
    groups = _groups(read_progress_map(_path()))
    _, items = _members(groups, _get(groups, gid))
    query = _query()
    choices = [item for item in items if query in item["title"].casefold()]
    return jsonify(entry=_display_entry(secrets.choice(choices)) if choices else None, total=len(choices))


@bp.get("/api/shelves/<gid>")
def shelf_contents(gid):
    groups = _groups(read_progress_map(_path()))
    group = _get(groups, gid)
    entries, items = _members(groups, group)
    query = _query()
    result = _page([item for item in items if query in item["title"].casefold()])
    return jsonify(group=_summary(gid, group, None, entries), **result)


def _work_to_add(raw, *, with_cover=False):
    ident, work = _entry(raw)
    if work.get("url") and withdrawn_novel_edition(work["source"], work["url"]):
        raise ShelfError("所选版本已退出内置书目，请刷新搜索结果", 409)
    title = _text(raw.get("title"), 1024, "书名")
    if work["kind"] == "manga":
        if not work["local"] and local_only_work(work["source"], work["key"]):
            raise ShelfError("所选作品已退出在线书目，请刷新搜索结果", 409)
        cover = _text(raw["cover"], 8192, "封面地址") if with_cover and raw.get("cover") else ""
        title, cover = manga_metadata.source_inputs(work["source"], work["key"], title, cover)
        if cover:
            work["cover"] = cover
    work["title"] = title or work["key"]
    work.update(_shelf_metadata(raw))
    return ident, work


def _add_work(group, ident, item, position=None):
    """Return True only for a new membership. Never move an existing edition on retry."""
    entries = group["entries"]
    if ident not in entries:
        if position is not None:
            order = _ordered_keys(group)
            order.insert(min(position - 1, len(order)), ident)
            group["order"] = order
        group["revision"] += 1
        entries[ident] = dict(item, added=group["revision"])
        return True
    previous = entries[ident]
    _validate_entries({ident: previous})
    extra = {key: item[key] for key in ("author", "tags") if item.get(key) and not previous.get(key)}
    if item.get("url") and not previous.get("url"):
        extra.update(source=item["source"], url=item["url"])
    if extra:
        previous.update(extra)
        group["revision"] += 1
    return False


def add_local_novel_to_later(key, title):
    ident, item = _work_to_add({"kind": "novel", "key": key, "title": title})

    def add(store):
        _add_work(_groups(store)[BUILTIN], ident, item)
        return store

    update_json(_path(), add, default={}, require_mapping=True)


def _selected_editions(raw_items, favorite):
    if not isinstance(raw_items, list) or not raw_items:
        raise ShelfError("请至少选择一个作品版本")
    works = {}
    for raw in raw_items:
        ident, work = _work_to_add(raw, with_cover=favorite)
        if work["kind"] == "manga":
            if local_only_work(work["source"], work["key"]):
                raise ShelfError("所选作品已退出在线书目，请刷新搜索结果", 409)
            if ":" in work["source"]:
                raise ShelfError("漫画源标识无效")
        elif favorite:
            raise ShelfError("漫画收藏仅支持漫画，请选择书架分组")
        works.setdefault(ident, work)
    return works


@bp.route("/api/shelves/batch", methods=["POST"])
def save_selected_editions():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ShelfError("批量收藏请求无效")
    favorite = data.get("favorite", False)
    if type(favorite) is not bool or (favorite and "id" in data) or (not favorite and not data.get("id")):
        raise ShelfError("请选择一个收藏位置")
    works = _selected_editions(data.get("items"), favorite)
    try:
        if favorite:
            from server import manga_api
            try:
                added = manga_api.add_search_favorites(works.values())
            except InvalidProgressStore as exc:
                raise ShelfError("漫画收藏无法读取，请检查备份", 409) from exc
        else:
            added = 0

            def collect(store):
                nonlocal added
                group = _get(_groups(store), data["id"])
                if "rule" in group or group.get("hidden"):
                    raise ShelfError("该分组不可加入，请重新选择收藏位置", 409)
                # The normal shelf puts new entries at the front. Reverse insertion
                # makes a batch appear there in the reader's selection order.
                for ident, item in reversed(works.items()):
                    added += _add_work(group, ident, item)
                return store

            update_json(_path(), collect, default={}, require_mapping=True)
    except OSError:
        raise ShelfError("收藏保存失败，请检查可用存储空间", 500)
    return jsonify(ok=True, added=added, existing=len(works) - added, total=len(works))


@bp.route("/api/shelves", methods=["POST"])
def change_shelves():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ShelfError("分组请求无效")
    op, gid = data.get("op"), data.get("id")
    if op not in ("create", "rename", "delete", "add", "remove", "visibility", "move", "rule"):
        raise ShelfError("分组操作无效")
    if op == "add":
        ident, item = _work_to_add(data.get("item"))
    elif op in ("remove", "move"):
        ident, item = _entry(data.get("item"))
    if op in ("create", "rename"):
        name = unicodedata.normalize("NFC", _text(data.get("name"), 48, "分组名"))
    rule = _rule(data.get("rule")) if op == "rule" or (op == "create" and "rule" in data) else None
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
                if rule is not None:
                    groups[target]["rule"] = rule
            elif groups[target].get("rule") != rule:
                raise ShelfError("已有同名分组，请换一个名字", 409)
        group = _get(groups, target)
        entries = group["entries"]
        if "rule" in group and op in ("add", "remove", "move"):
            raise ShelfError("智能分组按筛选条件自动收录作品", 409)
        if op == "rule" and "rule" not in group:
            raise ShelfError("此分组使用手动管理", 409)
        if op == "remove" and ident in entries:
            _validate_entries({ident: entries[ident]})
        if op in ("rename", "delete") and target == BUILTIN:
            raise ShelfError("稍后读是内置分组")
        if op in ("rename", "delete", "visibility", "move", "rule"):
            if type(data.get("revision")) is not int or data["revision"] != group["revision"]:
                raise ShelfError("分组已变化，请刷新后重试", 409)
        if op == "rule":
            if group["rule"] != rule:
                group["rule"] = rule
                group["revision"] += 1
        elif op == "visibility":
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
        elif op == "add":
            _add_work(group, ident, item, position)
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
