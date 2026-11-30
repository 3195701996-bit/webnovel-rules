"""Read-only inventory and comparison of downloaded manga pages."""
import hashlib
import json
import os
import re
import stat
import time
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote

from server.state import _is_manga_image_file, manga_source_aliases


def _chapters(root, source, comic, legacy):
    base = Path(root) / source / comic
    if Path(root).is_symlink() or base.is_symlink() or base.parent.is_symlink() or not base.is_dir():
        return
    metadata = {}
    book = comic
    manifest = base / '_info.json'
    if manifest.is_file() and not manifest.is_symlink():
        try:
            info = json.loads(manifest.read_bytes())
            if not isinstance(info, dict):
                raise TypeError('invalid manga manifest')
            book = str(info.get("title") or info.get("name") or comic)
            chapters = info['chapters']
            if not isinstance(chapters, list):
                raise TypeError('invalid chapter index')
        except (OSError, ValueError, KeyError, TypeError, RecursionError):
            yield None, '', '', ''
            chapters = []
        for row in chapters:
            if isinstance(row, dict) and row.get('id'):
                key = str(row['id'])
                metadata[key] = str(row.get('name') or key)
    for directory in sorted(base.iterdir()):
        key = directory.name
        if (key.startswith('.') or '..' in key or key.endswith('.repair_old')
                or directory.is_symlink() or not directory.is_dir()):
            continue
        if not legacy or key in metadata:
            yield directory, key, metadata.get(key, key), book


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _digest(path, signature):
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    with os.fdopen(fd, 'rb') as stream:
        return stream_digest(stream, path, signature)


def digest_updates(stream, path, signature, snapshot=None):
    """Yield a heartbeat on long reads and the final digest of a stable file."""
    if _stamp(os.fstat(stream.fileno())) != signature:
        return
    digest = hashlib.sha256()
    last_update = time.monotonic()
    while block := stream.read(256 * 1024):
        digest.update(block)
        if snapshot is not None:
            snapshot.write(block)
        if time.monotonic() - last_update >= .35:
            yield None
            last_update = time.monotonic()
    if _stamp(os.fstat(stream.fileno())) == signature and _stamp(path.lstat()) == signature:
        yield digest.hexdigest()


def stream_digest(stream, path, signature, snapshot=None):
    return next((value for value in digest_updates(stream, path, signature, snapshot) if value), None)


@dataclass(frozen=True)
class LocalPage:
    path: Path
    signature: tuple
    variant: str
    chapter: str
    name: str
    index: int
    title: str

    def location(self, comic):
        return dict(chapter=self.chapter, name=self.name, page=self.index + 1,
                    image='/api/manga/{}/{}/chapter/{}/img/{}?catalog=local'.format(
                        quote(self.variant, safe=''), quote(comic, safe=''), quote(self.chapter, safe=''), self.index))


def page_files(source, comic, downloads, cache):
    """Keep the first permanent copy of each logical page; exclude ordinary reading caches."""
    seen = set()
    variants = (source, *(v for v in manga_source_aliases(source) if v != source))
    for root, legacy in ((downloads, False), (cache, True)):
        for variant in variants:
            try:
                for directory, chapter, name, title in _chapters(root, variant, comic, legacy):
                    if directory is None:
                        yield None
                        continue
                    try:
                        for path in sorted(directory.iterdir()):
                            match = re.fullmatch(r'([0-9]{1,9})\.[^.]+', path.name)
                            if not match:
                                continue
                            index = int(match[1])
                            key = (chapter, index)
                            if key in seen:
                                continue
                            try:
                                st = path.lstat()
                                if not stat.S_ISREG(st.st_mode) or not _is_manga_image_file(path):
                                    continue
                                seen.add(key)
                                yield LocalPage(path, _stamp(st), variant, chapter, name, index, title)
                            except OSError:
                                yield None
                    except OSError:
                        yield None
            except (OSError, ValueError, AttributeError, TypeError):
                yield None


def scan(source, comic, downloads, cache):
    """Stream progress and bounded result chunks. Closing the iterator ends the scan."""
    sizes = defaultdict(list)
    skipped = pages = 0
    last_update = time.monotonic()
    yield dict(event='inventory', pages=0)
    for page in page_files(source, comic, downloads, cache):
        if page is None:
            skipped += 1
        else:
            sizes[page.signature[2]].append(page)
            pages += 1
        if time.monotonic() - last_update >= .35:
            yield dict(event='inventory', pages=pages)
            last_update = time.monotonic()
    total = sum(len(batch) for batch in sizes.values() if len(batch) > 1)
    checked = 0
    found = 0
    yield dict(event='compare', checked=0, total=total)
    for batch in sizes.values():
        if len(batch) < 2:
            continue
        matches = defaultdict(list)
        for page in batch:
            try:
                digest = _digest(page.path, page.signature)
            except OSError:
                digest = None
            if digest:
                matches[digest].append(page.location(comic))
            else:
                skipped += 1
            checked += 1
            if time.monotonic() - last_update >= .35:
                yield dict(event='compare', checked=checked, total=total)
                last_update = time.monotonic()
        for digest, locations in matches.items():
            if len(locations) < 2:
                continue
            found += 1
            for offset in range(0, len(locations), 40):
                yield dict(event='match', digest=digest, locations=locations[offset:offset+40])
    yield dict(event='done', pages=pages, hashed=checked, groups=found, skipped=skipped)
