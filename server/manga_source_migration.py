"""Manually map read evidence from another work to a cached online manga catalog."""

import json
import re
import time
from collections import defaultdict
from pathlib import Path

from flask import Blueprint, jsonify

from engine.app_utils import InvalidProgressStore, read_progress_map, update_json
from engine.book_activity import ActivityError
from engine.manga.download_manager import _sort_chapters, is_extra_chapter
from engine.manga.manager import local_only_work
from engine.manga.position import history_label, history_page
from server import manga_api as manga
from server import manga_metadata, state
from server import reading_position as position

bp = Blueprint("manga_source_migration", __name__, url_prefix="/api/manga/source-migration")
for error in (position.PositionError, ActivityError):
    bp.register_error_handler(error, position.problem)
for error in (InvalidProgressStore, OSError):
    bp.register_error_handler(error, position.unavailable)
bp.after_request(position.private)


def target():
    body, work = position.payload()
    if (
        work["kind"] != "manga"
        or work["source"] == "local_cbz"
        or local_only_work(work["source"], work["key"])
    ):
        raise position.PositionError("请打开目标在线漫画的详情")
    return body, work


def pair(body, work):
    old = position.previous_work(body, work)
    if old["source"] == work["source"]:
        raise position.PositionError("请选择另一漫画来源的阅读记录")
    return old


@bp.post("/history")
def history():
    body, work = target()
    offset, limit, query = position.paging(body)
    records = read_progress_map(position.store_path(work))
    items = []
    for (source, key), saved in manga._manga_identity_index(records).items():
        if source == work["source"]:
            continue
        try:
            previous = position.work_of({"kind": "manga", "source": source, "key": key})
        except (position.PositionError, ActivityError):
            continue
        record = manga._merge_identity_values(saved)
        row = position.display(previous, record)
        if not row and (record.get("read_chapter_ids") or record.get("read_chapters")):
            row = {
                "work": previous,
                "title": record.get("title") or key,
                "chapter": "仅有已读记录",
                "position": "",
                "updated_at": None,
            }
        if row and any(query in str(v).casefold() for v in (source, key, row["title"], row["chapter"])):
            items.append(row)
    items.sort(key=lambda r: (-(r["updated_at"] or 0), r["work"]["source"], r["work"]["key"]))
    rows, total, following = position.page(items, offset, limit)
    return jsonify(ok=True, items=rows, total=total, next_offset=following)


def online_catalog(work, transport):
    source, key = work["source"], work["key"]
    # Match the online detail's transport and its newer checked generation. IDs from
    # two CopyManga transports must never be spliced into a single target catalog.
    path = Path(state.MANGA_CACHE_DIR, transport, key, "_info_full.json")
    try:
        with path.open(encoding="utf-8") as stream:
            envelope = json.load(stream)
        detail = envelope["data"]
        timestamp = float(envelope.get("ts") or 0)
        if not isinstance(detail, dict):
            raise TypeError
        if any(
            detail.get(k) and state._norm_comic_id(source, str(detail[k])) != key for k in ("comic_id", "id")
        ):
            raise ValueError
        if detail.get("source") and state.manga_identity_source(detail["source"]) != source:
            raise ValueError
    except FileNotFoundError:
        detail, timestamp = {}, 0
    except (ValueError, TypeError, KeyError):
        raise position.PositionError("目标目录或作品标识无法核对，请重新打开在线详情", 409) from None
    catalog = state._manga_newer_checked_catalog(source, key, timestamp) or detail
    chapters = []
    seen = set()
    for group in ("volumes", "chapters"):
        rows = catalog.get(group, [])
        if not isinstance(rows, list) or not all(
            isinstance(r, dict) and isinstance(r.get("name"), str) for r in rows
        ):
            raise position.PositionError("缓存目录不完整，请重新读取在线详情", 409)
        for row in _sort_chapters(rows):
            ident = row.get("id")
            if not isinstance(ident, str) or not ident or ident in seen:
                raise position.PositionError("目标目录含缺失或重复的话标识，请重新核对目录", 409)
            seen.add(ident)
            chapters.append(
                {
                    "id": ident,
                    "name": row["name"],
                    "index": len(chapters) + 1,
                    "group": row.get("group") or "",
                }
            )
    if not chapters:
        raise position.PositionError("没有缓存的目标在线目录，请先打开在线完整目录", 409)
    return detail.get("title") or manga_metadata.source_fields(source, key).get("title") or key, chapters


