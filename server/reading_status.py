"""A reader's explicit choice about a specific edition, independent of progress."""

import os
import time
from functools import lru_cache

from flask import Blueprint, jsonify, request

from engine.app_utils import InvalidProgressStore, read_progress_map, update_json
from server import manga_api, manga_metadata, novel_api, shelves, state

bp = Blueprint("reading_status", __name__)
STATES = ("reading", "paused", "dropped")


def path():
    return os.path.join(state.DATA_DIR, "reading_status.json")


def validate_record(ident, value):
    if (
        not isinstance(value, dict)
        or value.get("status") not in STATES
        or type(value.get("revision")) is not int
        or value["revision"] < 1
        or type(value.get("updated")) not in (int, float)
        or not 0 < value["updated"] <= 253402300799
    ):
        raise InvalidProgressStore()
    try:
        shelves._text(value.get("title"), 1024, "书名")
        if ident != shelves._entry(value)[0]:
            raise InvalidProgressStore()
    except shelves.ShelfError as exc:
        raise InvalidProgressStore() from exc


@bp.errorhandler(shelves.ShelfError)
def _invalid(exc):
    return jsonify(error=str(exc)), exc.status


@bp.errorhandler(InvalidProgressStore)
def _unreadable(_exc):
    return jsonify(error="阅读状态或历史记录无法读取，请检查备份"), 409


def _stamp(path):
    try:
        stat = os.stat(path)
        return stat.st_mtime_ns, stat.st_size, stat.st_ino
    except FileNotFoundError:
        return None


@lru_cache(maxsize=4096)
def _novel_title(folder, key, catalog_stamp, metadata_stamp):
    # Cache titles separately from the much smaller full-catalog cache. Filtering a
    # library of long novels must not reparse all of their TOCs on every keypress.
    if catalog_stamp:
        info = state.load_book_state(os.path.join(folder, "_state.json"))
        book = info.get("book") if isinstance(info, dict) else None
        if isinstance(book, dict) and isinstance(book.get("name"), str):
            return book["name"] or key
    return key


def _historical_rows(kind=None, target=None, excluded=()):
    """Derive the default only from actual progress; never manufacture read chapters."""
    if kind in (None, "novel"):
        progress = read_progress_map(novel_api.BOOK_PROGRESS_FILE)
        for key in [target["key"]] if target else progress:
            record = progress.get(key)
            if not isinstance(record, dict):
                continue
            idx = record.get("idx")
            if isinstance(idx, str) and idx.isascii() and idx.isdigit() and len(idx) < 12:
                idx = int(idx)
            if type(idx) is not int or idx < 1:
                continue
            ident, item = shelves._entry({"kind": "novel", "key": key})
            if ident in excluded:
                continue
            if target:
                yield ident, item
                return
            folder = os.path.join(state.BOOKS_DIR, key)
            title = _novel_title(
                folder,
                key,
                _stamp(os.path.join(folder, "_state.json")),
                _stamp(os.path.join(folder, "_metadata.json")),
            )
            yield (
                ident,
                dict(
                    item,
                    title=title,
                    updated=manga_api._safe_timestamp(record.get("ts")),
                ),
            )
    if kind in (None, "manga"):
        history = read_progress_map(manga_api.MANGA_HISTORY_FILE)
        if target:
            groups = [
                (
                    target["key"],
                    manga_api._manga_identity_rows(
                        history, target["source"], target["key"]
                    ),
                )
            ]
        else:
            groups = [
                (key, rows)
                for (_, key), rows in manga_api._manga_identity_index(history).items()
            ]
        for key, rows in groups:
            if not rows:
                continue
            stored_key, latest = max(
                rows, key=lambda row: manga_api._safe_timestamp(row[1].get("ts"))
            )
            source = latest.get("transport_source") or stored_key.split(":", 1)[0]
            ident, item = shelves._entry(
                {"kind": "manga", "source": source, "key": key}
            )
            if ident in excluded:
                continue
            yield (
                ident,
                dict(
                    item,
                    title=latest.get("title") or key,
                    updated=manga_api._safe_timestamp(latest.get("ts")),
                ),
            )


@bp.get("/api/reading-status")
def get_status():
    store = read_progress_map(path())
    if "kind" in request.args:
        ident, target = shelves._entry(
            {
                k: request.args[k]
                for k in ("kind", "key", "source", "url")
                if k in request.args
            }
        )
        if ident in store:
            validate_record(ident, store[ident])
            return jsonify(
                status=store[ident]["status"], revision=store[ident]["revision"]
            )
        started = next(_historical_rows(target["kind"], target), None) is not None
        return jsonify(status="reading" if started else "untracked", revision=0)

    wanted = request.args.get("status", "reading")
    if wanted not in STATES:
        raise shelves.ShelfError("阅读状态无效")
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        raise shelves.ShelfError("页码无效")
    rows = []
    for ident, value in store.items():
        validate_record(ident, value)
        if value["status"] == wanted:
            rows.append(value)
    if wanted == "reading":
        for ident, entry in _historical_rows(excluded=store):
            rows.append(dict(entry, status="reading", revision=0))
    overrides = manga_metadata.collection_values()
    for row in rows:
        if row["kind"] == "manga":
            manga_metadata.display_row(row["source"], row["key"], row, values=overrides(row["source"], row["key"]))
    query = request.args.get("q", "").strip().casefold()
    matches = sorted(
        (r for r in rows if query in r["title"].casefold()),
        key=lambda r: (-r["updated"], r["title"], r["key"]),
    )
    pages = max(1, (len(matches) + 39) // 40)
    page = min(page, pages)
    return jsonify(
        entries=[
            shelves._display_entry(row) for row in matches[(page - 1) * 40 : page * 40]
        ],
        total=len(matches),
        page=page,
        pages=pages,
    )


@bp.route("/api/reading-status", methods=["POST"])
def change_status():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or data.get("status") not in STATES:
        raise shelves.ShelfError("阅读状态无效")
    if type(data.get("revision")) is not int or data["revision"] < 0:
        raise shelves.ShelfError("阅读状态版本无效")
    ident, item = shelves._entry(data.get("item"))
    item["title"] = shelves._text(data["item"].get("title"), 1024, "书名")
    if item["kind"] == "manga":
        title, _ = manga_metadata.source_inputs(item["source"], item["key"], item["title"])
        item["title"] = title or item["key"]
    result = {}

    def change(store):
        previous = store.get(ident)
        if ident in store:
            validate_record(ident, previous)
        revision = previous["revision"] if previous else 0
        if revision != data["revision"]:
            raise shelves.ShelfError("阅读状态已变化，请刷新后重试", 409)
        if not previous or previous["status"] != data["status"]:
            store[ident] = dict(previous or {}, **item)
            store[ident].update(
                status=data["status"], updated=time.time(), revision=revision + 1
            )
        result.update(status=store[ident]["status"], revision=store[ident]["revision"])
        return store

    try:
        update_json(path(), change, {}, require_mapping=True)
    except OSError:
        raise shelves.ShelfError("保存阅读状态失败，请检查可用空间", 500)
    return jsonify(**result)
