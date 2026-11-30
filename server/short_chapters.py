"""Find readable chapters that fit a time budget, entirely from the local shelf."""
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import tempfile

from engine.app_utils import cache_key_of, file_fingerprint
from engine.novel_locations import chapter_name
from engine.reading_time import count_chapter_lines, estimate_seconds, image_markers
from server.state import load_book_state


# This derived, per-book cache contains counts only. The reader never needs it
# to open a book; removing a book removes its index with it.
_INDEX = "_reading_units_v1.json"
# Counting rules change independently of the on-disk record layout.
_COUNT_RULES = 2


def _stamp(st):
    return list(file_fingerprint(st))


def _read_counts(path, stamp, name, images):
    try:
        with path.open(encoding="utf-8") as stream:
            if _stamp(os.fstat(stream.fileno())) != stamp:
                return None
            chars, words = count_chapter_lines(stream, name, images)
            if _stamp(os.fstat(stream.fileno())) != stamp:
                return None
            return [chars, words]
    except UnicodeError:
        # A bad file can be retried when its fingerprint changes.
        return [0, 0]
    except OSError:
        return None


def _load_index(path):
    try:
        if not path.is_symlink():
            with path.open(encoding="utf-8") as stream:
                saved = json.load(stream)
            if isinstance(saved, dict):
                return saved
    except (OSError, ValueError, RecursionError):
        pass
    return {}


def _save_index(path, records):
    # Write only inside an existing book. A concurrent delete must never
    # recreate the directory just to hold a derived index.
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8",
                                         prefix=".reading-units-", delete=False) as stream:
            tmp = stream.name
            json.dump(records, stream, separators=(",", ":"))
        os.replace(tmp, path)
    except OSError:
        pass  # Read-only shelves can still offer short chapters.
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _book_rows(directory, state, seconds_limit, cjk_cpm, wpm):
    chapters = state.get("chapters") or []
    if not isinstance(chapters, list):
        return
    book = state.get("book")
    title = (book.get("name") if isinstance(book, dict) else None) or directory.name
    if not isinstance(title, str):
        title = directory.name
    entries = []
    for idx, chapter in enumerate(chapters, 1):
        if not isinstance(chapter, dict):
            continue
        url = chapter.get("url")
        if isinstance(url, str) and url:
            entries.append((idx, chapter, url, cache_key_of(url)))
    # Old caches use a 60-character filename key. Two distinct URLs sharing
    # that filename cannot be matched to a body reliably, even with different ordinals.
    keys = Counter(row[3] for row in entries)
    index_path = directory / _INDEX
    previous = _load_index(index_path)
    current = {}
    for idx, chapter, url, key in entries:
        if keys[key] != 1:
            continue
        path = directory / (key + ".cache")
        try:
            st = path.lstat()
        except OSError:
            continue
        if not stat.S_ISREG(st.st_mode) or not st.st_size:
            continue
        name = chapter_name(chapter, idx)
        images = image_markers(chapter)
        stamp = _stamp(st)
        metadata = json.dumps([url, name, sorted(images)], ensure_ascii=False, separators=(",", ":"))
        signature = [_COUNT_RULES, *stamp, sha256(metadata.encode()).hexdigest()]
        old = previous.get(key)
        if (isinstance(old, list) and len(old) == 3 and old[0] == signature
                and all(type(v) is int and v >= 0 for v in old[1:])):
            counts = old[1:]
        else:
            counts = _read_counts(path, stamp, name, images)
            if counts is None:
                continue
        current[key] = [signature, *counts]
        seconds = estimate_seconds(counts, cjk_cpm, wpm)
        if 0 < seconds <= seconds_limit:
            yield dict(book_key=directory.name, book_title=title, chapter_index=idx,
                       chapter_title=name, chapter_id=url, seconds=seconds)
    if current != previous:
        _save_index(index_path, current)


def search(books_dir, minutes, cjk_cpm, wpm, page, limit):
    items = []
    root = Path(books_dir)
    if root.is_dir():
        for book in root.iterdir():
            if (book.name.startswith(".") or ".." in book.name or "\\" in book.name or len(book.name) > 128
                    or book.is_symlink() or not book.is_dir()):
                continue
            path = book / "_state.json"
            if path.is_symlink():
                continue
            state = load_book_state(str(path))
            if isinstance(state, dict):
                items.extend(_book_rows(book, state, minutes * 60, cjk_cpm, wpm))
    items.sort(key=lambda row: (row["seconds"], row["book_title"], row["book_key"], row["chapter_index"]))
    start = (page - 1) * limit
    return dict(items=items[start:start + limit], total=len(items), page=page, limit=limit)
