"""Merge observed manga pages into portable reading history without starting the server."""
import json
import math
import os
import re
import threading
import unicodedata
from pathlib import Path

from engine.app_utils import InvalidProgressStore, update_json
from .download_manager import _CHAPTER_NUMERAL, chapter_number
from .identity import _norm_comic_id, manga_identity_source, manga_source_aliases
from .position import history_label


# Match complete ordinal labels only. A title such as "24话的店长" is not 第24话.
_READ_RANGE = rf"({_CHAPTER_NUMERAL})(?:\s*[-–—~至到]\s*({_CHAPTER_NUMERAL}))?"
_READ_SUFFIX = re.compile(rf"(?:第\s*)?{_READ_RANGE}\s*(话数|话|章|回|集|卷)")
_READ_PREFIX = re.compile(rf"(vol(?:ume)?|卷|ch(?:apter)?|episode)\.?\s*{_READ_RANGE}")
_READ_PLAIN = re.compile(r"([0-9]+(?:\.[0-9]+)?)")
_READ_VARIANTS = str.maketrans({"話": "话", "巻": "卷", "數": "数"})


def _ordinal_token(token):
    if token[0].isdecimal():
        whole, _, fraction = token.partition(".")
        # A dotted suffix may number installments (3.10 and 3.1 are separate IDs).
        return (whole.lstrip("0") or "0") + ("." + fraction if fraction else "")
    number = chapter_number(token) if len(token) <= 9 else math.inf
    return str(int(number)) if math.isfinite(number) else token


def _normalized_label(label):
    text = " ".join(unicodedata.normalize("NFKC", str(label or "")).split()).casefold()
    return text.translate(_READ_VARIANTS)


def _label_key(label):
    """Legacy identity preserving ranges, volume type, and any subtitle."""
    text = _normalized_label(label)
    if not text:
        return ""
    suffix = _READ_SUFFIX.fullmatch(text)
    if suffix:
        start, end, unit = suffix.groups()
    else:
        prefix = _READ_PREFIX.fullmatch(text)
        if prefix:
            unit, start, end = prefix.groups()
        elif _READ_PLAIN.fullmatch(text):
            unit, start, end = "话", text, None
        else:
            return "title:" + text
    kind = "volume" if unit in ("卷", "vol", "volume") else "episode"
    bounds = _ordinal_token(start)
    if end:
        bounds += "-" + _ordinal_token(end)
    return kind + ":" + bounds


def chapter_ordinal(name, *, mangadex_title=False):
    """Identify a chapter number for a reviewed cross-source match."""
    text = _normalized_label(name)
    if mangadex_title:
        number, sep, title = text.partition(": ")
        if sep and title and _READ_PLAIN.fullmatch(number):
            return _label_key(number)
    # Preserve ranges, fractional installments and volume vs episode. A number
    # buried in a title, year or subtitle is not an episode identity.
    for pattern in (_READ_SUFFIX, _READ_PREFIX):
        match = pattern.match(text)
        if not match:
            continue
        tail = text[match.end() :]
        if tail and tail[0] not in " :·-—(【[" and not text.startswith("第"):
            continue
        if (
            _READ_SUFFIX.search(tail)
            or _READ_PREFIX.search(tail)
            or re.match(r"^\s*[-–—~至到]\s*\d", tail)
        ):
            return None
        return _label_key(match.group())
    return _label_key(text) if _READ_PLAIN.fullmatch(text) else None


def _read_record_key(record):
    chapter_id = str(record.get("id") or "")
    return ("id", chapter_id) if chapter_id else ("label", _label_key(record.get("label")))


