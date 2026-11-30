"""Inspect identical files in distinct local library works without touching their contents."""
import json
import os
import re
import sqlite3
import stat
import tempfile
import time
from contextlib import closing
from itertools import groupby
from pathlib import Path
from urllib.parse import urlencode

from server import manga_duplicates, manga_metadata, state
from server.library_originals import open_library_file, original_files


def _public_directory(path):
    name = path.name
    return (not name.startswith('.') and '..' not in name and not name.endswith('.repair_old')
            and state._SAFE_SEG_RE.fullmatch(name) and not path.is_symlink() and path.is_dir())


def _editions(downloads, cache):
    editions = {}
    for root in (downloads, cache):
        if root.is_symlink() or not root.is_dir():
            continue
        try:
            for source in sorted(root.iterdir()):
                if not _public_directory(source):
                    continue
                try:
                    for book in sorted(source.iterdir()):
                        if not _public_directory(book):
                            continue
                        identity = manga_metadata.identity(source.name, book.name)
                        editions.setdefault(identity, set()).add(book.name)
                except OSError:
                    yield None
        except OSError:
            yield None
    yield from editions.items()


def _pages(downloads, cache):
    overrides = manga_metadata.collection_values()
    for edition in _editions(downloads, cache):
        if edition is None:
            yield None
            continue
        (source, comic), folders = edition
        label = overrides(source, comic)['title']
        positions = set()
        # Some older JM installations keep both the prefixed and numeric folder.
        for folder in sorted(folders, key=lambda value: (value != comic, value)):
            for page in manga_duplicates.page_files(source, folder, downloads, cache):
                if page is None or not state._SAFE_SEG_RE.fullmatch(page.chapter):
                    yield None
                    continue
                if len(folders) > 1:
                    position = (page.chapter, page.index)
                    if position in positions:
                        continue
                    positions.add(position)
                location = page.location(folder)
                location.update(kind='manga', title=label or page.title, source=source, comic=comic)
                # Bind preview to this exact copy, even if a repair replaces the current reader replica.
                store = 'downloads' if downloads in page.path.parents else 'cache'
                location['image'] += '&' + urlencode({'store': store, 'filename': page.path.name})
                yield page.path, page.signature, location


def _originals(books, downloads):
    for path, location in original_files(books, downloads):
        if path is not None:
            try:
                st = path.lstat()
                if stat.S_ISREG(st.st_mode) and st.st_size:
                    yield path, manga_duplicates._stamp(st), location
                    continue
            except OSError:
                pass
        yield None


