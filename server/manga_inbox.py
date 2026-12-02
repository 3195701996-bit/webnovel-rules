"""Per-subscription chapter changes. A first successful check establishes the baseline."""
from datetime import datetime, timedelta
from statistics import median

import hashlib
import json
import shutil
import uuid
from collections import OrderedDict
from threading import Lock
from pathlib import Path

from engine.app_utils import atomic_write
from engine.manga.download_manager import is_extra_chapter

KINDS = ("main", "extra", "gap", "repair", "review", "failed")


# Limit both the number of works and the number of retained chapter notices.
# Entries are read-only and keyed by subscription, history and local media revisions.
_projection_lock = Lock()
_projections = OrderedDict()
_projection_weight = 0
_MAX_WEIGHT = 16_384


def file_revision(path):
    try:
        st = Path(path).stat()
        return st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns
    except FileNotFoundError:
        return None


def cached_notices(path, revision, build):
    global _projection_weight
    with _projection_lock:
        entry = _projections.get(path)
        if entry is not None and entry[0] == revision:
            _projections.move_to_end(path)
            return entry[1]
    result = tuple(build())
    if len(result) >= _MAX_WEIGHT:
        return result
    with _projection_lock:
        old = _projections.pop(path, None)
        if old is not None:
            _projection_weight -= len(old[1]) + 1
        _projections[path] = revision, result
        _projection_weight += len(result) + 1
        while _projection_weight > _MAX_WEIGHT or len(_projections) > 2048:
            _, (_, removed) = _projections.popitem(last=False)
            _projection_weight -= len(removed) + 1
    return result


def snapshot_path(favorites_file, source, comic_id, subscription):
    identity = json.dumps([source, comic_id, subscription], ensure_ascii=False).encode()
    return Path(favorites_file).parent / "_subscriptions" / (hashlib.sha256(identity).hexdigest() + ".json")


def load_snapshot(path, subscription):
    if not subscription:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return validate_snapshot(data, subscription)


def validate_snapshot(data, subscription):
    if not isinstance(data, dict) or not isinstance(data.get("chapters"), list) or not isinstance(data.get("added"), dict):
        raise ValueError("追更目录记录无法读取")
    if any(not isinstance(row, dict) or not isinstance(row.get("id"), str) or
           not isinstance(row.get("name"), str) or not isinstance(row.get("group", ""), str) for row in data["chapters"]):
        raise ValueError("追更章节记录无法读取")
    if any(not isinstance(event, list) or len(event) != 2 or
           event[0] not in ("new", "review") or not isinstance(event[1], (int, float))
           for event in data["added"].values()):
        raise ValueError("追更时间记录无法读取")
    retired = data.get("retired", {})
    if not isinstance(retired, dict) or any(not isinstance(name, str) for name in retired.values()):
        raise ValueError("历史章节记录无法读取")
    slots = data.get("release_slots", {})
    if not isinstance(slots, dict) or any(not isinstance(cid, str) for cid in slots.values()):
        raise ValueError("译本章节记录无法读取")
    return data if data.get("subscription") == subscription else {}


def notification_ids(snapshot, epoch):
    if not epoch or snapshot.get("notification_epoch") != epoch:
        return set()
    ids = snapshot.get("notification_ids")
    return {v for v in ids if isinstance(v, str)} if isinstance(ids, list) else set()


