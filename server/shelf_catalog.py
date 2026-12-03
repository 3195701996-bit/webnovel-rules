"""Build the searchable catalog from the reader's own edition references."""

import os
import re
import stat
import unicodedata
from functools import lru_cache
from pathlib import Path

from engine.app_utils import InvalidProgressStore, load_json, read_progress_map
from engine.manga.download_manager import _read_library_list
from engine.manga.manager import local_only_work
from server import (
    manga_api,
    manga_inbox,
    manga_metadata,
    novel_api,
    reading_status,
    shelves,
    state,
)


def _folders(root):
    """List only immediate, published directories, without descending into media."""
    try:
        with os.scandir(root) as entries:
            for entry in entries:
                if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False):
                    yield Path(entry.path)
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return


def _file_stamp(path):
    try:
        info = path.lstat()
    except OSError:
        return None
    if stat.S_ISREG(info.st_mode):
        return info.st_mtime_ns, info.st_size, info.st_ino
    return ()  # Present but not a regular metadata file.


def _stored_topics(data, origins=("source", "publisher", "community")):
    """Copy only explicit, bounded advisory records from an edition's own metadata."""
    values = data.get("content_topics")
    if not isinstance(values, list) or len(values) > 128:
        return []
    topics = []
    for item in values:
        if not isinstance(item, dict) or item.get("origin") not in origins:
            continue
        label = item.get("topic")
        if (isinstance(label, str) and len(label) <= 80 and label.strip()
                and not any(unicodedata.category(c) in ("Cc", "Cs") for c in label)):
            topics.append({"origin": item["origin"], "topic": label.strip()})
    return topics


@lru_cache(maxsize=8192)
def _novel_metadata(path, stamp, overlay_stamp):
    """Cache the small projection, so repeated searches never need chapter bodies."""
    try:
        data = load_json(path) if overlay_stamp == () else state.load_book_state(str(path))
    except RecursionError:
        return None
    if not isinstance(data, dict):
        return None
    book, chapters = data.get("book", {}), data.get("chapters")
    if not isinstance(book, dict) or not isinstance(chapters, list):
        return None
    completed = data.get("completed", [])
    if not isinstance(completed, list) or not all(isinstance(url, str) for url in completed):
        return None
    if not isinstance(data.get("failed") or {}, dict):
        return None
    if not all(isinstance(ch, dict) and isinstance(ch.get("url", ""), str) for ch in chapters):
        return None
    fields = {k: book[k] for k in ("name", "author", "series", "book_url", "source_uid") if k in book}
    fields["tags"] = book.get("tags", book.get("kind"))
    imported = data.get("local_import")
    if isinstance(imported, dict):
        fields["import_format"] = imported.get("format")
        # Listing a library must never reopen legacy originals. Detail can recover one on demand.
        digest = imported.get("sha256")
        if (imported.get("format") == "epub" and isinstance(digest, str)
                and re.fullmatch("[0-9a-f]{64}", digest) and path.parent.name == "local_" + digest
                and book.get("source_uid") == "local" and book.get("book_url") == "urn:webnovel:local:" + digest):
            fields["content_topics"] = _stored_topics(book, ("publisher",))
    elif book.get("book_url") and book.get("source_uid") != "local" and imported is None:
        fields["content_topics"] = _stored_topics(book)
    return fields, bool(chapters)


@lru_cache(maxsize=4096)
def _comic_metadata(path, stamp):
    """Project one manifest once per revision, without retaining its catalog or chapter payloads."""
    if not stamp:
        return {}
    data = load_json(path)
    if path.name == "_info_full.json" and isinstance(data, dict):
        data = data.get("data")
    if not isinstance(data, dict):
        return {}
    meta = {k: data[k] for k in ("title", "name", "author", "series", "tags", "kind") if data.get(k)}
    if "content_topics" in data:
        source, key = path.parent.parent.name, path.parent.name
        ids = [data[k] for k in ("comic_id", "id") if k in data]
        if (data.get("source", source) in state.manga_source_aliases(source)
                and all(type(i) in (str, int) and state._norm_comic_id(source, str(i))
                        == state._norm_comic_id(source, key) for i in ids)):
            meta["content_topics"] = _stored_topics(data)
    return meta


