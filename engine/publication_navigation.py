"""Map the publisher's page labels and landmarks onto the current local TOC."""

import re
from functools import lru_cache
from pathlib import Path

from .epub_import import _verified_archive
from .novel_locations import LocationError


def valid_target(entry):
    if not isinstance(entry, dict) or set(entry) != {'label', 'url', 'index', 'paragraph', 'revision'}:
        return False
    return (isinstance(entry['label'], str) and bool(entry['label'].strip())
            and isinstance(entry['url'], str) and bool(entry['url'])
            and type(entry['index']) is int and entry['index'] >= 1
            and type(entry['paragraph']) is int and entry['paragraph'] >= -1
            and isinstance(entry['revision'], str) and bool(re.fullmatch('[a-f0-9]{64}', entry['revision'])))


@lru_cache(maxsize=12)
def _legacy_index(original, digest, file_stamp):
    from .epub_import import read_publication_navigation

    with _verified_archive(original, digest, '原书导航') as archive:
        return read_publication_navigation(archive, digest)


def for_book(directory, state):
    imported = state.get('local_import')
    result = {'pages': [], 'landmarks': []}
    if not isinstance(imported, dict) or imported.get('format') != 'epub':
        return result
    stored = (state.get('book') or {}).get('publication_navigation')
    if not isinstance(stored, dict) or any(not isinstance(stored.get(k), list) for k in result):
        original = Path(directory) / 'original.epub'
        digest = imported.get('sha256')
        try:
            if not isinstance(digest, str) or not re.fullmatch('[a-f0-9]{64}', digest):
                raise ValueError('原件校验值无效')
            if original.is_symlink():
                raise ValueError('原件是符号链接')
            stamp = original.stat()
            if not original.is_file():
                raise ValueError('原件不是文件')
            stored = _legacy_index(original, digest, (stamp.st_ino, stamp.st_ctime_ns))
        except (ValueError, OSError) as exc:
            raise LocationError('无法从旧版导入的原件读取原书导航，仍可使用章节目录', 409) from exc

    if not any(stored.values()):
        return result
    # The published address follows the chapter URL through TOC edits. The
    # reader checks its revision against the loaded text before using the offset.
    indexes = {}
    for idx, chapter in enumerate(state.get('chapters') or [], 1):
        url = chapter.get('url')
        if url:
            indexes[url] = None if url in indexes else idx
    for kind in result:
        for entry in stored[kind]:
            if valid_target(entry) and (idx := indexes.get(entry['url'])):
                result[kind].append(dict(entry, index=idx))
    return result
