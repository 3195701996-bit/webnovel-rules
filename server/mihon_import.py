"""Preview and merge Mihon library entries by source, work and chapter identities."""

import hashlib
import json
import re
import unicodedata
from collections import Counter
from urllib.parse import parse_qs, unquote, urlsplit
from uuid import uuid4

from flask import Blueprint, jsonify, request

from engine import mihon_backup
from engine.app_utils import update_json
from engine.manga.manager import local_only_work
from server import manga_api as manga
from server import shelves, state
from server.download_links import _DEX_ID, _WORK_PATHS

bp = Blueprint("mihon_import", __name__, url_prefix="/api/imports/mihon")
_NAMES = {
    "mangadex": "mangadex",
    "copymanga": "copymanga",
    "拷贝漫画": "copymanga",
    "拷貝漫畫": "copymanga",
    "包子漫画": "baozi",
    "包子漫畫": "baozi",
    "baozimanhua": "baozi",
    "nhentai": "nhentai",
}
_HOSTS = {host: source for host, (source, _) in _WORK_PATHS.items()}
_HOSTS.update({"api.mangadex.org": "mangadex", "appcn.baozimh.com": "baozi"})
_OPTIONS = {"favorites", "groups", "read", "resume"}
_SOURCE_LABELS = {
    "mangadex": "MangaDex",
    "copymanga": "拷贝漫画",
    "baozi": "包子漫画",
    "nhentai": "nhentai",
}


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()
    ).hexdigest()


def _parts(url):
    if "\\" in url or any(ord(c) < 32 or ord(c) == 127 for c in url):
        raise ValueError("作品地址格式无效")
    parts = urlsplit(url)
    if (
        (parts.scheme and parts.scheme not in {"https", "http"})
        or parts.username is not None
        or parts.password is not None
    ):
        raise ValueError("作品地址格式不受支持")
    if parts.netloc and (not parts.hostname or parts.port not in (None, 80, 443)):
        raise ValueError("无法识别作品地址的站点")
    path = unquote(parts.path).rstrip("/")
    if "\\" in path or any(ord(c) < 32 for c in path) or ".." in path.split("/"):
        raise ValueError("作品地址格式无效")
    return parts, path


def _named_source(name):
    label = re.sub(
        r"\s*\((?:[a-z]{2}(?:-[a-z]+)?|all)\)\s*$", "", name.casefold()
    ).strip()
    return _NAMES.get(label)


def _target(name, url):
    parts, path = _parts(url)
    host = (parts.hostname or "").removeprefix("www.")
    named = _named_source(name)
    source = _HOSTS.get(host) if host else named
    if not source or (host and named and source != named):
        raise ValueError("来源与作品地址无法对应")
    patterns = {
        "mangadex": rf"/(?:manga|title)/({_DEX_ID})(?:/[^/]+)?",
        "copymanga": r"/(?:api/v3/)?comic/([\w-]+)",
        "baozi": r"/(?:baozimhapp/)?comic/([\w-]+)(?:\.html)?",
        "nhentai": r"/g/([1-9]\d*)",
    }
    match = re.fullmatch(patterns.get(source, r"(?!)"), path)
    if not match:
        raise ValueError("此来源的作品地址尚无法匹配")
    key = match[1].lower() if source == "mangadex" else match[1]
    if local_only_work(source, key):
        raise ValueError("此作品仅供本地阅读")
    return source, key