def ordinal(name):
    text = state._manga_chapter_name_key(name).translate(manga._READ_VARIANTS)
    # Preserve ranges, fractional installments and volume vs episode. A number
    # buried in a title, year or subtitle is not an episode identity.
    for pattern in (manga._READ_SUFFIX, manga._READ_PREFIX):
        match = pattern.match(text)
        if not match:
            continue
        tail = text[match.end() :]
        if tail and tail[0] not in " :·-—(【[" and not text.startswith("第"):
            continue
        if (
            manga._READ_SUFFIX.search(tail)
            or manga._READ_PREFIX.search(tail)
            or re.match(r"^\s*[-–—~至到]\s*\d", tail)
        ):
            return None
        return manga._label_key(match.group())
    return manga._label_key(text) if manga._READ_PLAIN.fullmatch(text) else None


def migration_number(chapter, source):
    if is_extra_chapter(chapter):
        return None
    name = state._manga_chapter_name_key(chapter["name"])
    # MangaDex formats its structured chapter number and title as "3: 河口".
    if source == "mangadex":
        number, sep, title = name.partition(": ")
        if sep and title and manga._READ_PLAIN.fullmatch(number):
            return manga._label_key(number)
    return ordinal(name)


def old_entries(work, record):
    entries = {}

    def add(ident, label, *, read=False, cursor=False):
        ident, label = str(ident or ""), str(label or "").strip()
        if not ident and not label:
            return
        token = "id:" + ident if ident else "label:" + state._manga_chapter_name_key(label)
        row = entries.setdefault(
            token, {"old_id": token, "id": ident, "name": label, "read": False, "cursor": False}
        )
        if label:
            row["name"] = label
        row["read"] |= read
        row["cursor"] |= cursor

    for ident in record.get("read_chapter_ids") or []:
        add(ident, "", read=True)
    for row in record.get("read_chapters") or []:
        add(row.get("id"), row.get("label"), read=True)
    add(
        record.get("chapter_id"),
        record.get("chapter_label") or history_label(record.get("pos")),
        read=not record.get("position_claimed"),
        cursor=True,
    )
    if (
        not any(row["cursor"] for row in entries.values())
        and type(record.get("idx")) is int
        and record["idx"] >= 0
    ):
        token = f"index:{record['idx']}"
        entries[token] = {
            "old_id": token,
            "id": "",
            "name": f"原目录第 {record['idx'] + 1} 项（只有序号）",
            "read": False,
            "cursor": True,
        }
    if any(not e["name"] for e in entries.values()):
        rows = state._manga_cached_chapters(
            work["source"], work["key"], fresh=True
        ) or state._manga_local_history_catalog(work["source"], work["key"])
        labels = defaultdict(set)
        for chapter in rows:
            if chapter.get("name"):
                labels[str(chapter["id"])].add(chapter["name"])
        for e in entries.values():
            names = labels[e["id"]]
            if not e["name"] and len(names) == 1:
                e["name"] = next(iter(names))
    return entries


def migration_record(store, work):
    # A partially readable read set cannot be replaced by a smaller union.
    for _, raw in manga._manga_identity_rows(store, work["source"], work["key"]):
        ids = raw.get("read_chapter_ids")
        rows = raw.get("read_chapters")
        if ids is not None and (not isinstance(ids, list) or not all(type(cid) in (str, int) for cid in ids)):
            raise InvalidProgressStore()
        if rows is not None and (
            not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows)
        ):
            raise InvalidProgressStore()
    return position.saved_record(store, work)


class Comparison:
    def __init__(self, store, work, old_work, transport):
        self.record = migration_record(store, old_work)
        self.current = migration_record(store, work)
        self.entries = old_entries(old_work, self.record)
        if not self.entries:
            raise position.PositionError("原作没有可逐话核对的记录", 409)
        self.title, chapters = online_catalog(work, transport)
        self.by_id = {c["id"]: c for c in chapters}
        self.names, self.numbers = defaultdict(list), defaultdict(list)
        for c in chapters:
            self.names[state._manga_chapter_name_key(c["name"])].append(c)
            number = migration_number(c, work["source"])
            if number:
                self.numbers[number].append(c)
        self.old_source = old_work["source"]
        self.work, self.transport = work, transport
        self.page = history_page(self.record.get("pos"))
        self.revision = position.digest(
            [work, transport, old_work, self.record, self.current, self.title, chapters, self.entries]
        )

    def candidates(self, row):
        if row["old_id"].startswith("index:"):
            return []
        name = state._manga_chapter_name_key(row["name"])
        exact = self.names.get(name, []) if name else []
        numbers = self.numbers.get(migration_number(row, self.old_source), [])
        return [(c, "exact") for c in exact] + [
            (c, "number") for c in numbers if state._manga_chapter_name_key(c["name"]) != name
        ]

    def can_keep_page(self, chapter):
        if self.page <= 1:
            return self.page == 1
        cid = chapter["id"]
        if not state._SAFE_SEG_RE.fullmatch(cid) or ".." in cid:
            return False
        count = state._known_chapter_pages(self.transport, self.work["key"], cid)
        if count is not None:
            return self.page <= count
        return bool(
            state._manga_local_page_dir(
                self.transport, self.work["key"], cid, self.page - 1, downloaded_only=True
            )
        )

    def selection(self, choice, flag):
        if not isinstance(choice, dict) or not all(
            isinstance(choice.get(k), str) for k in ("old_id", "chapter_id")
        ):
            raise position.PositionError("请选择原话及其目标话")
        row = self.entries.get(choice["old_id"])
        chapter = self.by_id.get(choice["chapter_id"])
        if not row or not row[flag] or not chapter or not any(c == chapter for c, _ in self.candidates(row)):
            raise position.PositionError("所选话不属于本次可核对的候选")
        return chapter


