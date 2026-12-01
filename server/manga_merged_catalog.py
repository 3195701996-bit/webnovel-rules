"""A combined view of the manga editions a reader has explicitly linked."""
import sqlite3
from urllib.parse import urlencode

from flask import Blueprint, jsonify, make_response, request
from werkzeug.exceptions import HTTPException

from engine.manga.download_manager import _sort_chapters
from engine.manga.manager import local_only_work
from engine.source_versions import digest
from server import edition_links, manga_api, manga_source_migration, shelves, state

bp = Blueprint("manga_merged_catalog", __name__)
bp.register_error_handler(shelves.ShelfError, edition_links.invalid)
bp.register_error_handler(sqlite3.Error, edition_links.unavailable)
bp.after_request(edition_links.private_response)


def _edition_choices(member, local):
    source, key = member["source"], member["key"]
    local = local or source == "local_cbz" or local_only_work(source, key)
    params = {"source": source, "id": key}
    if local:
        params["catalog"] = "local"
    edition = dict(source=source, key=key, title=member["title"], local=local,
                   available=False, reason="", detail_url="/manga_detail?" + urlencode(params))
    try:
        reply = make_response(manga_api.api_manga_detail(source, key, local_catalog=local))
    except HTTPException as exc:
        edition["reason"] = str(exc.description)
        return edition, []
    data = reply.get_json(silent=True) or {}
    if reply.status_code != 200:
        edition["reason"] = data.get("error") or "读取此版本目录失败"
        return edition, []
    edition["title"] = member.get("label") or data.get("title") or edition["title"]
    if data.get("local_only"):
        local = edition["local"] = True
        edition["detail_url"] = "/manga_detail?" + urlencode(dict(params, catalog="local"))
    choices, seen = [], set()
    for section in ("volumes", "chapters"):
        for row in data.get(section) or []:
            ident, label = str(row.get("id") or ""), str(row.get("name") or "")
            if not ident or not label or ident in seen:
                edition["reason"] = "章节标识不完整或重复，请核对来源目录"
                return edition, []
            seen.add(ident)
            group = (row.get("group") or "").strip()
            choice = dict(source=source, key=key, id=ident, label=label, title=edition["title"],
                          local=local, index=len(choices), group=group)
            choices.append((section, choice))
    edition["available"] = bool(choices)
    if not choices:
        edition["reason"] = "没有本地可读章节" if local else "该版本目录为空"
    return edition, choices


def _group_key(section, choice):
    name = state._manga_chapter_name_key(choice["label"])
    ordinal = manga_source_migration.ordinal(name)
    group = state._manga_chapter_name_key(choice["group"])
    if group in ("默认", "默認", "default", "正篇", "正片", "本篇", "主线", "主線"):
        group = ""
    return section, group, ordinal or name


@bp.get("/api/manga/merged-catalog")
def merged_catalog():
    local = request.args.get("local", "0")
    if local not in ("0", "1"):
        raise shelves.ShelfError("目录类型无效")
    local = local == "1"
    ident, anchor = edition_links._work(dict(kind="manga", source=request.args.get("source"),
                                             key=request.args.get("key"), local=local))
    try:
        offset = int(request.args.get("offset", "0"))
        if offset < 0:
            raise ValueError
    except ValueError:
        raise shelves.ShelfError("目录起始位置无效") from None
    query = request.args.get("q", "").strip().casefold()
    with edition_links._database(False) as db:
        version, members = edition_links._group(db, ident, anchor)
    editions, groups = [], {}
    if len(members) > 1:
        members[ident] = dict(members[ident], source=anchor["source"])
        for who in (ident, *sorted(members.keys() - {ident})):
            edition, rows = _edition_choices(members[who], local)
            editions.append(edition)
            for section, choice in rows:
                grouped = groups.setdefault(_group_key(section, choice), {
                    "name": choice["label"], "choices": [], "section": section})
                grouped["choices"].append(choice)
    revision = digest([version, editions, list(groups.values())])
    if "revision" in request.args and request.args["revision"] != revision:
        return jsonify(error="版本或章节目录已变化，请重新读取"), 409
    items = []
    for section in ("volumes", "chapters"):
        ordered = _sort_chapters([row for row in groups.values() if row["section"] == section])
        for row in ordered:
            if query and not any(query in c[k].casefold() for c in row["choices"]
                                 for k in ("label", "title", "source", "group")):
                continue
            items.append(dict(label=row["name"], choices=row["choices"], conflict=len(row["choices"]) > 1))
    end = offset + 100
    return jsonify(ok=True, linked=len(members) > 1, revision=revision, editions=editions,
                   total=len(items), items=items[offset:end], next_offset=end if end < len(items) else None)