@lru_cache(maxsize=8)
def _manga_projection(path, revision):
    if revision is None:
        return ()
    records = []
    # Index once per store; looking up each favorite in the full history is quadratic.
    for (source, key), rows in manga_api._manga_identity_index(read_progress_map(path)).items():
        for stored, record in sorted(rows, key=lambda row: manga_api._safe_timestamp(row[1].get("ts"))):
            transport = record.get("transport_source")
            if transport not in state.manga_source_aliases(source):
                transport = stored.split(":", 1)[0]
            ref = {"kind": "manga", "source": transport, "key": key}
            metadata = {k: record[k] for k in ("title", "author", "tags") if k in record}
            records.append((ref, metadata))
    return records


def _manga_records(path):
    try:
        return _manga_projection(path, manga_inbox.file_revision(path))
    except (OSError, RecursionError) as exc:
        raise InvalidProgressStore("漫画书架记录无法读取") from exc


def _started(record):
    if not isinstance(record, dict):
        return False
    idx = record.get("idx")
    if isinstance(idx, str) and len(idx) < 12 and idx.isascii() and idx.isdigit():
        idx = int(idx)
    return type(idx) is int and idx > 0


def _describe(row, meta, *, overwrite=True):
    title = meta.get("title") or meta.get("name")
    if (
        isinstance(title, str)
        and title.strip()
        and title.strip() != row["key"]
        and (overwrite or row["title"] == row["key"])
    ):
        row["title"] = title.strip()
    if meta.get("series") and (overwrite or not row.get("series")):
        row["series"] = meta["series"]
    author = meta.get("author")
    if isinstance(author, list):
        author = "、".join(a.strip() for a in author if isinstance(a, str) and a.strip())
    if isinstance(author, str) and author.strip() and (overwrite or not row["author"]):
        row["author"] = author.strip()
    tags = meta.get("tags")
    if isinstance(tags, str):
        tags = re.split(r"[,，、;；|]", tags)
    if isinstance(tags, list) and (overwrite or not row["tags"]):
        labels = (tag.strip() for tag in tags if isinstance(tag, str) and tag.strip())
        row["tags"] = list(dict.fromkeys(labels))


def _local_novels(entries):
    for folder in _folders(state.BOOKS_DIR):
        path = folder / "_state.json"
        stamp = _file_stamp(path)
        if not stamp:
            continue
        overlay = folder / "_metadata.json"
        overlay_stamp = _file_stamp(overlay)
        summary = _novel_metadata(path, stamp, overlay_stamp)
        if summary is None:
            continue
        book, has_chapters = summary
        ref = {"kind": "novel", "key": folder.name}
        try:
            ident, _ = shelves._entry(ref)
        except shelves.ShelfError:
            continue
        if not has_chapters and ident not in entries:
            continue  # Match the novel library's treatment of interrupted empty downloads.
        if book.get("book_url") and book.get("source_uid") != "local":
            source = book.get("source_uid") or folder.name.rsplit("_", 1)[0]
            online = dict(ref, source=source, url=book["book_url"])
            try:
                shelves._entry(online)
            except (shelves.ShelfError, UnicodeError):
                # Keep a legacy folder readable without associating another online edition's evidence.
                book = dict(book, content_topics=[])
            else:
                ref = online
        yield ref, book, has_chapters


