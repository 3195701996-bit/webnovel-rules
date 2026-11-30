"""Find other editions in the user's library using the metadata already on disk."""

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from flask import Blueprint, jsonify, request

from engine.manga.download_manager import _read_library_list
from engine.manga.manager import local_only_work
from engine.source_mgr import withdrawn_novel_edition
from server import manga_api, shelves, state

bp = Blueprint("related", __name__)
_UNKNOWN = {
    "",
    "未知",
    "不详",
    "佚名",
    "无",
    "未知作者",
    "匿名",
    "unknown",
    "anonymous",
    "n/a",
    "其他",
    "其它",
}


def _terms(value, separator):
    values = value if isinstance(value, list) else [value]
    terms = {}
    for text in values:
        if not isinstance(text, str):
            continue
        for part in re.split(separator, text):
            label = " ".join(part.split())
            key = unicodedata.normalize("NFKC", label).casefold()
            if key not in _UNKNOWN and len(label) <= 150:
                terms.setdefault(key, label)
    return terms


def _stamp(path):
    try:
        s = path.stat()
        return s.st_mtime_ns, s.st_size, s.st_ino
    except FileNotFoundError:
        return None


@lru_cache(maxsize=4096)
def _metadata(path, stamp, overlay_stamp):
    """Keep only descriptive fields in the cache, even for a 10,000-chapter TOC."""
    if stamp is None:
        return {}
    try:
        if path.name == "_state.json":
            info = state.load_book_state(str(path)) or {}
            data = info.get("book")
        else:
            with path.open(encoding="utf-8") as stream:
                info = json.load(stream)
            data = info.get("data") if path.name == "_info_full.json" else info
    except (ValueError, FileNotFoundError, AttributeError):
        return {}
    if not isinstance(data, dict):
        return {}
    metadata = {
        k: data[k] for k in ("title", "name", "author", "tags", "kind") if data.get(k)
    }
    url = data.get("book_url")
    if path.name == "_state.json" and isinstance(url, str) and url:
        metadata["withdrawn"] = withdrawn_novel_edition(data.get("source_uid"), url)
    return metadata


def _novel(key):
    folder = Path(state.BOOKS_DIR) / key
    path = folder / "_state.json"
    return _metadata(path, _stamp(path), _stamp(folder / "_metadata.json"))


def _comic(source, key, item=None):
    data = {}
    for alias in dict.fromkeys([source, *state.manga_source_aliases(source)]):
        for base, filename in (
            (manga_api.MANGA_DOWNLOADS_DIR, "_info.json"),
            (manga_api.MANGA_CACHE_DIR, "_info_full.json"),
            (manga_api.MANGA_CACHE_DIR, "_info.json"),
        ):
            path = Path(base) / alias / key / filename
            for field, value in _metadata(path, _stamp(path), None).items():
                data.setdefault(field, value)
    for field in ("title", "author", "tags"):
        if (item or {}).get(field):
            data.setdefault(field, item[field])
    return data


def _novels(seed):
    base = Path(state.BOOKS_DIR)
    if not base.is_dir():
        return
    for folder in base.iterdir():
        if (
            folder.name == seed
            or folder.name.startswith(".")
            or not folder.is_dir()
            or folder.is_symlink()
        ):
            continue
        try:
            key = shelves._segment(folder.name)
        except shelves.ShelfError:
            continue
        data = _novel(key)
        if data and not data.get("withdrawn"):
            yield {"kind": "novel", "key": key}, data


def _comics(source, seed):
    try:
        books = _read_library_list(manga_api.MANGA_LIBRARY_FILE)
    except FileNotFoundError:
        return
    seen = {(state.manga_identity_source(source), seed)}
    for item in books:
        try:
            src = shelves._segment(item.get("source"))
            key = state._norm_comic_id(src, shelves._segment(item.get("comic_id")))
        except shelves.ShelfError:
            continue
        ident = state.manga_identity_source(src), key
        if local_only_work(src, key) or ident in seen:
            continue
        seen.add(ident)
        data = _comic(src, key, item)
        if data:
            yield {"kind": "manga", "source": src, "key": key, "local": True}, data


def _authors(meta):
    return _terms(meta.get("author"), r"[、;；]|\s+/\s+")


def _tags(meta):
    return _terms(meta.get("tags") or meta.get("kind"), r"[,，、;；|]")


@bp.get("/api/related")
def find_related():
    try:
        _, work = shelves._entry(request.args.to_dict())
    except shelves.ShelfError as exc:
        return jsonify(error=str(exc)), exc.status
    try:
        if work["kind"] == "novel":
            seed = _novel(work["key"])
            candidates = _novels(work["key"])
        else:
            seed = _comic(work["source"], work["key"])
            candidates = _comics(work["source"], work["key"])
        # Freshly displayed online metadata takes precedence over an older disk copy.
        authors = _authors({"author": request.args.get("author")}) or _authors(seed)
        tags = _tags({"tags": request.args.getlist("tag")}) or _tags(seed)
        matches = []
        if authors or tags:
            for ref, data in candidates:
                shared_authors = [
                    label for key, label in _authors(data).items() if key in authors
                ]
                shared_tags = [
                    label for key, label in _tags(data).items() if key in tags
                ]
                title = data.get("name") or data.get("title")
                if isinstance(title, str) and (shared_authors or shared_tags):
                    matches.append(
                        dict(ref, title=title, authors=shared_authors, tags=shared_tags)
                    )
        matches.sort(
            key=lambda row: (
                -len(row["authors"]),
                -len(row["tags"]),
                row["title"],
                row.get("source", ""),
                row["key"],
            )
        )
        return jsonify(
            entries=matches[:16], total=len(matches), has_metadata=bool(authors or tags)
        )
    except (OSError, ValueError):
        return jsonify(error="本地书库索引无法读取，可重试或检查书库备份"), 503