def save_snapshot(path, subscription, chapters, checked_at, name_key, *, notification_epoch=None,
                  release_revision="", allow_empty=False):
    """Called under the favorites write lock, after rechecking subscription membership."""
    try:
        previous = load_snapshot(path, subscription)
    except ValueError:
        shutil.copyfile(path, path.with_suffix(".damaged-" + uuid.uuid4().hex + ".json"))
        previous = {}
    if previous.get("release_revision", "") != release_revision:
        previous = {}
    old_slots = dict(previous.get("release_slots", {}))
    current = {}
    conflicting_ids = set()
    for row in chapters:
        if not row.get("id"):
            continue
        cid = str(row["id"])
        chapter = {"id": cid, "name": row.get("name") or "", "group": row.get("group") or ""}
        if row.get("release_slot"):
            chapter["release_slot"] = row["release_slot"]
        existing = current.setdefault(cid, chapter)
        if (existing is not chapter and (name_key(existing["name"]) != name_key(chapter["name"])
                or existing["group"] != chapter["group"])):
            conflicting_ids.add(cid)
    if not current and not allow_empty:
        raise ValueError("来源目录为空，已保留上次检查结果")
    old = previous.get("chapters", [])
    old_ids = {row["id"] for row in old}
    old_names = {name_key(row["name"]) for row in old if row.get("name")}
    # A source can temporarily omit a group without removing the work itself.
    retired = dict(previous.get("retired", {}))
    retired.update({row["id"]: row["name"] for row in old if row["id"] not in current})
    old_ids.update(retired)
    old_names.update(name_key(name) for name in retired.values() if name)
    added = dict(previous.get("added", {}))
    title_count = {}
    for row in current.values():
        key = name_key(row["name"])
        title_count[key] = title_count.get(key, 0) + 1
    epoch = notification_epoch or previous.get("notification_epoch")
    eligible = notification_ids(previous, epoch)
    if previous:
        for key, row in current.items():
            if key in conflicting_ids and key in added:
                added[key] = ["review", added[key][1]]
            slot = row.get("release_slot")
            if slot and slot in old_slots:
                former = old_slots[slot]
                if former != key and former in added:
                    added[key] = added.pop(former)
                    if former in eligible:
                        eligible.remove(former)
                        eligible.add(key)
                continue
            if key in old_ids:
                continue
            # Two source IDs with the same title require a reader's review.
            name = name_key(row["name"])
            ambiguous = key in conflicting_ids or (not slot and name and (name in old_names or title_count[name] > 1))
            kind = "review" if ambiguous else "new"
            added[key] = [kind, checked_at]
            if notification_epoch and kind == "new":
                eligible.add(key)
    retired = {key: name for key, name in retired.items() if key not in current}
    path.parent.mkdir(parents=True, exist_ok=True)
    snapshot = {"subscription": subscription, "chapters": list(current.values()), "added": added, "retired": retired}
    if release_revision:
        snapshot["release_revision"] = release_revision
    if allow_empty:
        old_slots.update({row["release_slot"]: row["id"] for row in current.values() if row.get("release_slot")})
        snapshot["release_slots"] = old_slots
    if epoch and eligible:
        snapshot.update(notification_epoch=epoch, notification_ids=sorted(eligible),
                        notification_revision=uuid.uuid4().hex)
    atomic_write(str(path), snapshot)
    return snapshot


def estimated_next_date(snapshot):
    """Estimate a cadence only after three distinct days with confirmed new main chapters."""
    events = snapshot.get("added", {})
    days = sorted({datetime.fromtimestamp(events[row["id"]][1]).date()
                   for row in snapshot["chapters"] if row["id"] in events
                   and events[row["id"]][0] == "new" and not is_extra_chapter(row)})
    if len(days) < 3:
        return ""
    recent = days[-6:]
    interval = median((later - earlier).days for earlier, later in zip(recent, recent[1:]))
    return (recent[-1] + timedelta(days=round(interval))).isoformat()


def chapter_notices(snapshot, history, read_ids, partial_ids):
    chapters = snapshot.get("chapters", [])
    added = snapshot.get("added", {})
    # Older history may only record a single resume position. It cannot establish
    # which earlier chapters were genuinely read before per-chapter tracking.
    tracked = bool(history.get("read_chapter_ids") or history.get("read_chapters"))
    last_read = max((i for i, row in enumerate(chapters) if row["id"] in read_ids), default=-1) if tracked else -1
    exact = set(history.get("read_chapter_ids") or ())
    exact.update(str(r.get("id") or "") for r in history.get("read_chapters", []) if isinstance(r, dict))
    if not history.get("position_claimed"):
        exact.add(str(history.get("chapter_id") or ""))
    for index, row in enumerate(chapters):
        cid = row["id"]
        if cid in partial_ids:
            yield "repair", row, index, 0
        event = added.get(cid)
        if event and event[0] == "review":
            if cid not in exact:
                yield "review", row, index, event[1]
            continue
        if cid in read_ids:
            continue
        if event:
            kind = "extra" if is_extra_chapter(row) else "main"
            yield kind, row, index, event[1]
        elif index < last_read:
            yield "gap", row, index, 0
