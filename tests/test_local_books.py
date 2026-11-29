import io
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from engine.app_utils import cache_key_of
from engine.local_books import import_local_novel


@pytest.mark.parametrize('encoding', ['utf-8-sig', 'utf-16', 'gb18030'])
def test_local_import_reads_through_normal_book_endpoints(tmp_path, monkeypatch, encoding):
    import app
    import server.novel_api as api
    books = tmp_path / 'books'
    monkeypatch.setattr(api, 'BOOKS_DIR', str(books))
    client = app.app.test_client()
    raw = '卷前文字\n第一章 开始\n甲 <乙>。\n番外：来信\n信的正文。'.encode(encoding)
    response = client.post('/api/books/import?filename=test.txt', data=raw)
    assert response.status_code == 201
    key = response.get_json()['key']
    info = client.get('/api/books/' + key).get_json()
    assert info['local_import'] and info['done'] == 3
    assert [r['name'] for r in info['chapters']] == ['正文', '第一章 开始', '番外：来信']
    chapter = client.get(f'/api/books/{key}/chapter/2')
    assert '甲 <乙>。' in chapter.get_json()['content']
    assert client.post('/api/books/import?filename=renamed.txt', data=raw).get_json() == {
        'ok': True, 'created': False, 'key': key}
    second = client.post('/api/books/import?filename=test.txt', data='另一本书。'.encode())
    assert second.status_code == 201 and second.get_json()['key'] != key
    for method, endpoint in [(client.post, 'check-update'), (client.post, 'chapter/1'),
                             (client.get, 'metadata/preview')]:
        rejected = method(f'/api/books/{key}/{endpoint}')
        assert rejected.status_code == 409 and '本地文件' in rejected.get_json()['error']
    assert info['original_format'] == 'txt'
    original = client.get('/api/books/' + key + '/original')
    assert original.data == raw and original.content_length == len(raw)
    assert 'test.txt' in original.headers['Content-Disposition']
    original.close()
    (books / key / 'original.txt').write_bytes(b'changed')
    assert client.get('/api/books/' + key + '/original').status_code == 409


def test_parallel_import_and_failed_decode_are_atomic(tmp_path):
    books = tmp_path / 'books'
    raw = '第1卷 合集\n第一章 开始\n段落。\n尾声'.encode()
    def import_copy(_):
        return import_local_novel(books, '正文.txt', io.BytesIO(raw))
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(import_copy, range(4)))
    assert [r['created'] for r in results].count(True) == 1
    directory = books / results[0]['key']
    chapter, = json.loads((directory / '_state.json').read_text())['chapters']
    assert chapter['name'] == '第1卷 合集 · 第一章 开始'
    assert '尾声' in (directory / (cache_key_of(chapter['url']) + '.cache')).read_text()
    for invalid in [b'', b'bin\x00ary', b'\xff\xfe\x11', '第一章 开始\n'.encode()]:
        with pytest.raises(ValueError):
            import_local_novel(books, 'bad.txt', io.BytesIO(invalid))
    assert list(books.iterdir()) == [directory]
