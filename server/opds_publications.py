"""Resolve locally owned edition references into readable files, without source/network access."""
import hashlib
import os
import re
import stat
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryFile

from flask import send_file

from engine.app_utils import cache_key_of, read_progress_map
from engine.local_books import _txt_encoding
from engine.reader_export import build_reader_export
from engine.txt_catalog import catalog_change
from server import shelf_catalog, shelves, state
from server.imported_file import open_original
from server.manga_comicinfo import write_downloaded_copy

MEDIA = {"epub": "application/epub+zip", "txt": "text/plain", "cbz": "application/vnd.comicbook+zip"}


def candidates():
    groups = shelves._groups(read_progress_map(shelves._path()))
    saved = shelf_catalog.catalog_entries(groups, saved_only=True)
    return {hashlib.sha256(ident.encode()).hexdigest(): row for ident, row in saved.items()}


def _regular(path):
    try:
        info = path.lstat()
    except (FileNotFoundError, NotADirectoryError):
        return None
    return info if stat.S_ISREG(info.st_mode) and info.st_size else None


@lru_cache(maxsize=512)
def _verified(path, digest, stamp):
    try:
        with open_original(path, digest):
            return True
    except (ValueError, FileNotFoundError):
        return False


def _import_stamp(path, digest):
    info = _regular(path)
    if info and _verified(path, digest, (info.st_ino, info.st_ctime_ns, info.st_size)):
        return info.st_mtime
    return None


def _novel(directory):
    path = directory / "_state.json"
    if directory.is_symlink() or not _regular(path) or (directory / "_metadata.json").is_symlink():
        return {}
    return state.load_book_state(str(path)) or {}


@lru_cache(maxsize=4096)
def _readable_chapter(path, stamp, title, title_only):
    # Nonempty cache files can still contain whitespace or only the repeated heading.
    try:
        with path.open(encoding="utf-8") as stream:
            saw_title = False
            has_body = False
            for line in stream:
                stripped = line.strip()
                if stripped:
                    if stripped == title:
                        saw_title = True
                    else:
                        has_body = True
            return has_body or (saw_title and title_only)
    except (FileNotFoundError, UnicodeError):
        return False


def _cached_chapters(directory, snapshot):
    for chapter in snapshot.get("chapters", []):
        if isinstance(chapter, dict) and isinstance(chapter.get("url"), str) and chapter["url"]:
            path = directory / (cache_key_of(chapter["url"]) + ".cache")
            info = _regular(path)
            if info and _readable_chapter(path, (info.st_ino, info.st_ctime_ns, info.st_size),
                                          str(chapter.get("name") or "").strip(), bool(chapter.get("title_only"))):
                yield chapter, info.st_mtime


def _comic_original(key):
    directory = Path(state.MANGA_DOWNLOADS_DIR, "local_cbz", key)
    if directory.parent.is_symlink() or directory.is_symlink():
        raise FileNotFoundError()
    return directory / "original.cbz"


def _novel_original(directory, imported):
    fmt, digest = imported.get("format"), imported.get("sha256")
    if fmt not in ("txt", "epub") or directory.name != "local_" + str(digest):
        raise FileNotFoundError()
    return directory / ("original." + fmt), digest


def availability(row):
    """Return the acquisition format and modification time, or None for unavailable content."""
    key = row["key"]
    if row["kind"] == "novel":
        directory = Path(state.BOOKS_DIR, key)
        snapshot = _novel(directory)
        imported = snapshot.get("local_import")
        if isinstance(imported, dict):
            try:
                path, digest = _novel_original(directory, imported)
            except FileNotFoundError:
                return "txt", None
            return imported["format"], _import_stamp(path, digest)
        first = next(_cached_chapters(directory, snapshot), None)
        if first is None:
            return "txt", None
        manifest = _regular(directory / "_state.json")
        return "txt", max(first[1], manifest.st_mtime) if manifest else None
    if row["source"] == "local_cbz":
        try:
            path = _comic_original(key)
        except FileNotFoundError:
            return "cbz", None
        return "cbz", _import_stamp(path, key)
    complete, _ = state._manga_download_copies(state._manga_media_bases(row["source"], key))
    return "cbz", max((os.stat(d).st_mtime for copy in complete.values() for d in copy.directories
                       if os.path.isdir(d)), default=None)


def _download(stream, row, fmt, charset=None):
    try:
        title = re.sub(r'[\\/:*?"<>|\x00-\x1f\x7f]', "_", row["title"])[:120] or "book"
        response = send_file(stream, download_name=title + "." + fmt, as_attachment=True, mimetype=MEDIA[fmt])
        if fmt == "txt":
            response.headers["Content-Type"] = "text/plain; charset=" + charset
        response.content_length = os.fstat(stream.fileno()).st_size
        response.call_on_close(stream.close)
        return response
    except BaseException:
        stream.close()
        raise


def download(row, fmt):
    """Re-open and verify the selected edition at download time, including after cache eviction."""
    key = row["key"]
    if row["kind"] == "manga" and fmt == "cbz":
        if row["source"] == "local_cbz":
            return _download(open_original(_comic_original(key), key), row, fmt)
        out = TemporaryFile()  # noqa: SIM115 -- the response closes this stream after delivery
        try:
            write_downloaded_copy(out, state._manga_media_bases(row["source"], key), key, {"title": row["title"]})
            out.seek(0)
        except BaseException:
            out.close()
            raise
        return _download(out, row, fmt)
    if row["kind"] != "novel" or fmt == "cbz":
        raise FileNotFoundError()
    directory = Path(state.BOOKS_DIR, key)
    if directory.is_symlink() or not directory.is_dir():
        raise FileNotFoundError()
    with catalog_change(directory):
        snapshot = _novel(directory)
        imported = snapshot.get("local_import")
        if isinstance(imported, dict) and fmt == imported.get("format"):
            path, digest = _novel_original(directory, imported)
            stream = open_original(path, digest)
            try:
                encoding = _txt_encoding(path).replace("utf-8-sig", "utf-8") if fmt == "txt" else None
                return _download(stream, row, fmt, encoding)
            except BaseException:
                stream.close()
                raise
        if imported is not None or fmt != "txt":
            raise FileNotFoundError()
        chapters = [ch for ch, _ in _cached_chapters(directory, snapshot)]
        if not chapters:
            raise FileNotFoundError()
        stream, _ = build_reader_export(str(directory), chapters, clean=False, book_key=key)
        return _download(stream, row, fmt, "utf-8")