def _chapter_id(source, key, url):
    try:
        parts, path = _parts(url)
    except ValueError:
        return ""
    if parts.hostname and _HOSTS.get(parts.hostname.removeprefix("www.")) != source:
        return ""
    if source == "mangadex":
        hit = re.fullmatch(rf"/chapter/({_DEX_ID})", path, flags=re.IGNORECASE)
        return hit[1].lower() if hit else ""
    if source == "copymanga":
        hit = re.fullmatch(
            rf"/(?:api/v3/)?comic/{re.escape(key)}/(?:chapter|chapter2)/({_DEX_ID})",
            path,
        )
        return hit[1].lower() if hit else ""
    if source == "baozi":
        query = parse_qs(parts.query)
        hit = re.fullmatch(
            rf"/(?:baozimhapp/)?comic/chapter/{re.escape(key)}/0_(\d+)\.html", path
        )
        if hit:
            return hit[1]
        if (
            path.endswith("/user/page_direct")
            and query.get("comic_id") == [key]
            and query.get("section_slot", ["0"]) == ["0"]
            and len(query.get("chapter_slot", [])) == 1
        ):
            slot = query["chapter_slot"][0]
            return slot if slot.isascii() and slot.isdigit() else ""
    if source == "nhentai" and path == "/g/" + key:
        return key
    return ""


def _preview(work, sources, groups, duplicate_ids):
    name = sources.get(work.source, "")
    ident = _digest([work.source, work.url])
    row = {
        "id": ident,
        "title": work.title or work.url or "未识别的作品",
        "source_name": name or str(work.source),
        "source": "",
        "key": "",
        "status": "unmatched",
        "reason": "",
        "favorite": work.favorite,
        "groups": [],
        "read_count": 0,
        "unmatched_read_count": sum(c.read for c in work.chapters),
        "can_resume": False,
        "version": "",
    }
    try:
        if duplicate_ids[(work.source, work.url)] > 1:
            raise ValueError("备份中多次出现同一作品，请核对版本")
        row["source"], row["key"] = source, key = _target(name, work.url)
        if (
            not work.title
            or len(work.title) > 1024
            or any(ord(c) < 32 for c in work.title)
        ):
            raise ValueError("备份的作品名称缺失或无效")
        group_names = [
            unicodedata.normalize("NFC", groups[g])
            for g in work.categories
            if g in groups
        ]
        row["groups"] = list(dict.fromkeys(group_names))
    except ValueError as exc:
        row["reason"] = str(exc)
        return row, {}, None
    cached = state._manga_cached_chapters(
        source, key, fresh=True
    ) or state._manga_local_history_catalog(source, key)
    positions = {str(c["id"]): i for i, c in enumerate(cached) if c.get("id")}
    frequency = Counter(str(c.get("id")) for c in cached)
    records = [(c, _chapter_id(source, key, c.url)) for c in work.chapters]
    occurrences = Counter(ident for _, ident in records)
    read, unmatched, cursor = {}, 0, None
    last_time = max(work.history.values(), default=0)
    last_urls = {url for url, stamp in work.history.items() if stamp == last_time}
    for chapter, cid in records:
        if not cid or occurrences[cid] != 1 or (cached and frequency[cid] != 1):
            unmatched += int(chapter.read)
            continue
        label = chapter.name or cid
        if chapter.read:
            read[cid] = label
        if last_urls == {chapter.url} and chapter.last_page < 1000000:
            cursor = (
                cid,
                label,
                positions.get(cid),
                chapter.last_page + 1,
                last_time / 1000,
            )
    row.update(
        status="ready",
        read_count=len(read),
        unmatched_read_count=unmatched,
        can_resume=cursor is not None,
        version=_digest(
            [ident, source, key, row["groups"], sorted(read.items()), cursor]
        ),
    )
    reasons = []
    if unmatched or (work.history and not cursor):
        reasons.append("部分阅读记录的章节地址无法唯一定位")
    if set(work.categories) - groups.keys():
        reasons.append("备份缺少部分分组名称")
    row["reason"] = "；".join(reasons)
    return row, read, cursor


_BATCH_SIZE = 256
_WRITE_FAILURE = "本地存储写入失败，已保存的记录可保留，请重试这部作品"