def _manga_identity_rows(mapping, source, comic_id):
    """Return stored rows whose legacy IDs resolve to the requested identity.

    Older builds persisted JM-prefixed IDs before `_norm_comic_id` became the
    single write path. Read/delete/update paths must still find those rows after
    an upgrade; scan only the small identity maps, never media directories.
    """
    if not isinstance(mapping, dict):
        return []
    source = str(source or "")
    identity_source = manga_identity_source(source)
    wanted = _norm_comic_id(source, comic_id)
    rows = []
    for key, value in mapping.items():
        if not isinstance(key, str) or ":" not in key:
            continue
        row_source, row_id = key.split(":", 1)
        if row_source not in manga_source_aliases(identity_source):
            continue
        try:
            matches = _norm_comic_id(row_source, row_id) == wanted
        except Exception:
            matches = row_id == str(comic_id)
        if matches and isinstance(value, dict):
            rows.append((key, value))
    return rows


def _manga_identity_index(mapping):
    """Group a whole shelf once, retaining the legacy-key merge order."""
    index = {}
    for key, value in mapping.items():
        if ":" not in key or not isinstance(value, dict):
            continue
        source, raw_id = key.split(":", 1)
        identity = (manga_identity_source(source), _norm_comic_id(source, raw_id))
        index.setdefault(identity, []).append((key, value))
    return index


def _safe_timestamp(value):
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _merge_identity_values(rows, *, retain_current_read=False):
    """Merge aliases without dropping read identities or newer scalar fields."""
    merged = {}
    read_ids = []
    read_ids_seen = set()
    read_rows = {}
    if len(rows) > 1:
        rows = sorted(rows, key=lambda pair: _safe_timestamp(pair[1].get("ts")))
    for i, (_, value) in enumerate(rows):
        if "idx" in value:
            # Cursor fields must describe the same read, even across transport aliases.
            for field in ("chapter_id", "chapter_label", "pos", "position_claimed"):
                merged.pop(field, None)
        merged.update(value)
        stored_ids = value.get("read_chapter_ids") or []
        if not isinstance(stored_ids, (list, tuple, set)):
            stored_ids = []
        for chapter_id in stored_ids:
            chapter_id = str(chapter_id or "")
            if chapter_id and chapter_id not in read_ids_seen:
                read_ids_seen.add(chapter_id)
                read_ids.append(chapter_id)
        stored_rows = value.get("read_chapters") or []
        if not isinstance(stored_rows, list):
            stored_rows = []
        if (retain_current_read or i < len(rows) - 1) and "idx" in value and not value.get("position_claimed"):
            # Pre-tracking versions kept only this cursor. Preserve it before
            # a new read or a newer alias replaces it, without inventing earlier reads.
            cursor_id = str(value.get("chapter_id") or "")
            cursor_label = value.get("chapter_label") or history_label(value.get("pos"))
            if cursor_id or cursor_label:
                stored_rows = [*stored_rows, {"id": cursor_id, "label": cursor_label}]
            if cursor_id and cursor_id not in read_ids_seen:
                read_ids_seen.add(cursor_id)
                read_ids.append(cursor_id)
        for record in stored_rows:
            if not isinstance(record, dict):
                continue
            identity = _read_record_key(record)
            if identity[1]:
                if identity not in read_rows:
                    read_rows[identity] = dict(record)
                elif record.get("confirmed_id"):
                    read_rows[identity]["confirmed_id"] = True
    if read_ids or any("read_chapter_ids" in value for _, value in rows):
        merged["read_chapter_ids"] = read_ids
    if read_rows or any("read_chapters" in value for _, value in rows):
        merged["read_chapters"] = list(read_rows.values())
    return merged


def _manga_identity_record(mapping, source, comic_id):
    return _merge_identity_values(_manga_identity_rows(mapping, source, comic_id))


def _store_canonical_identity(mapping, source, comic_id, value, *, identity_rows=None):
    """Lazily merge transport/legacy aliases under one durable work identity."""
    transport_source = str(source or "")
    source = manga_identity_source(source)
    comic_id = _norm_comic_id(source, comic_id)
    value = dict(value or {})
    value["transport_source"] = transport_source or source
    rows = _manga_identity_rows(mapping, source, comic_id) if identity_rows is None else identity_rows
    for key, _ in rows:
        if key != f"{source}:{comic_id}":
            mapping.pop(key, None)
    mapping[f"{source}:{comic_id}"] = value
    return mapping


