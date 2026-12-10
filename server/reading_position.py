"""Explicitly copy a saved cursor between editions, including out-of-library history."""

import hashlib
import json
import re
import time
from contextlib import contextmanager, nullcontext
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, jsonify, request

from engine import novel_locations, txt_catalog
from engine.app_utils import (
    InvalidProgressStore,
    book_key_of,
    cache_key_of,
    chapter_cache_valid,
    file_fingerprint,
    read_progress_map,
    update_json,
)
from engine.book_activity import ActivityError
from engine.epub_editions import reimported_chapter
from engine.manga.download_manager import _sort_chapters
from engine.manga.local_cbz import split_chapters
from engine.manga.position import history_label, history_page
from engine.novel_annotations import edition_id
from engine.search_service import toc_cache_key
from engine.source_mgr import withdrawn_novel_edition
from server import book_activity, manga_api, novel_api, state

bp = Blueprint("reading_position", __name__, url_prefix="/api/reading-position")


class PositionError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


@bp.errorhandler(PositionError)
@bp.errorhandler(ActivityError)
def problem(exc):
    return jsonify(ok=False, error=str(exc)), exc.status


@bp.errorhandler(InvalidProgressStore)
@bp.errorhandler(OSError)
def unavailable(_exc):
    return jsonify(ok=False, error="无法核对本地阅读记录，请检查书库后重试"), 503


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    return response


def work_of(value):
    if not isinstance(value, dict):
        raise PositionError("请选择作品")
    work = book_activity.identity(
        value.get("kind"), value.get("key"), value.get("source", "")
    )
    if (
        work["key"].startswith(".")
        or work["source"].startswith(".")
        or ":" in work["source"]
    ):
        raise PositionError("作品标识无效")
    return work


def payload():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise PositionError("需要提供作品与操作参数")
    return body, work_of(body.get("work"))


def previous_work(body, work):
    old = work_of(body.get("previous"))
    if old == work or old["kind"] != work["kind"]:
        raise PositionError("请选择同一阅读类型的另一份旧记录")
    return old


def store_path(work):
    path = (
        novel_api.BOOK_PROGRESS_FILE
        if work["kind"] == "novel"
        else manga_api.MANGA_HISTORY_FILE
    )
    if Path(path).is_symlink():
        raise InvalidProgressStore()
    return path


def saved_record(store, work):
    if work["kind"] == "novel":
        record = store.get(work["key"])
        if record is not None and not isinstance(record, dict):
            raise InvalidProgressStore()
        return record or {}
    aliases = state.manga_source_aliases(work["source"])
    for key, row in store.items():
        src, sep, cid = key.partition(":")
        if (
            sep
            and src in aliases
            and state._norm_comic_id(src, cid) == work["key"]
            and not isinstance(row, dict)
        ):
            raise InvalidProgressStore()
    return manga_api._manga_identity_record(store, work["source"], work["key"]) or {}


def value_at(record, kind):
    if kind == "novel":
        value = record.get("pct")
        return value if type(value) is int and 0 <= value <= 100 else None
    return history_page(record.get("pos")) or None


def display(work, row):
    if not row:
        return None
    kind = work["kind"]
    if kind == "manga":
        chapter = row.get("chapter_label") or history_label(row.get("pos"))
        title = row.get("title")
    else:
        chapter = row.get("name")
        title = row.get("book_title")
    idx = row.get("idx", row.get("index"))
    if not chapter and type(idx) is int and idx >= (1 if kind == "novel" else 0):
        chapter = f"原目录第 {idx if kind == 'novel' else idx + 1} 项"
    if not chapter:
        return None
    value = value_at(row, kind)
    position = (
        "" if value is None else f"第 {value} 页" if kind == "manga" else f"{value}%"
    )
    at = row.get("ts")
    return {
        "work": work,
        "title": title if isinstance(title, str) and title.strip() else work["key"],
        "chapter": str(chapter),
        "position": position,
        "updated_at": at
        if type(at) in (float, int) and 0 < at < 253402214400
        else None,
    }


@lru_cache(maxsize=1024)
def legacy_book_title(path, fingerprint):
    # Cache just the title. The shared book-state cache also serves the reader's full TOC.
    snapshot = state.load_book_state(str(path))
    book = snapshot.get("book") if isinstance(snapshot, dict) else None
    title = book.get("name") if isinstance(book, dict) else None
    return title if isinstance(title, str) else ""


