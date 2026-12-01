"""#119 Android/Web contract. All endpoints use existing library authentication.

GET /api/import-tag-rules -> {ok,revision:int,rules:[rule],import_types:[string]}.
rule={id,source,import_type,tags:[string]}. New id is "". Nonempty conditions
are ANDed and exact. import_type="" (any), txt, epub, cbz, web, download.
source="" (any), stable novel source_uid, canonical manga adapter, local/local_cbz,
transfer (single-book package), web:<hostname>, opds:<hostname>, or komga:<connection_id>.
GET /api/import-tag-rules/sources -> {ok,sources:[string]} from this library.
A rule requires at least one condition.

POST /api/import-tag-rules/preview {revision,rule,delete:false}
 -> {ok,revision,token,items:[{work,title,add:[string],remove:[string]}]}.
POST /api/import-tag-rules/apply {revision,rule,delete,token,backfill:[work,...]}
 -> same as GET rules. Empty backfill means future imports only. Obsolete links
owned by an edited/deleted rule are withdrawn. Preview is read-only. Stale
rule/preview returns 409. Selected works must occur on that preview.

GET /api/work-tags?kind=novel|manga&key=...&source=... -> {ok,work,revision,
manual:[string],automatic:[string],suppressed:[string],tags:[string]}.
work={kind,key,source} (source="" for a novel, adapter key for a manga).
POST /api/work-tags {work,revision,op:"add"|"remove",tag:string} -> same shape.
add pins a manual label even when provided by a rule. remove suppresses that
label on this edition until deliberately added again. tags is the effective
personal union; published/source metadata and manual shelf groups remain owned
by their existing stores. Reimporting the same edition never enrolls an old
work in later rules. Errors return {ok:false,error} and a non-2xx status.
"""

from functools import lru_cache
import json
import sqlite3
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, render_template, request

from engine import import_tags as tags, web_capture
from engine.app_utils import InvalidProgressStore
from engine.manga.download_manager import _read_library_list
from server import manga_api, shelf_catalog, shelves, state

bp = Blueprint("import_tag_rules", __name__)


@bp.errorhandler(tags.TagError)
@bp.errorhandler(shelves.ShelfError)
def invalid(exc):
    return jsonify(ok=False, error=str(exc)), exc.status


@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
@bp.errorhandler(InvalidProgressStore)
def unavailable(_exc):
    return jsonify(ok=False, error="入库规则或标签暂时无法读写，请检查本机存储"), 503


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    response.cache_control.private = True
    return response


@lru_cache(maxsize=2048)
def legacy_capture(original, stamp):
    info = web_capture.provenance(original) if stamp else None
    return "web:" + urlsplit(info["url"]).hostname if info else ""


@lru_cache(maxsize=8192)
def cached_intake(folder, stamp):
    return tags.read_intake(folder) if stamp else None


