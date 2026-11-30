"""Read-only inventory of whole-edition files for the library duplicate scan."""

import json
import os
import re
import stat
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath

from engine.book_transfer import MAX_MANIFEST
from engine.manga.local_cbz import SOURCE as CBZ_SOURCE

_DIRECTORY_FDS = (hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY")
                  and os.open in os.supports_dir_fd and os.scandir in os.supports_fd)


def _reparse(st):
    # Windows junctions can be directories under lstat.
    return getattr(st, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT


@dataclass
class _Directory:
    path: Path
    fd: int | None
    ancestors: tuple[tuple[Path, os.stat_result], ...]

    def check(self):
        for path, before in self.ancestors:
            current = path.lstat()
            if not stat.S_ISDIR(current.st_mode) or _reparse(current) or not os.path.samestat(current, before):
                raise OSError("library directory changed during access")

    def open(self, name, flags):
        if self.fd is None:
            return os.open(self.path / name, flags)
        return os.open(name, flags, dir_fd=self.fd)


@contextmanager
def _directory(path, parent=None):
    # The OS may alias the parent of the configured root (e.g. macOS /var).
    if parent is not None:
        parent.check()
    before = path.lstat()
    if not stat.S_ISDIR(before.st_mode) or _reparse(before):
        raise OSError("expected a library directory")
    with ExitStack() as handles:
        fd = None
        if _DIRECTORY_FDS:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
            fd = os.open(path, flags) if parent is None else parent.open(path.name, flags)
            handles.callback(os.close, fd)
            if not os.path.samestat(before, os.fstat(fd)):
                raise OSError("library directory replaced during open")
        ancestors = parent.ancestors if parent else ()
        directory = _Directory(path, fd, (*ancestors, (path, before)))
        directory.check()
        yield directory


@contextmanager
def _regular(directory, name):
    path = directory.path / name
    directory.check()
    before = path.lstat()
    if not stat.S_ISREG(before.st_mode) or _reparse(before):
        raise OSError("expected a regular library file")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = directory.open(name, flags | getattr(os, "O_NOFOLLOW", 0))
    try:
        current = os.fstat(fd)
        if not stat.S_ISREG(current.st_mode) or not os.path.samestat(before, current):
            raise OSError("library file changed during open")
        directory.check()
        attached = path.lstat()
        if _reparse(attached) or not os.path.samestat(current, attached):
            raise OSError("library file replaced during open")
        yield fd, current.st_size
        directory.check()
        after = path.lstat()
        if _reparse(after) or not os.path.samestat(current, after):
            raise OSError("library file replaced during access")
    finally:
        os.close(fd)


@contextmanager
def open_library_file(root, path):
    """Open an inventory path or root-relative filename for binary reading.

    Symlinks, reparse points, escape attempts and replacements raise OSError.
    Identity checks on context exit cover the caller's read. The descriptor is
    owned by this context; callers doing a size/SHA pass can fstat it directly.
    """
    root, path = Path(root), Path(path)
    try:
        parts = path.relative_to(root.absolute() if path.is_absolute() else root).parts
    except ValueError:
        if path.anchor:
            raise OSError("file outside library root") from None
        parts = path.parts
    if not parts or ".." in parts or any(Path(part).anchor for part in parts):
        raise OSError("invalid library path")
    with ExitStack() as handles:
        folder = handles.enter_context(_directory(root))
        for name in parts[:-1]:
            folder = handles.enter_context(_directory(folder.path / name, folder))
        fd, _ = handles.enter_context(_regular(folder, parts[-1]))
        with open(fd, "rb", closefd=False) as stream:
            yield stream


def _manifest(parent, name):
    with _regular(parent, name) as (fd, size):
        if size > MAX_MANIFEST:
            raise ValueError("library manifest too large")
        with open(fd, "rb", closefd=False) as stream:
            raw = stream.read(size + 1)
        if len(raw) != size:
            raise ValueError("library manifest changed during inventory")
    record = json.loads(raw)
    if not isinstance(record, dict):
        raise TypeError("invalid library manifest")
    return record


def _labels(title, filename, stored_name):
    # Old metadata can contain the uploader's entire Windows or POSIX path.
    name = (PureWindowsPath(filename).name
            if isinstance(filename, str) and "://" not in filename else "")
    if not name.strip() or name in (".", "..") or not name.isprintable() or "?" in name:
        name = stored_name
    if (not isinstance(title, str) or not title.strip() or not title.isprintable()
            or "/" in title or "\\" in title):
        title = Path(name).stem
    return {"title": title.strip()[:300], "filename": name[:300]}


def _novel(key, state):
    book = state.get("book")
    if not isinstance(book, dict):
        raise TypeError("invalid book record")
    if "local_import" in state:
        imported = state["local_import"]
        if not isinstance(imported, dict) or imported.get("format") not in ("txt", "epub"):
            raise ValueError("invalid import record")
        stored = "original." + imported["format"]
        labels = _labels(book.get("name"), imported.get("filename"), stored)
    else:
        # A damaged import must never acquire its regenerated TXT as an original.
        url = book.get("book_url")
        if (re.fullmatch(r"local_[0-9a-f]{64}", key)
                or (book.get("source_uid") == "local" and not url)
                or (isinstance(url, str) and url.startswith("urn:webnovel:local:"))):
            raise ValueError("missing import record")
        chapters = state.get("chapters")
        if not isinstance(chapters, list) or not chapters or not all(
            isinstance(ch, dict) and any(isinstance(ch.get(k), str) and ch[k] for k in ("name", "url"))
            for ch in chapters
        ):
            raise ValueError("missing book catalog")
        stored = "book.txt"
        labels = _labels(book.get("name") or key, stored, stored)
        labels["file_role"] = "compiled"
    return stored, dict(kind="novel", key=key, **labels)


def _manga(key, info):
    chapters = info.get("chapters", [])
    if not isinstance(chapters, list) or not all(isinstance(ch, dict) for ch in chapters):
        raise ValueError("invalid comic chapters")
    comic_id = info.get("comic_id", key if chapters else "")
    if info.get("source", CBZ_SOURCE) != CBZ_SOURCE or not isinstance(comic_id, str) or not comic_id:
        raise ValueError("invalid local comic catalog")
    stored = "original.cbz"
    labels = _labels(info.get("title"), info.get("filename"), stored)
    return stored, dict(kind="manga", source=CBZ_SOURCE, comic=key, **labels)


def _editions(root, manifest, describe, source=None):
    try:
        with ExitStack() as handles:
            parent = handles.enter_context(_directory(root))
            if source is not None:
                parent = handles.enter_context(_directory(root / source, parent))
            entries = handles.enter_context(os.scandir(parent.path if parent.fd is None else parent.fd))
            for entry in entries:
                key = entry.name
                if (key.startswith(".") or key.endswith((".repair_old", ".tmp", ".bak"))
                        or ".." in key or "\\" in key or not key.isprintable() or len(key) > 128):
                    continue
                try:
                    if entry.is_symlink():
                        yield None, None
                        continue
                    if not entry.is_dir(follow_symlinks=False):
                        continue
                    with _directory(parent.path / key, parent) as work:
                        stored, location = describe(key, _manifest(work, manifest))
                        try:
                            with _regular(work, stored):
                                pass  # Check readability without reading or hashing payload bytes.
                        except FileNotFoundError:
                            if location.get("file_role") == "compiled":
                                continue  # This optional export has never been built.
                            raise
                    yield work.path / stored, location
                except (OSError, ValueError, TypeError, RecursionError):
                    yield None, None
    except FileNotFoundError:
        return  # An unused library need not have created this root yet.
    except OSError:
        yield None, None


def original_files(books, downloads):
    """Yield (Path, public edition labels), or (None, None) for an unreadable entry.

    The directory key identifies the edition even after migration. Only the
    caller's size/hash pass compares contents. It must reopen the returned paths
    safely since a file or a directory can be replaced after inventory.
    """
    yield from _editions(Path(books), "_state.json", _novel)
    yield from _editions(Path(downloads), "_info.json", _manga, CBZ_SOURCE)