_offline_reads_lock = threading.Lock()


def _merge_offline_reads(history, observations):
    by_work = {}
    for event in observations:
        source, cid = event["source"], event["comic_id"]
        key = manga_identity_source(source), _norm_comic_id(source, cid)
        by_work.setdefault(key, []).append(event)
    for (source, cid), events in by_work.items():
        rows = _manga_identity_rows(history, source, cid)
        record = _merge_identity_values(rows, retain_current_read=True)
        ids = set(record.get("read_chapter_ids") or [])
        chapters = {_read_record_key(r): r for r in record.get("read_chapters") or []}
        events.sort(key=lambda e: e["ts"])
        for event in events:
            chapter_id = event["chapter_id"]
            ids.add(chapter_id)
            chapter = chapters.setdefault(("id", chapter_id), {"id": chapter_id})
            if not chapter.get("label") or event["ts"] > _safe_timestamp(record.get("ts")):
                chapter["label"] = event["chapter_label"]
            if record.get("position_claimed") and chapter_id == record.get("chapter_id"):
                chapter["confirmed_id"] = True
        latest = events[-1]
        channel = record.get("transport_source") or latest["source"]
        if latest["ts"] > _safe_timestamp(record.get("ts")):
            record.update({k: latest[k] for k in ("idx", "pos", "chapter_id", "chapter_label", "ts")})
            record.pop("position_claimed", None)
            channel = latest["source"]
        if not record.get("title"):
            record["title"] = latest.get("title") or cid
        record.update(read_chapter_ids=sorted(ids), read_chapters=list(chapters.values()))
        _store_canonical_identity(history, channel, cid, record, identity_rows=rows)
    return history


def _read_receipts(folder):
    files, events = [], []
    for path in sorted(folder.glob("*.json")):
        try:
            event = json.loads(path.read_bytes())
        except FileNotFoundError:
            continue  # Android has already published a newer page in this chapter.
        if (not isinstance(event, dict) or
                any(not isinstance(event.get(k), str) or not event[k]
                    for k in ("source", "comic_id", "chapter_id", "pos")) or
                not isinstance(event.get("chapter_label"), str) or
                type(event.get("idx")) is not int or event["idx"] < 0 or
                type(event.get("ts")) not in (int, float) or
                not math.isfinite(event["ts"]) or event["ts"] <= 0):
            raise InvalidProgressStore("离线阅读记录异常")
        events.append(event)
        files.append(path)
    return files, events


def pending_read_events(manga_dir):
    """Read before opening canonical history: a writer acknowledges only after publishing it."""
    return _read_receipts(Path(manga_dir, "_offline_reads"))[1]


def projected_history(raw, events):
    history = json.loads(raw) if raw is not None else {}
    if not isinstance(history, dict):
        raise InvalidProgressStore("阅读历史格式异常")
    # Match the on-disk serialization of app_utils.atomic_write, including Windows newlines.
    encoded = json.dumps(_merge_offline_reads(history, events), ensure_ascii=False, indent=1)
    return encoded.replace("\n", os.linesep).encode("utf-8")


def commit_offline_reads(manga_dir, history_file=None):
    folder = Path(manga_dir, "_offline_reads")
    if not folder.is_dir():
        return
    with _offline_reads_lock:
        files, events = _read_receipts(folder)
        if events:
            update_json(str(history_file or Path(manga_dir, "_history.json")), lambda h: _merge_offline_reads(h, events),
                        {}, require_mapping=True)
            # A crash after the atomic write replays the same read IDs and timestamp.
            # Every new observation has a different filename, even for the same chapter.
            for path in files:
                path.unlink(missing_ok=True)