def catalog():
    entries = {}
    for folder in shelf_catalog._folders(state.BOOKS_DIR):
        path = folder / "_state.json"
        stamp = shelf_catalog._file_stamp(path)
        if not stamp:
            continue
        record = shelf_catalog._novel_metadata(
            path, stamp, shelf_catalog._file_stamp(folder / "_metadata.json")
        )
        if not record or not record[1]:
            continue
        meta, _ = record
        origin = cached_intake(folder, shelf_catalog._file_stamp(folder / tags.RECEIPT)) or {}
        fmt = origin.get("import_type") or meta.get("import_format") or "download"
        source = origin.get("source") or meta.get("source_uid") or ""
        if not origin and fmt == "txt":
            original = folder / "original.txt"
            captured = legacy_capture(original, shelf_catalog._file_stamp(original))
            if captured:
                source, fmt = captured, "web"
        entries[tags.work_id("novel", folder.name)] = dict(
            title=meta.get("name") or folder.name, source=source, import_type=fmt
        )
    try:
        library = _read_library_list(manga_api.MANGA_LIBRARY_FILE)
    except FileNotFoundError:
        library = []
    except (ValueError, RecursionError) as exc:
        raise InvalidProgressStore() from exc
    for row in library:
        source, cid = row.get("source"), row.get("comic_id")
        if not isinstance(source, str) or not source or not isinstance(cid, (str, int)):
            continue
        if row.get("status") not in (None, "done"):
            continue
        key = str(cid)
        origin = row.get("tag_intake") or {}
        if not isinstance(origin, dict):
            raise InvalidProgressStore("漫画入库来源记录损坏")
        entries[tags.work_id("manga", key, source)] = dict(
            title=row.get("title") or key,
            source=origin.get("source") or tags.download_source(source, key),
            import_type=origin.get("import_type") or ("cbz" if source == "local_cbz" else "download"),
        )
    # A user can remove an index entry and keep the downloaded chapters on disk.
    for root in (manga_api.MANGA_DOWNLOADS_DIR, manga_api.MANGA_CACHE_DIR):
        for source_dir in shelf_catalog._folders(root):
            for folder in shelf_catalog._folders(source_dir):
                ident = tags.work_id("manga", folder.name, source_dir.name)
                if ident in entries:
                    continue
                manifest = folder / "_info.json"
                stamp = shelf_catalog._file_stamp(manifest)
                if (
                    not stamp
                    or not state._manga_download_copies(
                        state._manga_media_bases(source_dir.name, folder.name)
                    )[0]
                ):
                    continue
                meta = shelf_catalog._comic_metadata(manifest, stamp)
                origin = cached_intake(folder, shelf_catalog._file_stamp(folder / tags.RECEIPT)) or {}
                entries[ident] = dict(
                    title=meta.get("title") or folder.name,
                    source=origin.get("source") or tags.download_source(source_dir.name, folder.name),
                    import_type=origin.get("import_type")
                    or ("cbz" if source_dir.name == "local_cbz" else "download"),
                )
    return entries


def body():
    limit = 4 << 20
    if not request.is_json:
        raise tags.TagError("请提供 JSON 对象")
    raw = request.stream.read(limit + 1)
    if len(raw) > limit:
        raise tags.TagError("请求过大", 413)
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise tags.TagError("JSON 格式无效") from exc
    if not isinstance(data, dict):
        raise tags.TagError("请提供 JSON 对象")
    return data


@bp.get("/settings/import-tags")
def page():
    return render_template("import_tag_rules.html")


@bp.get("/api/import-tag-rules")
def rules():
    with tags.database(state.DATA_DIR) as db:
        return jsonify(ok=True, **tags.listing(db))


@bp.get("/api/import-tag-rules/sources")
def sources():
    return jsonify(
        ok=True, sources=sorted({row["source"] for row in catalog().values() if row["source"]})
    )


@bp.post("/api/import-tag-rules/preview")
def preview():
    data = body()
    spec = tags.rule(data.get("rule"))
    items = catalog()
    with tags.database(state.DATA_DIR) as db:
        return jsonify(
            ok=True, **tags.plan(db, data.get("revision"), spec, data.get("delete", False), items)
        )


@bp.post("/api/import-tag-rules/apply")
def apply_rule():
    data = body()
    spec = tags.rule(data.get("rule"))
    backfill = data.get("backfill")
    if not isinstance(backfill, list):
        raise tags.TagError("请明确选择要回填的作品")
    selected = {shelves._entry(ref)[0] for ref in backfill}
    with tags.database(state.DATA_DIR, True) as db:
        return jsonify(
            ok=True,
            **tags.apply(
                db,
                data.get("revision"),
                spec,
                data.get("delete", False),
                catalog(),
                data.get("token"),
                selected,
            ),
        )


@bp.get("/api/work-tags")
def work_tags():
    ident = shelves._entry(request.args.to_dict())[0]
    with tags.database(state.DATA_DIR) as db:
        return jsonify(ok=True, **tags.read_tags(db, ident))


@bp.post("/api/work-tags")
def edit_tags():
    data = body()
    ident = shelves._entry(data.get("work"))[0]
    with tags.database(state.DATA_DIR, True) as db:
        return jsonify(
            ok=True, **tags.edit_tag(db, ident, data.get("revision"), data.get("op"), data.get("tag"))
        )


@bp.get("/work-tags")
def work_page():
    ident = shelves._entry(request.args.to_dict())[0]
    return render_template("work_tags.html", work=tags.work(ident))
