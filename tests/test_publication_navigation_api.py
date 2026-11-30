"""Exercise publisher navigation through import, local shelf and upgrade paths."""

import json

import pytest

from engine import publication_navigation
from test_epub_import import illustrated_epub


def annotated_book():
    nav = '''<html xmlns:epub="http://www.idpf.org/2007/ops"><body>
    <nav epub:type="toc"><ol>
      <li><a href="t.xhtml">序言</a></li><li><a href="end.xhtml">研究记录</a></li>
    </ol></nav><nav epub:type="page-list"><ol>
      <li><a href="t.xhtml#roman">xxii</a></li><li><a href="end.xhtml#p42">42</a></li>
    </ol></nav><nav epub:type="landmarks"><ol>
      <li><a epub:type="bodymatter" href="end.xhtml">正文起点</a></li>
      <li><a epub:type="bibliography" href="end.xhtml#refs">调查资料</a></li>
    </ol></nav></body></html>'''
    return illustrated_epub(extra={
        'Book/toc': nav,
        'Book/t.xhtml': '<html><body><h1>序言</h1><p id="roman">调查方法。</p></body></html>',
        'Book/end.xhtml': '<html><body><h1>研究记录</h1><p>第一年。</p>'
                          '<p>第二年。<span id="p42"/>追加调查。</p>'
                          '<p id="refs">参考文献。</p></body></html>',
    })


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    from app import app
    from server import novel_api
    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path))
    return app.test_client()


def import_file(shelf, name, data):
    result = shelf.post('/api/books/import', query_string={'filename': name}, data=data)
    assert result.status_code == 201, result.get_json()
    return result.get_json()['key']


def test_navigation_matches_chapter_endpoint_and_survives_reordered_catalog(shelf, tmp_path):
    key = import_file(shelf, '考察笔记.epub', annotated_book())
    base = '/api/books/' + key
    response = shelf.get(base + '/publication-navigation')
    assert response.status_code == 200 and response.cache_control.no_store
    before = response.json
    assert [(p['label'], p['index'], p['paragraph']) for p in before['pages']] == [
        ('xxii', 1, 0), ('42', 2, 1)]
    assert [(p['label'], p['index'], p['paragraph']) for p in before['landmarks']] == [
        ('正文起点', 2, -1), ('调查资料', 2, 2)]
    for p in before['pages'] + before['landmarks']:
        chapter = shelf.get(base + '/chapter/' + str(p['index'])).json
        assert (chapter['url'], chapter['revision']) == (p['url'], p['revision'])
    path = tmp_path / key / '_state.json'
    state = json.loads(path.read_bytes())
    state['chapters'].reverse()
    path.write_text(json.dumps(state), encoding='utf-8')
    (tmp_path / key / 'original.epub').unlink()
    after = shelf.get(base + '/publication-navigation').json
    assert after == {kind: [dict(p, index=3-p['index']) for p in entries] for kind, entries in before.items()}
    state['chapters'].append(state['chapters'][0])
    path.write_text(json.dumps(state), encoding='utf-8')
    unambiguous = shelf.get(base + '/publication-navigation').json
    assert [p['label'] for p in unambiguous['pages']] == ['xxii']
    assert unambiguous['landmarks'] == []


def test_existing_book_recovers_from_exact_original_without_modifying_shelf(shelf, tmp_path):
    raw = annotated_book()
    key = import_file(shelf, '记录.epub', raw)
    directory = tmp_path / key
    url = '/api/books/' + key + '/publication-navigation'
    expected = shelf.get(url).json
    path = directory / '_state.json'
    state = json.loads(path.read_bytes())
    del state['book']['publication_navigation']
    path.write_text(json.dumps(state), encoding='utf-8')
    before = {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()}
    initial_hits = publication_navigation._legacy_index.cache_info().hits
    assert shelf.get(url).json == expected
    assert shelf.get(url).json == expected
    assert publication_navigation._legacy_index.cache_info().hits == initial_hits + 1
    assert {p.name: p.read_bytes() for p in directory.iterdir() if p.is_file()} == before
    (directory / 'original.epub').write_bytes(illustrated_epub())
    assert shelf.get(url).status_code == 409
    (directory / 'original.epub').unlink()
    assert shelf.get(url).status_code == 409
    assert shelf.get('/api/books/' + key + '/chapter/1').json['downloaded']


def test_plain_text_has_no_publisher_navigation(shelf):
    key = import_file(shelf, '调查笔记.txt', '调查记录。'.encode())
    assert shelf.get('/api/books/' + key + '/publication-navigation').json == {'pages': [], 'landmarks': []}
    assert shelf.get('/api/books/missing/publication-navigation').status_code == 404