def old_title(work):
    key = work["key"]
    directory = Path(novel_api.BOOKS_DIR) / key
    if not directory.is_dir():
        trash = Path(novel_api.DATA_DIR) / "trash"
        if trash.is_symlink() or not trash.is_dir():
            return ""
        # A removed book is named <key>_<ISO timestamp with hyphens>. Never match a key prefix.
        if "position_trash_titles" not in request.environ:
            latest = {}
            for entry in trash.iterdir():
                book, sep, date = entry.name.rpartition("_")
                if not sep or not re.fullmatch(
                    r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}-[0-9]{2}-[0-9]{2}", date
                ):
                    continue
                if (
                    not entry.is_symlink()
                    and entry.is_dir()
                    and (book not in latest or entry.name > latest[book].name)
                ):
                    latest[book] = entry
            request.environ["position_trash_titles"] = latest
        directory = request.environ["position_trash_titles"].get(key)
    if not directory or directory.is_symlink():
        return ""
    path = directory / "_state.json"
    if path.is_symlink():
        return ""
    try:
        return legacy_book_title(path, file_fingerprint(path.stat()))
    except FileNotFoundError:
        return ""


def display_with_title(work, row):
    out = display(work, row)
    if out and work["kind"] == "novel" and not row.get("book_title"):
        out["title"] = old_title(work) or out["title"]
    return out


def paging(body):
    offset, limit, query = (
        body.get("offset", 0),
        body.get("limit", 40),
        body.get("query", ""),
    )
    if (
        type(offset) is not int
        or offset < 0
        or type(limit) is not int
        or not 1 <= limit <= 100
        or not isinstance(query, str)
        or len(query) > 256
    ):
        raise PositionError("查询或页码无效")
    return offset, limit, query.strip().casefold()


def page(rows, offset, limit):
    return (
        rows[offset : offset + limit],
        len(rows),
        offset + limit if offset + limit < len(rows) else None,
    )


@bp.post("/history")
def history():
    body, work = payload()
    offset, limit, query = paging(body)
    store = read_progress_map(store_path(work))
    if work["kind"] == "novel":
        records = (
            ({"kind": "novel", "source": "", "key": k}, v) for k, v in store.items()
        )
    else:
        records = (
            (
                {"kind": "manga", "source": s, "key": k},
                manga_api._merge_identity_values(v),
            )
            for (s, k), v in manga_api._manga_identity_index(store).items()
        )
    rows = []
    for other, record in records:
        if other == work or not isinstance(record, dict):
            continue
        try:
            other = work_of(other)
        except (PositionError, ActivityError):
            continue
        row = display_with_title(other, record)
        if not row:
            continue
        if not query or any(
            query in s.casefold()
            for s in (row["title"], row["chapter"], other["key"], other["source"])
        ):
            rows.append(row)
    rows.sort(
        key=lambda row: (
            -(row["updated_at"] or 0),
            row["work"]["source"],
            row["work"]["key"],
        )
    )
    items, total, following = page(rows, offset, limit)
    return jsonify(ok=True, items=items, total=total, next_offset=following)


def novel_catalog(work):
    key = work["key"]
    directory = Path(novel_api.BOOKS_DIR) / key
    path = directory / "_state.json"
    if directory.is_symlink() or path.is_symlink():
        raise PositionError("无法核对本地目录", 409)
    snapshot = state.load_book_state(str(path))
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("chapters"), list):
        raise PositionError("找不到当前小说的本地目录", 404)
    if not isinstance(snapshot.get("book"), dict):
        raise PositionError("当前小说的版本资料不完整", 409)
    chapters = snapshot["chapters"]
    urls = novel_locations.chapter_urls(chapters)
    ambiguous = novel_locations.ambiguous_cache_keys(urls)
    rows = []
    for n, (entry, url) in enumerate(zip(chapters, urls), 1):
        if not url or cache_key_of(url) in ambiguous:
            continue
        body = directory / (cache_key_of(url) + ".cache")
        if body.is_symlink() or not chapter_cache_valid(body):
            continue
        rows.append(
            (
                url,
                novel_locations.chapter_name(entry, n),
                n,
                None,
                file_fingerprint(body.stat()),
            )
        )
    return (
        edition_id(key, snapshot),
        (snapshot.get("book") or {}).get("name") or key,
        rows,
    )


