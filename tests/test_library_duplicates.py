"""Library-wide exact byte comparisons across distinct editions."""
import hashlib
import json
from contextlib import closing

import pytest

from server import library_duplicates as duplicates


def image(root, source, book, chapter, index, data):
    directory = root / source / book / chapter
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f'{index:04}.gif'
    path.write_bytes(data)
    return path


def manifest(root, source, book, chapters):
    (root / source / book / '_info.json').write_text(json.dumps({
        'title': '勘测图册', 'chapters': [{'id': ch, 'name': '复测页'} for ch in chapters]
    }))


def test_catalog_compares_distinct_editions_and_previews_only_current_bytes(tmp_path, monkeypatch):
    from app import app
    from server import manga_api

    down, cache = tmp_path / 'downloads', tmp_path / 'cache'
    a, b = (b'GIF89a' + letter * 200 for letter in (b'A', b'B'))
    novel = tmp_path / 'books'
    # Same names, distinct identities. The default and web CopyManga transports share one work.
    x = image(down, 'copymanga', '甲', 'a', 0, a)
    image(down, 'copymanga_web', '甲', 'a', 0, b)
    image(cache, 'copymanga', '甲', 'not-downloaded', 0, b)
    image(cache, 'surveyor', '甲', '乙', 20, a)
    image(cache, 'surveyor', '甲', '乙', 21, b)
    image(cache, 'surveyor', '甲', '乙', 22, b)
    manifest(cache, 'surveyor', '甲', ['乙'])
    manifest(down, 'copymanga', '甲', ['a'])
    image(down, 'surveyor', 'private.repair_old', 's', 0, b)
    (x.parent / '0042.gif').symlink_to(x)
    monkeypatch.setattr(manga_api, 'MANGA_DOWNLOADS_DIR', str(down))
    monkeypatch.setattr(manga_api, 'MANGA_CACHE_DIR', str(cache))
    monkeypatch.setattr(manga_api, '_work_read_adapter', lambda *_: pytest.fail('source adapter called'))

    records = list(duplicates.scan('pages', novel, down, cache))
    done = records[-1]
    assert done == {'event': 'done', 'files': 4, 'groups': 1, 'skipped': 0, 'hashed': 4}
    group, = [r for r in records if r['event'] == 'match']
    assert group['digest'] == hashlib.sha256(a).hexdigest()
    positions = {(r['source'], r['chapter'], r['page']): r for r in group['locations']}
    assert positions.keys() == {('copymanga', 'a', 1), ('surveyor', '乙', 21)}
    client = app.test_client()
    for loc in positions.values():
        assert loc['name'] == '复测页' and loc['title'] == '勘测图册'
        response = client.get(loc['image'])
        assert response.data == a and response.content_type == 'image/gif'
        response.close()
    url = positions[('copymanga', 'a', 1)]['image']
    with closing(client.get(url, buffered=False)) as pending:
        x.write_bytes(b)
        assert pending.data == a
    assert client.get(url).status_code == 409
    assert client.get(positions[('surveyor', '乙', 21)]['image']).data == a
    manifest(cache, 'surveyor', '甲', [])
    assert client.get(positions[('surveyor', '乙', 21)]['image']).status_code == 409


def test_only_cross_work_size_candidates_are_hashed_and_verification_notices_changes(tmp_path):
    a, b = (b'GIF89a' + bytes([v]) * 100 for v in (1, 2))
    for i in range(3):
        image(tmp_path, 's', 'one', 'c', i, a + b)
    image(tmp_path, 's', 'one', 'c', 3, a)
    changed = image(tmp_path, 's', 'two', 'c', 0, b)
    with closing(duplicates.scan('pages', tmp_path/'books', tmp_path, tmp_path/'cache')) as events:
        assert next(events)['event'] == 'inventory'
        assert next(events) == {'event': 'compare', 'total': 2, 'checked': 0}
        changed.write_bytes(a)  # same size: never credit a stale inventory or mutated page
        assert list(events)[-1] == {'event': 'done', 'files': 5, 'hashed': 2, 'skipped': 1, 'groups': 0}


def test_exhausting_and_abandoning_stream_releases_slots_and_removes_index(tmp_path, monkeypatch):
    from app import app
    from server import manga_api
    temp = tmp_path/'spool'
    temp.mkdir()
    monkeypatch.setattr(duplicates.tempfile, 'tempdir', str(temp))
    monkeypatch.setattr(manga_api, 'MANGA_DOWNLOADS_DIR', str(tmp_path/'downloads'))
    monkeypatch.setattr(manga_api, 'MANGA_CACHE_DIR', str(tmp_path/'cache'))
    client = app.test_client()
    def request():
        return client.get('/api/library/duplicates?kind=pages', buffered=False)
    with closing(request()) as first, closing(request()) as second:
        assert second.status_code == 200
        data = iter(first.response)
        assert b'inventory' in next(data) and b'compare' in next(data)
        assert list(temp.iterdir())
        with closing(request()) as third:
            assert b'"error"' in third.data
    assert not list(temp.iterdir())
    with closing(request()) as final:
        assert b'"done"' in final.data
    assert client.get('/api/library/duplicates?kind=invalid').status_code == 400


def test_prefixed_folder_and_damaged_manifest_do_not_hide_other_permanent_pages(tmp_path):
    data = b'GIF89a' + b'A' * 200
    downloads, cache = tmp_path / 'downloads', tmp_path / 'cache'
    image(downloads, 'jm', '123456', 'first', 0, data)
    image(downloads, 'jm', 'JM123456', 'first', 0, data)
    image(downloads, 'jm', 'JM123456', 'more', 0, data)
    image(downloads, 'survey', 'reference', 'legend', 0, data)
    (downloads / 'survey' / 'reference' / '_info.json').write_text('[]')
    records = list(duplicates.scan('pages', tmp_path / 'books', downloads, cache))
    assert records[-1] == {'event': 'done', 'files': 3, 'hashed': 3, 'skipped': 1, 'groups': 1}
    group, = [item for item in records if item['event'] == 'match']
    rows = group['locations']
    assert {(row['comic'], row['chapter']) for row in rows} == {
        ('123456', 'first'), ('123456', 'more'), ('reference', 'legend')}
    retained, = [row for row in rows if row['chapter'] == 'more']
    assert '/jm/JM123456/' in retained['image']
