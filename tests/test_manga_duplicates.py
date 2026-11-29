import hashlib
import json

from server import manga_duplicates as dup


def test_local_comparison_exact_bytes_and_legacy_scope(tmp_path):
    downs, cache = tmp_path / 'downloads', tmp_path / 'cache'
    src = 'copymanga'
    def page(root, variant, chapter, index, content):
        path = root / variant / 'one' / chapter / index
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path
    a = b'GIF89a' + b'A' * 128
    b = b'GIF89a' + b'B' * 128
    target = page(downs, src, 'a', '0000.gif', a)
    page(downs, src, 'a', '0001.gif', b)
    page(downs, 'copymanga_web', 'a', '00000.gif', a)
    page(cache, src, 'legacy', '02.gif', a)
    page(cache, src, 'temporary', '0000.gif', a)
    page(downs, src, 'a.repair_old', '0000.gif', a)
    page(downs, src, 'a', '0004.gif', b'unsupported')
    page(downs, src, 'a', '0005.gif', b'GIF89a' + b'Z'*129)
    (target.parent / '0007.gif').symlink_to(target)
    (cache / src / 'one' / '_info.json').write_text(json.dumps({'chapters':[{'name':'旧话','id':'legacy'}]}))
    (downs / src / 'one' / '_info.json').write_text('{broken')
    rows = list(dup.scan(src, 'one', downs, cache))
    assert rows[-1] == dict(event='done',pages=4,hashed=3,groups=1,skipped=1)
    result, = [r for r in rows if r['event'] == 'match']
    assert result['digest'] == hashlib.sha256(a).hexdigest()
    assert [(r['name'],r['page']) for r in result['locations']] == [('a',1),('旧话',3)]


def test_stream_closes_and_changed_image_is_excluded(tmp_path):
    dir_ = tmp_path / 's' / 'c' / 'ch'
    dir_.mkdir(parents=True)
    for i in range(2):
        (dir_ / f'{i}.gif').write_bytes(b'GIF89a' + b'X'*20)
    reader = dup.scan('s','c', tmp_path, tmp_path/'cache')
    next(reader)
    assert next(reader)['event'] == 'compare'
    (dir_ / '1.gif').write_bytes(b'GIF89a' + b'Y'*20)
    assert list(reader)[-1] == dict(event='done',pages=2,hashed=2,groups=0,skipped=1)
    from app import app
    client = app.test_client()
    for _ in range(6):
        response = client.get('/api/manga/s/c/duplicate-pages', buffered=False)
        assert response.status_code == 200
        assert b'inventory' in next(iter(response.response))
        response.close()


def test_repeated_cover_across_large_batch_keeps_every_location(tmp_path):
    pages = tmp_path / 's' / 'comic' / '合集'
    pages.mkdir(parents=True)
    for i in range(121):
        (pages / f'{i:04}.gif').write_bytes(b'GIF89a' + b'X'*20)
    rows = list(dup.scan('s', 'comic', tmp_path, tmp_path/'cache'))
    chunks = [row for row in rows if row['event'] == 'match']
    assert [len(row['locations']) for row in chunks] == [40,40,40,1]
    assert rows[-1] == dict(event='done', pages=121, hashed=121, groups=1, skipped=0)
    assert [loc['page'] for row in chunks for loc in row['locations']] == list(range(1,122))
    assert all('%E5%90%88%E9%9B%86' in loc['image'] for row in chunks for loc in row['locations'])