def scan(kind, books, downloads, cache):
    """Use a disposable disk index; a large library need not fit in Python's heap."""
    roots = sorted(map(Path, (books, downloads, cache)), key=lambda path: len(path.parts), reverse=True)
    files = hashed = skipped = groups = 0
    yield {'event': 'inventory', 'files': 0}
    last_update = time.monotonic()
    inventory = (_pages(Path(downloads), Path(cache)) if kind == 'pages'
                 else _originals(Path(books), Path(downloads)))
    # The Android runtime supplies a writable temp directory via tempfile.
    with tempfile.TemporaryDirectory(prefix='wn-compare-') as temp, closing(
            sqlite3.connect(os.path.join(temp, 'inventory.db'))) as db:
        db.execute('CREATE TABLE files (size INTEGER, work TEXT, path TEXT, stamp TEXT, loc TEXT, digest TEXT)')
        for record in inventory:
            if record is None:
                skipped += 1
            else:
                path, stamp, loc = record
                identity = (['novel', loc['key']] if loc['kind'] == 'novel' else
                            ['manga', *manga_metadata.identity(loc['source'], loc['comic'])])
                db.execute('INSERT INTO files VALUES (?,?,?,?,?,NULL)',
                           (stamp[2], json.dumps(identity), os.fspath(path), json.dumps(stamp),
                            json.dumps(loc, ensure_ascii=False)))
                files += 1
            if time.monotonic() - last_update >= .35:
                yield {'event': 'inventory', 'files': files}
                last_update = time.monotonic()
        db.execute('CREATE INDEX size_work ON files(size, work)')
        db.execute('CREATE TABLE candidates AS SELECT size FROM files GROUP BY size HAVING MIN(work) <> MAX(work)')
        where = 'FROM files WHERE size IN (SELECT size FROM candidates)'
        total, = db.execute('SELECT COUNT(*) ' + where).fetchone()
        yield {'event': 'compare', 'checked': 0, 'total': total}
        for rowid, path, signature in db.execute('SELECT rowid, path, stamp ' + where):
            digest = None
            try:
                path = Path(path)
                root = next(root for root in roots if path.is_relative_to(root))
                with open_library_file(root, path) as stream:
                    for value in manga_duplicates.digest_updates(stream, path, tuple(json.loads(signature))):
                        if value is None:
                            yield {'event': 'compare', 'checked': hashed, 'total': total}
                            last_update = time.monotonic()
                        else:
                            digest = value
            except OSError:
                digest = None
            if digest:
                db.execute('UPDATE files SET digest=? WHERE rowid=?', (digest, rowid))
            else:
                skipped += 1
            hashed += 1
            if time.monotonic() - last_update >= .35:
                yield {'event': 'compare', 'checked': hashed, 'total': total}
                last_update = time.monotonic()

        db.execute('CREATE INDEX hash_work ON files(digest, work) WHERE digest IS NOT NULL')
        rows = db.execute("""SELECT digest, loc FROM files WHERE digest IN (
            SELECT digest FROM files WHERE digest IS NOT NULL GROUP BY digest HAVING MIN(work) <> MAX(work)
        ) ORDER BY digest, rowid""")
        for digest, occurrences in groupby(rows, key=lambda row: row[0]):
            groups += 1
            chunk = []
            for _, value in occurrences:
                loc = json.loads(value)
                if 'image' in loc:
                    loc['image'] += '&sha256=' + digest
                chunk.append(loc)
                if len(chunk) == 40:
                    yield {'event': 'match', 'digest': digest, 'locations': chunk}
                    chunk = []
            if chunk:
                yield {'event': 'match', 'digest': digest, 'locations': chunk}
    yield {'event': 'done', 'files': files, 'hashed': hashed, 'groups': groups, 'skipped': skipped}


def open_preview(root, source, comic, chapter, index, name, digest, legacy):
    """Read exactly the inventory occurrence and reject a changed or retired page."""
    match = re.fullmatch(r'([0-9]{1,9})\.(jpg|jpeg|png|gif|webp|avif)', name, re.IGNORECASE)
    if not match or int(match[1]) != index or not re.fullmatch('[0-9a-f]{64}', digest):
        return None
    root = Path(root)
    base = root / source / comic
    directory = base / chapter
    if (root.is_symlink() or not all(_public_directory(path) for path in (base.parent, base, directory))):
        return None
    if legacy:
        manifest = base / '_info.json'
        with open_library_file(root, manifest) as stream:
            info = json.load(stream)
        chapters = info.get('chapters') if isinstance(info, dict) else None
        if not isinstance(chapters, list) or not any(
                isinstance(row, dict) and str(row.get('id')) == chapter for row in chapters):
            return None
    path = directory / name
    st = path.lstat()
    if not stat.S_ISREG(st.st_mode):
        return None
    # A reader may repair a page while the HTTP response is being consumed.
    # Serve the exact bytes we checked, even if the producer overwrites in place.
    snapshot = tempfile.SpooledTemporaryFile(max_size=1 << 20)  # noqa: SIM115 - successful response owns this file
    try:
        with open_library_file(root, path) as stream:
            actual = manga_duplicates.stream_digest(stream, path, manga_duplicates._stamp(st), snapshot)
        if actual == digest:
            snapshot.seek(0)
            return snapshot
    except BaseException:
        snapshot.close()
        raise
    snapshot.close()
    return None
