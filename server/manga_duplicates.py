"""Read-only comparison of downloaded pages in one edition."""
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import time
from urllib.parse import quote

from server.state import _is_manga_image_file, manga_source_aliases


def _chapters(root, source, comic, legacy):
    base = Path(root) / source / comic
    if base.is_symlink() or base.parent.is_symlink() or not base.is_dir():
        return
    metadata = {}
    manifest = base / '_info.json'
    if manifest.is_file() and not manifest.is_symlink():
        try:
            info = json.loads(manifest.read_bytes())
            chapters = info['chapters']
            if not isinstance(chapters, list):
                raise ValueError('invalid chapter index')
        except (OSError, ValueError, KeyError, TypeError):
            yield None, '', ''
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
            yield directory, key, metadata.get(key, key)


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns


def _digest(path, signature):
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0))
    with os.fdopen(fd, 'rb') as stream:
        if _stamp(os.fstat(fd)) != signature:
            return None
        digest = hashlib.sha256()
        while block := stream.read(256 * 1024):
            digest.update(block)
        if _stamp(os.fstat(fd)) == signature and _stamp(path.lstat()) == signature:
            return digest.hexdigest()


def scan(source, comic, downloads, cache):
    """Stream progress and bounded result chunks. Closing the iterator ends the scan."""
    sizes = defaultdict(list)
    seen = set()
    variants = (source, *(v for v in manga_source_aliases(source) if v != source))
    skipped = 0
    last_update = time.monotonic()
    yield dict(event='inventory', pages=0)
    for root, legacy in ((downloads, False), (cache, True)):
        for variant in variants:
            try:
                for directory, chapter, title in _chapters(root, variant, comic, legacy):
                    if directory is None:
                        skipped += 1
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
                                sizes[st.st_size].append((path, _stamp(st), chapter, title, index, variant))
                                seen.add(key)
                            except OSError:
                                skipped += 1
                            if time.monotonic() - last_update >= .35:
                                yield dict(event='inventory', pages=len(seen))
                                last_update = time.monotonic()
                    except OSError:
                        skipped += 1
            except (OSError, ValueError, AttributeError, TypeError):
                skipped += 1
    total = sum(len(batch) for batch in sizes.values() if len(batch) > 1)
    checked = 0
    found = 0
    yield dict(event='compare', checked=0, total=total)
    for batch in sizes.values():
        if len(batch) < 2:
            continue
        matches = defaultdict(list)
        for path, signature, chapter, title, index, variant in batch:
            try:
                digest = _digest(path, signature)
            except OSError:
                digest = None
            if digest:
                matches[digest].append(dict(chapter=chapter, name=title, page=index + 1,
                    image='/api/manga/{}/{}/chapter/{}/img/{}?catalog=local'.format(
                        quote(variant, safe=''), quote(comic, safe=''), quote(chapter, safe=''), index)))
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
    yield dict(event='done', pages=len(seen), hashed=checked, groups=found, skipped=skipped)