def _group_entries(store, operations):
    groups = shelves._groups(store)
    names = {group["name"].casefold(): group for group in groups.values()}
    results = {}
    for rid, (ident, item, labels) in operations.items():
        targets = [names.get(name.casefold()) for name in labels]
        if any(group is not None and "rule" in group for group in targets):
            results[rid] = "同名分组是智能分组，请调整分组后重试"
            continue
        added = False
        for name in labels:
            group = names.get(name.casefold())
            if group is None:
                group = shelves._new(name)
                groups[uuid4().hex] = names[name.casefold()] = group
            added |= shelves._add_work(group, ident, item)
        results[rid] = added
    return results


def _favorite_entries(store, operations):
    updates = manga.merge_search_favorites(store, operations.values())
    return {rid: changed for rid, (_, changed) in zip(operations, updates, strict=True)}


def _progress_value(records, row, read, cursor):
    changed = False
    saved = manga._merge_identity_values(records, retain_current_read=True)
    current_ids = set(saved.get("read_chapter_ids") or [])
    if read.keys() - current_ids:
        labels = {
            manga._read_record_key(r): r for r in saved.get("read_chapters") or []
        }
        for cid in read.keys() - current_ids:
            labels["id", cid] = {"id": cid, "label": read[cid]}
        saved.update(
            read_chapter_ids=sorted(current_ids | read.keys()),
            read_chapters=list(labels.values()),
        )
        changed = True
    if cursor:
        cid, label, index, page, stamp = cursor
        has_cursor = any(field in saved for field in ("chapter_id", "idx", "pos"))
        previous = manga._safe_timestamp(saved.get("ts"))
        if not has_cursor or (previous and stamp > previous):
            saved.update(
                chapter_id=cid,
                chapter_label=label,
                pos=f"{label} P{page}",
                ts=stamp,
                position_claimed=True,
            )
            if index is None:
                saved.pop("idx", None)
            else:
                saved["idx"] = index
            changed = True
    if changed:
        saved.setdefault("title", row["title"])
        return saved
    return None


def _history_entries(store, operations):
    index = manga._manga_identity_index(store)
    results = {}
    for rid, (row, read, cursor) in operations.items():
        identity = row["source"], row["key"]
        records = index.get(identity, [])
        value = _progress_value(records, row, read, cursor)
        results[rid] = value is not None
        if value is not None:
            manga._store_canonical_identity(
                store, *identity, value, identity_rows=records
            )
            key = ":".join(identity)
            index[identity] = [(key, store[key])]
    return results


def _write_batch(path, operations, merge, results):
    if not operations:
        return
    outcomes = {}

    def update(store):
        outcomes.update(merge(store, operations))
        return store

    try:
        update_json(path, update, {}, require_mapping=True)
    except (ValueError, OSError):
        # update_json commits one atomic replacement. No success from this stage
        # may be published when writing the batch itself failed.
        outcomes = dict.fromkeys(operations, _WRITE_FAILURE)
    for rid, outcome in outcomes.items():
        if isinstance(outcome, str):
            results[rid].update(status="failed", message=outcome)
        elif outcome:
            results[rid].update(status="imported", message="已导入")


def _apply_selected(proposals, options):
    results = {
        r["id"]: {
            "id": r["id"],
            "title": r["title"],
            "status": "unchanged",
            "message": "已是最新",
        }
        for r, _, _ in proposals
    }
    for offset in range(0, len(proposals), _BATCH_SIZE):
        batch = proposals[offset : offset + _BATCH_SIZE]
        memberships = {}
        if options["groups"]:
            for row, _, _ in batch:
                if not row["groups"]:
                    continue
                rid = row["id"]
                try:
                    # This reads the work's local metadata outside the JSON write lock.
                    ident, item = shelves._work_to_add({"kind": "manga", **row})
                    labels = [
                        shelves._text(name, 48, "分组名") for name in row["groups"]
                    ]
                    memberships[rid] = ident, item, labels
                except (ValueError, OSError) as exc:
                    message = (
                        str(exc)
                        if isinstance(exc, shelves.ShelfError)
                        else _WRITE_FAILURE
                    )
                    results[rid].update(status="failed", message=message)
        _write_batch(shelves._path(), memberships, _group_entries, results)
        favorites = {
            r["id"]: r
            for r, _, _ in batch
            if options["favorites"]
            and r["favorite"]
            and results[r["id"]]["status"] != "failed"
        }
        _write_batch(manga.MANGA_FAV_FILE, favorites, _favorite_entries, results)
        history = {}
        for row, read, cursor in batch:
            rid = row["id"]
            read = read if options["read"] else {}
            cursor = cursor if options["resume"] else None
            if (read or cursor) and results[rid]["status"] != "failed":
                history[rid] = row, read, cursor
        _write_batch(manga.MANGA_HISTORY_FILE, history, _history_entries, results)
    return list(results.values())