def manga_catalog(work):
    key, source = work["key"], work["source"]
    bases = state._manga_media_bases(source, key)
    try:
        manifests = state._manga_book_manifests(bases, strict=True)
    except ValueError as exc:
        raise PositionError("当前漫画的本地目录无法核对", 409) from exc
    if not manifests:
        raise PositionError("找不到当前漫画的本地目录", 404)
    known = state._manga_local_chapter_rows(manifests)
    complete = set(state._scan_downloaded_chapters(source, key))
    rows = [r for cid, r in known.items() if cid in complete]
    vols, episodes = split_chapters(rows)
    ordered = (
        vols + episodes
        if source == "local_cbz"
        else _sort_chapters(vols) + _sort_chapters(episodes)
    )
    title = next(
        (
            m["title"]
            for m in manifests.values()
            if isinstance(m.get("title"), str) and m["title"]
        ),
        key,
    )
    return (
        state._manga_download_scan_fingerprint(source, key),
        title,
        [
            (r["id"], r["name"], i, r.get("download_page_count"), None)
            for i, r in enumerate(ordered, 1)
        ],
    )


def source_catalog_key(work, reference):
    if "catalog" not in reference:
        return None
    remote = reference["catalog"]
    if work["kind"] != "novel" or not isinstance(remote, dict):
        raise PositionError("换源需要小说来源目录")
    uid, url = remote.get("source_uid"), remote.get("book_url")
    if (not isinstance(uid, str) or not isinstance(url, str) or not 0 < len(url) <= 8192
            or not url.startswith(("https://", "http://"))
            or any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in url)
            or book_key_of(uid, url) != work["key"]):
        raise PositionError("所选书源与作品标识不一致")
    source = novel_api.get_by_uid(uid)
    if not source or not source.get("enabled", True) or withdrawn_novel_edition(uid, url):
        raise PositionError("当前书源或作品已不可用", 409)
    return toc_cache_key(source, url)


def catalog(work, lookup):
    if lookup is None:
        return novel_catalog(work) if work["kind"] == "novel" else manga_catalog(work)
    # The caller holds the TOC lock. This lookup never calls a source or downloads chapters.
    info = state._toc_cache.get(lookup)
    if (not isinstance(info, dict) or not isinstance(info.get("chapters"), list)
            or not info["chapters"] or type(info.get("ts")) not in (int, float)
            or not 0 <= time.time() - info["ts"] < state.TOC_CACHE_TTL):
        raise PositionError("来源目录已过期，请重新打开该来源的详情", 409)
    chapters = info["chapters"]
    urls = novel_locations.chapter_urls(chapters)
    duplicates = novel_locations.ambiguous_cache_keys(urls)
    rows = [
        (ident, novel_locations.chapter_name(ch, i), i, None, None)
        for i, (ch, ident) in enumerate(zip(chapters, urls), 1)
        if ident and cache_key_of(ident) not in duplicates
    ]
    return lookup, info.get("name") or work["key"], rows


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode()
    ).hexdigest()


def unpack_records(store, old_work, work):
    old = saved_record(store, old_work)
    if not display(old_work, old):
        raise PositionError("以前的阅读位置已不存在，请重新选择", 409)
    return old, saved_record(store, work)


def chapter_view(row, work, value):
    ident, name, index, count, _ = row
    possible = value is not None
    if possible and work["kind"] == "manga":
        if type(count) is int and count > 0:
            possible = value <= count
        else:
            possible = bool(
                state._manga_local_page_dir(
                    work["source"], work["key"], ident, value - 1, downloaded_only=True
                )
            )
    return {"id": ident, "name": name, "index": index, "can_keep_position": possible}


def suggested(old, kind, choices):
    url = old.get("chapter_url")
    if (
        kind == "novel"
        and isinstance(url, str)
        and url.startswith(("https://", "http://"))
    ):
        match = next((r for r in choices if r[0] == url), None)
        if match:
            return match
    label = (
        old.get("name")
        if kind == "novel"
        else old.get("chapter_label") or history_label(old.get("pos"))
    )
    if not isinstance(label, str) or not label.strip():
        return None
    normalize = (
        manga_api._label_key
        if kind == "manga"
        else lambda s: " ".join(s.split()).casefold()
    )
    needle = normalize(label)
    matches = [r for r in choices if normalize(r[1]) == needle]
    return matches[0] if len(matches) == 1 else None


