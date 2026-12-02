"""Compare a bounded tail of the source catalog with the reader's saved edition."""
from collections import Counter
import hashlib
from pathlib import Path

from .app_utils import cache_key_of, file_fingerprint, update_json
from .novel_locations import chapter_text, visible_lines
from .txt_catalog import catalog_change


class ReviewUnavailable(ValueError):
    """A reader-facing diagnostic without paths or upstream error text."""


def _excerpt(old, new):
    """Show the first differing passage even when the changed sentence is deep in a long paragraph."""
    prefix = 0
    while prefix < min(len(old), len(new)) and old[prefix] == new[prefix]:
        prefix += 1
    start = max(0, prefix - 36)

    def clip(text):
        return ('…' if start else '') + text[start:prefix + 100] + ('…' if len(text) > prefix + 100 else '')

    return dict(before=clip(old), after=clip(new))


def review(directory, state, crawler, limit, catalog_stamp):
    directory = Path(directory)
    catalog_file = directory / '_state.json'
    local = {c['url']: c for c in state['chapters'] if c.get('url')}
    local_keys = Counter(cache_key_of(c['url']) for c in state['chapters'] if c.get('url'))
    try:
        book = crawler.get_book(state['book']['book_url'], deadline=15)
        catalog = crawler.get_toc(book, deadline=35)
    except Exception as exc:
        raise ReviewUnavailable('暂时无法读取书源目录，请稍后重试') from exc
    if not catalog or crawler.toc_truncated:
        raise ReviewUnavailable('源站目录不完整，请稍后重试')
    remote = {c['url']: c for c in catalog if c.get('url')}
    remote_keys = Counter(cache_key_of(c['url']) for c in catalog if c.get('url'))
    rows, observed, cache_stamps = [], {}, {}
    # An influx of new chapters must not displace the old chapters the reader asked to compare.
    saved = state['chapters']
    tail = list(enumerate(saved[-limit:], max(1, len(saved) - limit + 1)))
    tail.extend((index, row) for index, row in enumerate(catalog[-limit:], max(1, len(catalog) - limit + 1))
                if row.get('url') not in local)
    for ordinal, row in tail:
        url, name = row.get('url'), row.get('name') or f'第{ordinal}章'
        item = dict(name=name, index=ordinal)
        rows.append(item)
        if url and url in local and url not in remote:
            item.update(kind='unavailable', reason='原章节地址已不在书源目录中')
            continue
        if (not url or remote_keys[cache_key_of(url)] != 1
                or local_keys[cache_key_of(url)] != int(url in local)):
            item.update(kind='unavailable', reason='目录地址不唯一或缺失')
            continue
        if url not in local:
            item['kind'] = 'added'
            observed[url] = (item, 'added')
            continue
        cache = directory / (cache_key_of(url) + '.cache')
        if cache.is_symlink() or not cache.is_file():
            item.update(kind='unavailable', reason='本机没有可对照的正文')
            continue
        try:
            cache_stamps[cache] = file_fingerprint(cache.stat())
            original = cache.read_text(encoding='utf-8')
            old = '\n'.join(visible_lines(chapter_text(local[url].get('name') or name, original)))
            if not old:
                raise ValueError('empty local body')
            fetched = crawler.get_content(url, timeout=10, deadline=15)
            new = '\n'.join(visible_lines(chapter_text(remote[url].get('name') or name, fetched)))
            if not new:
                raise ValueError('empty source body')
        except Exception:
            item.update(kind='unavailable', reason='暂时无法核对，保留本地正文')
            continue
        if old == new:
            item['kind'] = 'same'
            observed[url] = (item, None)
        else:
            item.update(kind='revised', **_excerpt(old, new))
            observed[url] = (item, hashlib.sha256(new.encode()).hexdigest())

    def remember(seen):
        for url, (item, signature) in observed.items():
            if signature is None:
                seen.pop(url, None)
            else:
                item['first_seen'] = seen.get(url) != signature
                seen[url] = signature
        return seen

    with catalog_change(directory):
        for path, stamp in [(catalog_file, catalog_stamp), *cache_stamps.items()]:
            if path.is_symlink() or not path.is_file() or file_fingerprint(path.stat()) != stamp:
                raise ReviewUnavailable('本地目录或正文已变化，请重新复查')
        ledger = directory / '_recent_chapter_checks.json'
        if ledger.is_symlink():
            raise ReviewUnavailable('复查记录无法读取')
        if observed:
            update_json(str(ledger), remember, {}, require_mapping=True)
    counts = Counter(i['kind'] for i in rows if i.get('first_seen') or i['kind'] == 'unavailable')
    return dict(revised=counts['revised'], added=counts['added'], unavailable=counts['unavailable'],
                items=rows, limit=limit)
