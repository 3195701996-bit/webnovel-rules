"""ComicRack reading lists use the local manga catalog and the normal reader."""
import json
import sqlite3
from functools import lru_cache
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from flask import Blueprint, jsonify, render_template, request

from engine.manga import read_lists as lists
from engine.manga.local_cbz import SOURCE, _archive_members, _metadata, split_chapters
from server import edition_links, manga_api, manga_metadata, shelf_catalog, state
from server.imported_file import open_original

bp = Blueprint("manga_read_lists", __name__)


@bp.errorhandler(lists.ListError)
def invalid(exc):
    return jsonify(ok=False, error=str(exc)), exc.status


@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
def unavailable(_exc):
    return jsonify(ok=False, error="本地阅读清单暂时无法读写，请重试"), 503


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    response.cache_control.private = True
    return response


@lru_cache(maxsize=512)
def legacy_issue(original, stamp):
    # Older CBZ imports retained the publisher XML in the original archive.
    if not stamp:
        return "", ""
    try:
        with open_original(original, original.parent.name) as stream, ZipFile(stream) as archive:
            _, meta = _archive_members(archive)
            fields, _ = _metadata(archive, meta)
            return fields.get("Number", ""), fields.get("Year", "")
    except (BadZipFile, OSError, ValueError, NotImplementedError):
        return "", ""


def catalog(scope=None):
    books = []
    folders = {}
    sources = None if scope is None else {source for source, _ in scope}
    for root in (state.MANGA_DOWNLOADS_DIR, state.MANGA_CACHE_DIR):
        for src in shelf_catalog._folders(root):
            if sources is not None and src.name not in sources:
                continue
            for folder in shelf_catalog._folders(src):
                if scope is not None and (src.name, folder.name) not in scope:
                    continue
                if shelf_catalog._file_stamp(folder / "_info.json"):
                    folders.setdefault((src.name, folder.name), []).append((root, str(folder)))
    labels = edition_links.manga_version_labels()
    for (source, cid), bases in folders.items():
        manifests = state._manga_book_manifests(bases)
        copies, _ = state._manga_download_copies(bases, manifests=manifests)
        if not copies:
            continue
        base = bases[0][1]
        info = manifests.get((base, "_info.json"), {})
        if source == SOURCE and (info.get("comic_id") != cid or info.get("source") != SOURCE):
            continue
        rows = state._manga_local_chapter_rows(manifests)
        number, year = info.get("number", ""), info.get("year", "")
        if source == SOURCE and "number" not in info:
            original = Path(base) / "original.cbz"
            number, year = legacy_issue(original, shelf_catalog._file_stamp(original))
        # A CBZ's ComicInfo.Number identifies the whole archive. Its CBL opens
        # at the edition's first chapter. Other folders remain manually selectable.
        volumes, episodes = split_chapters(rows.values())
        first = next(iter(volumes or episodes), {}).get("id")
        personal_series = manga_metadata.display_values(source, cid).get("series")
        for key, row in rows.items():
            if key not in copies:
                continue
            label = row["name"]
            issue = row.get("number", "")
            if source == SOURCE and number:
                issue = number if key == first else ""
            elif not issue:
                kind, _, value = manga_api._label_key(label).partition(":")
                if kind in ("episode", "volume"):
                    issue = value
            title = str(info.get("title") or cid)
            books.append(dict(target=dict(source=source, comic_id=cid, chapter_id=key),
                              title=title, chapter=label, filename=info.get("filename", ""),
                              edition=labels.get((state.manga_identity_source(source), cid), ""),
                              series=str(personal_series or info.get("series") or title), number=str(issue or ""),
                              volume=str(info.get("volume") or ""), year=str(year or "")))
    return lists.Catalog(books)


def view(doc, lib):
    return dict(doc, entries=[lib.view(row) for row in doc["entries"]])


@bp.get("/read-lists")
def page():
    return render_template("manga_read_lists.html")


