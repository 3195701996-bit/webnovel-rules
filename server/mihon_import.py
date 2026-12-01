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
from engine.app_utils import InvalidProgressStore, update_json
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


def _target(name, url):
    parts, path = _parts(url)
    host = (parts.hostname or "").removeprefix("www.")
    label = re.sub(
        r"\s*\((?:[a-z]{2}(?:-[a-z]+)?|all)\)\s*$", "", name.casefold()
    ).strip()
    named = _NAMES.get(label)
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
        "title": work.title or work.url,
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


def _groups(row):
    ident, item = shelves._work_to_add(
        {
            "kind": "manga",
            "source": row["source"],
            "key": row["key"],
            "title": row["title"],
        }
    )
    added = False

    def merge(store):
        nonlocal added
        groups = shelves._groups(store)
        for name in row["groups"]:
            name = shelves._text(name, 48, "分组名")
            group = next(
                (v for v in groups.values() if v["name"].casefold() == name.casefold()),
                None,
            )
            if group is None:
                groups[uuid4().hex] = group = shelves._new(name)
            elif "rule" in group:
                raise shelves.ShelfError("同名分组是智能分组，请调整分组后重试", 409)
            added |= shelves._add_work(group, ident, item)
        return store

    update_json(shelves._path(), merge, {}, require_mapping=True)
    return added


def _progress(row, read, cursor):
    changed = False
    source, key = row["source"], row["key"]

    def merge(store):
        nonlocal changed
        records = manga._manga_identity_rows(store, source, key)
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
            return manga._store_canonical_identity(store, source, key, saved)
        return store

    update_json(manga.MANGA_HISTORY_FILE, merge, {}, require_mapping=True)
    return changed


def _apply(proposal, options):
    row, read, cursor = proposal
    changed = False
    if options["groups"] and row["groups"]:
        changed = _groups(row)
    if options["favorites"] and row["favorite"]:
        changed |= bool(manga.add_search_favorites([row]))
    if not options["read"]:
        read = {}
    if not options["resume"]:
        cursor = None
    if read or cursor:
        changed |= _progress(row, read, cursor)
    return changed


def _load():
    uploads = request.files.getlist("backup")
    if len(uploads) != 1:
        raise ValueError("请选择一个 Mihon 备份")
    revision, works, sources, groups = mihon_backup.read(uploads[0].stream)
    duplicate_ids = Counter((w.source, w.url) for w in works)
    return revision, [_preview(w, sources, groups, duplicate_ids) for w in works]


@bp.errorhandler(ValueError)
def invalid(exc):
    return jsonify(error=str(exc)), 400


@bp.post("/preview")
def preview():
    revision, proposals = _load()
    return jsonify(
        format="Mihon", revision=revision, rows=[row for row, _, _ in proposals]
    )


@bp.post("/apply")
def apply():
    revision, proposals = _load()
    if revision != request.form.get("revision"):
        return jsonify(error="备份文件已变化，请重新预览"), 409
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
    result = []
    for item in selected:
        proposal = by_id[item["id"]]
        row = proposal[0]
        try:
            changed = _apply(proposal, options)
            status, message = (
                ("imported", "已导入") if changed else ("unchanged", "已是最新")
            )
        except (ValueError, OSError, InvalidProgressStore) as exc:
            status = "failed"
            message = (
                str(exc)
                if isinstance(exc, shelves.ShelfError)
                else "未能完成此项导入，请检查分组和本地存储后重试"
            )
        result.append(
            {
                "id": row["id"],
                "title": row["title"],
                "status": status,
                "message": message,
            }
        )
    return jsonify(ok=True, rows=result)