@bp.post("/preview")
def preview():
    body, work = payload()
    old_work = previous_work(body, work)
    offset, limit, query = paging(body)
    old, current = unpack_records(read_progress_map(store_path(work)), old_work, work)
    lookup = source_catalog_key(work, body["work"])
    with state._toc_lock if lookup else nullcontext():
        data = catalog(work, lookup)
    kind = work["kind"]
    choices = data[2]
    value = value_at(old, kind)
    suggested_row = suggested(old, kind, choices)
    if kind == "novel" and lookup is None:
        related, address = reimported_chapter(
            Path(novel_api.BOOKS_DIR), old_work["key"], work["key"], old.get("chapter_url")
        )
        if related:
            suggested_row = next((row for row in choices if row[0] == address), None)
    suggestion = chapter_view(suggested_row, work, value) if suggested_row else None
    visible = [
        r
        for r in choices
        if not query or query in r[1].casefold() or query == str(r[2])
    ]
    visible, total, following = page(visible, offset, limit)
    chapters = [chapter_view(r, work, value) for r in visible]
    return jsonify(
        ok=True,
        old=display_with_title(old_work, old),
        current=display_with_title(work, current),
        revision=digest([work, old_work, digest(data), old, current]),
        suggestion=suggestion,
        chapters=chapters,
        total=total,
        next_offset=following,
    )


@contextmanager
def reserve(work):
    if work["kind"] == "novel":
        try:
            with txt_catalog.catalog_change(Path(novel_api.BOOKS_DIR) / work["key"]):
                yield
        except (FileNotFoundError, txt_catalog.CatalogConflict) as exc:
            raise PositionError("当前小说目录已变化，请重新预览", 409) from exc
    else:
        with manga_api._manga_dl.reserve_work_media_delete(
            manga_api._manga_dl_key(work["source"], work["key"])
        ) as acquired:
            if not acquired:
                raise PositionError("当前漫画有未结束的本地文件操作，请稍后重试", 409)
            yield


@bp.post("/apply")
def apply():
    body, work = payload()
    old_work = previous_work(body, work)
    mode = body.get("position")
    revision = body.get("revision")
    ident = body.get("chapter_id")
    if (
        mode not in ("start", "previous")
        or not isinstance(ident, str)
        or not ident
        or not isinstance(revision, str)
    ):
        raise PositionError("请明确选择目标章节和章内位置")
    lookup = source_catalog_key(work, body["work"])
    lock = state._toc_lock if lookup else reserve(work)
    with lock:
        data = catalog(work, lookup)
        stamp = digest(data)
        selected = next((row for row in data[2] if row[0] == ident), None)

        # The shelf index avoids rescanning every image while searching the TOC. Read the
        # selected replica again at confirmation in case files changed outside the app.
        pages = None
        if work["kind"] == "manga" and selected:
            bases = state._manga_media_bases(work["source"], work["key"])
            copies, _ = state._manga_download_copies(bases, chapter_id=ident)
            if ident not in copies:
                raise PositionError("所选章节的本地图片已变化，请刷新目录", 409)
            pages = copies[ident].page_count

        def save(store):
            old, current = unpack_records(store, old_work, work)
            if digest([work, old_work, stamp, old, current]) != revision:
                raise PositionError("阅读位置或作品目录已变化，请重新预览", 409)
            if selected is None:
                raise PositionError("所选章节不在当前可选目录")
            cid, name, index, _count, _ = selected
            value = value_at(old, work["kind"])
            if mode == "previous" and (
                value is None or (pages is not None and value > pages)
            ):
                raise PositionError("无法在该章使用原章内位置，请选择章首")
            if work["kind"] == "novel":
                store[work["key"]] = {
                    "idx": index,
                    "name": name,
                    "chapter_url": cid,
                    "pct": value if mode == "previous" else 0,
                    "book_title": data[1],
                    "ts": time.time(),
                }
            else:
                # The destination may already have a noncontiguous read set. Preserve it and
                # its last actual read before assigning a cursor the reader has not opened.
                existing = manga_api._merge_identity_values(
                    manga_api._manga_identity_rows(store, work["source"], work["key"]),
                    retain_current_read=True,
                )
                updated = dict(
                    existing,
                    idx=index - 1,
                    chapter_id=cid,
                    chapter_label=name,
                    pos=f"{name} P{value if mode == 'previous' else 1}",
                    position_claimed=True,
                    title=data[1],
                    ts=time.time(),
                )
                manga_api._store_canonical_identity(
                    store, work["source"], work["key"], updated
                )
            return store

        update_json(store_path(work), save, {}, require_mapping=True)
    return jsonify(ok=True, chapter_id=ident, name=selected[1], index=selected[2])