def catalog_entries(groups, *, saved_only=False) -> dict[str, dict]:
    """Return fresh display rows keyed by shelves._entry identity. Tags are lists."""
    entries = {}

    def merge(ref, meta, *, status=None, cached=False, topics=None):
        try:
            ident, route = shelves._entry(ref)
        except shelves.ShelfError:
            # A malformed legacy identity cannot be opened or used as a disk path.
            return
        row = entries.get(ident)
        if meta.keys() == {"content_topics"}:
            # Evidence alone cannot add a shelf membership or turn a favorite into a download.
            if row is not None and topics is not None:
                row["content_topics"] = topics
            return
        if row is None:
            row = entries[ident] = dict(route, title=route["key"], author="", tags=[], status="unstarted")
            if route["kind"] == "novel":
                row["cached"] = False
        if route["kind"] == "novel":
            row.update(route)  # A key-only record preserves an earlier online fallback.
            row["cached"] |= cached
        elif route["local"] or not row["local"]:
            row.update(route)
            row["local"] |= local_only_work(route["source"], route["key"])
        _describe(row, meta)
        if topics is not None:
            row["content_topics"] = topics
        if status:
            row["status"] = status

    if not saved_only:
        for key, record in read_progress_map(novel_api.BOOK_PROGRESS_FILE).items():
            if _started(record):
                # The progress 'name' is the chapter title, not the book title.
                merge({"kind": "novel", "key": key}, {}, status="reading")
        for ref, record in _manga_records(manga_api.MANGA_HISTORY_FILE):
            merge(ref, record, status="reading")
    for group in groups.values():
        if (group.get("hidden") and not saved_only) or "rule" in group:
            continue
        shelves._validate_entries(group["entries"])
        for item in group["entries"].values():
            merge(item, item)
    if not saved_only:
        for ident, item in read_progress_map(reading_status.path()).items():
            reading_status.validate_record(ident, item)
            merge(item, item, status=item["status"])

    for ref, record in _manga_records(manga_api.MANGA_FAV_FILE):
        merge(ref, record)
    try:
        library = _read_library_list(manga_api.MANGA_LIBRARY_FILE)
    except FileNotFoundError:
        library = []
    except (OSError, ValueError, RecursionError) as exc:
        raise shelves.ShelfError("漫画书库索引无法读取，请检查备份", 503) from exc
    for item in library:
        # Discard explicit empty task residues. Old indexes can omit counts entirely.
        if (
            item.get("status") != "done"
            and ("images" in item or "chapters" in item)
            and all(item.get(k) in (None, "", 0, "0") for k in ("images", "chapters"))
        ):
            continue
        key = item.get("comic_id")
        if type(key) is int:
            key = str(key)
        merge({"kind": "manga", "source": item.get("source"), "key": key, "local": True}, item)

    for ref, book, has_chapters in _local_novels(entries):
        merge(ref, book, cached=has_chapters, topics=book.get("content_topics"))

    # Removing the shelf link can leave a permanent download behind. Temporary
    # detail caches only enrich an already known edition and never grant membership.
    for source in _folders(manga_api.MANGA_DOWNLOADS_DIR):
        for folder in _folders(source):
            path = folder / "_info.json"
            meta = _comic_metadata(path, _file_stamp(path))
            if meta or (saved_only and state._manga_download_copies(
                    state._manga_media_bases(source.name, folder.name))[0]):
                merge({"kind": "manga", "source": source.name, "key": folder.name, "local": True}, meta,
                      topics=meta.get("content_topics"))
    overrides = manga_metadata.collection_values()
    cache_sources = {path.name: path for path in _folders(manga_api.MANGA_CACHE_DIR)}
    if saved_only:
        # Older downloads can live solely under cache. A detail/preview cache by
        # itself does not qualify: the download manifest must own a complete chapter.
        for source in cache_sources.values():
            for folder in _folders(source):
                manifest = folder / "_info.json"
                stamp = _file_stamp(manifest)
                if not stamp:
                    continue
                ref = {"kind": "manga", "source": source.name, "key": folder.name, "local": True}
                try:
                    ident, _ = shelves._entry(ref)
                except shelves.ShelfError:
                    continue
                if ident not in entries and state._manga_download_copies(
                        state._manga_media_bases(source.name, folder.name))[0]:
                    merge(ref, _comic_metadata(manifest, stamp))
    for row in entries.values():
        if row["kind"] != "manga":
            continue
        for source in dict.fromkeys([row["source"], *state.manga_source_aliases(row["source"])]):
            if source not in cache_sources:
                continue
            folder = cache_sources[source] / row["key"]
            if os.path.islink(folder):
                continue
            for filename in ("_info_full.json", "_info.json"):
                path = folder / filename
                meta = _comic_metadata(path, _file_stamp(path))
                if meta:
                    # Cache fields fill gaps; the saved title and local catalog take precedence.
                    _describe(row, meta, overwrite=False)
                    if "content_topics" in meta:
                        row.setdefault("content_topics", meta["content_topics"])
        manga_metadata.display_row(row["source"], row["key"], row, values=overrides(row["source"], row["key"]))
    for row in entries.values():
        # Keep cached records private. An explicit [] prevents fallback to personal display tags.
        row["content_topics"] = [topic.copy() for topic in row.get("content_topics", ())]
    from engine import import_tags
    for ident, labels in import_tags.effective(state.DATA_DIR).items():
        if ident in entries:
            entries[ident]["personal_tags"] = labels
    return entries