def _load():
    # A 10,000-work selection contains two SHA-256 values per row.
    request.max_form_memory_size = 2 << 20
    request.max_content_length = mihon_backup.MAX_UPLOAD + (3 << 20)
    uploads = request.files.getlist("backup")
    if len(uploads) != 1:
        raise ValueError("请选择一个阅读器备份")
    revision, works, sources, groups = mihon_backup.read(uploads[0].stream)
    missing = [
        {"id": str(ident), "name": sources.get(ident, "")}
        for ident in sorted({work.source for work in works})
        if not _named_source(sources.get(ident, ""))
    ]
    source_map = json.loads(request.form.get("source_map", "{}"))
    if (
        not isinstance(source_map, dict)
        or not source_map.keys() <= {row["id"] for row in missing}
        or any(not isinstance(v, str) or v not in _SOURCE_LABELS for v in source_map.values())
    ):
        raise ValueError("请选择备份中待确认的来源，已识别的来源不能改配")
    if source_map:
        source_map = {key: source_map[key] for key in sorted(source_map)}
        revision = _digest([revision, source_map])
        sources = dict(sources)
        for ident, source in source_map.items():
            sources[int(ident)] = _SOURCE_LABELS[source]
    duplicate_ids = Counter((w.source, w.url) for w in works)
    return revision, [_preview(w, sources, groups, duplicate_ids) for w in works], missing


@bp.errorhandler(ValueError)
def invalid(exc):
    return jsonify(error=str(exc)), 400


@bp.post("/preview")
def preview():
    revision, proposals, missing = _load()
    return jsonify(
        format="Mihon", revision=revision, rows=[row for row, _, _ in proposals],
        unmatched_sources=missing,
        source_options=[{"id": key, "name": name} for key, name in _SOURCE_LABELS.items()],
    )


@bp.post("/apply")
def apply():
    revision, proposals, _ = _load()
    if revision != request.form.get("revision"):
        return jsonify(error="备份文件或来源对应已变化，请重新预览"), 409
    selected = json.loads(request.form.get("selected", "null"))
    options = json.loads(request.form.get("options", "null"))
    if (
        not isinstance(options, dict)
        or options.keys() != _OPTIONS
        or any(type(v) is not bool for v in options.values())
        or not any(options.values())
    ):
        raise ValueError("请选择要导入的内容")
    if not isinstance(selected, list) or not selected or len(selected) > len(proposals):
        raise ValueError("请选择预览中的作品")
    by_id = {p[0]["id"]: p for p in proposals}
    seen = set()
    for item in selected:
        if (
            not isinstance(item, dict)
            or not isinstance(item.get("id"), str)
            or item["id"] in seen
        ):
            raise ValueError("选择的作品格式无效或重复")
        seen.add(item["id"])
        proposal = by_id.get(item["id"])
        if (
            not proposal
            or proposal[0]["status"] != "ready"
            or proposal[0]["version"] != item.get("version")
        ):
            return jsonify(error="本地书目已变化，请重新预览"), 409
    return jsonify(
        ok=True, rows=_apply_selected([by_id[item["id"]] for item in selected], options)
    )