@bp.post("/preview")
def preview():
    body, work = target()
    old = pair(body, work)
    offset, limit, query = position.paging(body)
    comparison = Comparison(read_progress_map(position.store_path(work)), work, old, body["work"]["source"])
    rows = [
        r for r in comparison.entries.values() if query in r["name"].casefold() or query in r["id"].casefold()
    ]
    rows, total, following = position.page(rows, offset, limit)
    items = [
        {
            **r,
            "candidates": [
                {**c, "match": reason, "can_keep_page": bool(r["cursor"] and comparison.can_keep_page(c))}
                for c, reason in comparison.candidates(r)
            ],
        }
        for r in rows
    ]
    return jsonify(
        ok=True,
        work=work,
        title=comparison.title,
        previous=old,
        old_title=comparison.record.get("title") or old["key"],
        old=position.display(old, comparison.record),
        current=position.display(work, comparison.current),
        revision=comparison.revision,
        items=items,
        total=total,
        next_offset=following,
    )


@bp.post("/apply")
def apply():
    body, work = target()
    old = pair(body, work)
    selected, cursor = body.get("selected"), body.get("cursor")
    if not isinstance(selected, list) or (not selected and cursor is None):
        raise position.PositionError("请至少选择一项已读记录或续读位置")
    transport = body["work"]["source"]

    def merge(store):
        comp = Comparison(store, work, old, transport)
        if comp.revision != body.get("revision"):
            raise position.PositionError("目录或阅读记录已变化，请重新预览", 409)
        saved = manga._merge_identity_values(
            manga._manga_identity_rows(store, work["source"], work["key"]), retain_current_read=True
        )
        ids = set(saved.get("read_chapter_ids") or [])
        labels = {manga._read_record_key(r): r for r in saved.get("read_chapters") or []}
        mappings = {}
        for choice in selected:
            chapter = comp.selection(choice, "read")
            if choice["old_id"] in mappings:
                raise position.PositionError("同一原话只能选择一次")
            mappings[choice["old_id"]] = chapter["id"]
            ids.add(chapter["id"])
            labels["id", chapter["id"]] = {"id": chapter["id"], "label": chapter["name"], "confirmed_id": True}
        if cursor is not None:
            chapter = comp.selection(cursor, "cursor")
            if mappings.setdefault(cursor["old_id"], chapter["id"]) != chapter["id"]:
                raise position.PositionError("同一原话的已读和续读目标须一致")
            mode = cursor.get("position")
            if mode not in ("start", "previous"):
                raise position.PositionError("请选择目标章首或旧页码")
            if mode == "previous" and not comp.can_keep_page(chapter):
                raise position.PositionError("目标页无法核对，请重新预览并选择章首", 409)
            pg = comp.page if mode == "previous" else 1
            saved.update(
                idx=chapter["index"] - 1,
                chapter_id=chapter["id"],
                chapter_label=chapter["name"],
                pos=f"{chapter['name']} P{pg}",
                position_claimed=True,
                ts=time.time(),
            )
        if len(set(mappings.values())) != len(mappings):
            raise position.PositionError("多条原话不能同时迁入同一目标话")
        saved.update(
            read_chapter_ids=sorted(ids),
            read_chapters=list(labels.values()),
            title=saved.get("title") or comp.title,
        )
        return manga._store_canonical_identity(store, transport, work["key"], saved)

    update_json(position.store_path(work), merge, {}, require_mapping=True)
    return jsonify(ok=True, selected_count=len(selected), cursor_updated=cursor is not None)