@bp.get("/api/read-lists")
def index():
    with lists.database(state.DATA_DIR) as db:
        rows = db.execute("SELECT id, name, revision, position FROM lists ORDER BY name COLLATE NOCASE, id")
        return jsonify(ok=True, lists=[dict(row) for row in rows])


@bp.get("/api/read-lists/books")
def books():
    q = lists.folded(lists.text(request.args.get("q", ""), 512))
    try:
        offset = int(request.args.get("offset", 0))
    except ValueError:
        raise lists.ListError("分页位置无效") from None
    if offset < 0:
        raise lists.ListError("分页位置无效")
    rows = []
    terms = q.split()
    for book in catalog().books.values():
        values = [str(book[k]) for k in (*lists.FIELDS, "title", "chapter", "edition", "filename")]
        searchable = lists.folded(" ".join([*values, *book["target"].values()]))
        if all(term in searchable for term in terms):
            rows.append(book)
    rows.sort(key=lambda b: (lists.folded(b["series"]), b["chapter"], lists.identity(b["target"])))
    return jsonify(ok=True, books=rows[offset:offset+50], total=len(rows))


@bp.get("/api/read-lists/<list_id>")
def detail(list_id):
    with lists.database(state.DATA_DIR) as db:
        doc = lists.read(db, list_id)
    targets = [row["target"] for row in doc["entries"]]
    scope = {(t["source"], t["comic_id"]) for t in targets} if all(targets) else None
    return jsonify(ok=True, list=view(doc, catalog(scope)))


def json_body():
    if request.content_length and request.content_length > lists.MAX_BYTES:
        raise lists.ListError("清单请求过大", 413)
    raw = request.stream.read(lists.MAX_BYTES + 1)
    if len(raw) > lists.MAX_BYTES:
        raise lists.ListError("清单请求过大", 413)
    if not request.is_json:
        raise lists.ListError("需要清单 JSON 对象")
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        raise lists.ListError("清单 JSON 无效") from None
    if not isinstance(value, dict):
        raise lists.ListError("需要清单 JSON 对象")
    return value


@bp.post("/api/read-lists")
def create():
    data = json_body()
    name = lists.name_of(data.get("name"))
    lib = lists.Catalog([])
    with lists.database(state.DATA_DIR, True) as db:
        doc, _ = lists.create(db, name, [], None, lib)
    return jsonify(ok=True, created=True, list=view(doc, lib)), 201


@bp.post("/api/read-lists/import")
def import_cbl():
    raw = request.stream.read(lists.MAX_BYTES + 1)
    name, specs, fingerprint = lists.parse_cbl(raw)
    lib = catalog()
    with lists.database(state.DATA_DIR, True) as db:
        doc, created = lists.create(db, name, specs, fingerprint, lib)
    return jsonify(ok=True, created=created, list=view(doc, lib)), 201 if created else 200


@bp.put("/api/read-lists/<list_id>")
def edit(list_id):
    data = json_body()
    lib = catalog()
    with lists.database(state.DATA_DIR, True) as db:
        doc = lists.edit(db, lists.read(db, list_id), data.get("revision"), data.get("name"),
                         data.get("entries"), lib)
    return jsonify(ok=True, list=view(doc, lib))


@bp.post("/api/read-lists/<list_id>/position")
def position(list_id):
    data = json_body()
    entry_id = data.get("entry_id")
    with lists.database(state.DATA_DIR) as db:
        snapshot = lists.read(db, list_id)
    row = next((r for r in snapshot["entries"] if r["id"] == entry_id), None)
    if row is None:
        raise lists.ListError("此册已从清单移除", 409)
    bound = row["target"]
    lib = catalog({(bound["source"], bound["comic_id"])} if bound else None)
    with lists.database(state.DATA_DIR, True) as db:
        lists.remember(db, lists.read(db, list_id), entry_id, data.get("target"), lib)
    return jsonify(ok=True)
