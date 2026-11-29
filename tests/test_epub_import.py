import base64
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from engine.local_books import import_local_novel

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAFAAAAAoCAIAAADmAupWAAAAW0lEQVR4nOXOQQEAIBCAMCSUgexib1ucD5Zga59LicRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjL8D0x70KAFtD5RJ0QAAAABJRU5ErkJggg==')
ASSET = sha256(PNG).hexdigest() + '.png'


def illustrated_epub(*, ncx=False, extra=None):
    rootfile = '<container><rootfiles><rootfile full-path="Book/book.opf"/></rootfiles></container>'
    toc = [('end.xhtml', '尾声'), ('t.xhtml#one', '黎明'), ('t.xhtml#two', '黄昏')]
    if ncx:
        nav = '<ncx><navMap>' + ''.join(
            f'<navPoint><navLabel><text>{label}</text></navLabel><content src="{href}"/></navPoint>'
            for href, label in toc) + '</navMap></ncx>'
        manifest_nav = '<item id="nav" href="toc" media-type="application/x-dtbncx+xml"/>'
    else:
        nav = '<html xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc">' + ''.join(
            f'<a href="{href}">{label}</a>' for href, label in toc) + '</nav></body></html>'
        manifest_nav = '<item id="nav" href="toc" media-type="application/xhtml+xml" properties="nav"/>'
    files = {
        'META-INF/container.xml': rootfile,
        'Book/book.opf': '<package><metadata><title>图文测试书</title><creator>林</creator><language>zh-Hant</language></metadata><manifest>'
                         + manifest_nav + '<item id="t" href="t.xhtml" media-type="application/xhtml+xml"/>'
                         '<item id="end" href="end.xhtml" media-type="application/xhtml+xml"/></manifest>'
                         '<spine page-progression-direction="rtl" toc="nav"><itemref idref="t"/><itemref idref="end"/></spine></package>',
        'Book/toc': nav,
        'Book/t.xhtml': '<html><body><section id="one"><p>图前文字。</p><p>〔插图 1〕</p>'
                        '<img src="图.png" alt="海边的灯塔"/><p>图后文字。</p></section>'
                        '<h2 id="two">黄昏</h2><p>再看一眼。</p>'
                        '<img src="%E5%9B%BE.png" alt="另一段说明"/></body></html>',
        'Book/end.xhtml': '<html><body><p>故事结束。</p></body></html>',
        'Book/图.png': PNG,
    }
    files.update(extra or {})
    output = BytesIO()
    with ZipFile(output, 'w') as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return output.getvalue()


@pytest.mark.parametrize('ncx', [False, True], ids=['epub3', 'epub2'])
def test_illustrated_epub_normal_reading_and_reexport(tmp_path, monkeypatch, ncx):
    import app
    import server.novel_api as api
    books = tmp_path / 'books'
    monkeypatch.setattr(api, 'BOOKS_DIR', str(books))
    client = app.app.test_client()
    raw = illustrated_epub(ncx=ncx)
    imported = client.post('/api/books/import?filename=sample.epub', data=raw)
    assert imported.status_code == 201, imported.get_json()
    key = imported.get_json()['key']
    base = '/api/books/' + key
    assert client.post('/api/books/import?filename=another.epub', data=raw).get_json()['created'] is False
    assert (books / key / 'original.epub').read_bytes() == raw
    detail = client.get(base).get_json()
    assert detail['original_format'] == 'epub'
    original = client.get(base + '/original')
    assert original.mimetype == 'application/epub+zip' and original.data == raw
    original.close()
    assert detail['done'] == 3
    assert [c['name'] for c in detail['chapters']] == ['黎明', '黄昏', '尾声']
    first = client.get(base + '/chapter/1').get_json()
    assert first['content'].splitlines() == ['图前文字。', '〔插图 1〕', '〔插图 2〕', '图后文字。']
    assert first['images'] == {'〔插图 2〕': {'file': ASSET, 'alt': '海边的灯塔', 'width': 80, 'height': 40}}
    assert client.get(base + '/chapter/2').get_json()['images']['〔插图 1〕']['alt'] == '另一段说明'
    image = client.get(base + '/assets/' + ASSET)
    assert image.data == PNG and image.mimetype == 'image/png'
    image.close()
    assert client.get(base + '/assets/book.opf').status_code == 404
    preview = client.get(base + '/epub/preview').get_json()
    response = client.get(base + '/epub?revision=' + preview['revision'])
    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as saved:
        assert [p for p in saved.namelist() if '/assets/' in p] == ['EPUB/assets/' + ASSET]
        assert saved.read('EPUB/assets/' + ASSET) == PNG
        content = saved.read('EPUB/chapter-1.xhtml').decode()
        assert content.index('图前文字') < content.index('海边的灯塔') < content.index('图后文字')
        assert '〔插图 1〕' in content and '〔插图 2〕' not in content
        assert '图文测试书' in saved.read('EPUB/package.opf').decode()
        assert 'lang="zh-Hant"' in content
        package = saved.read('EPUB/package.opf').decode()
        assert '<dc:language>zh-Hant</dc:language>' in package and 'page-progression-direction="rtl"' in package
    txt_report = client.get(base + '/txt/preview').get_json()
    txt = client.get(base + '/txt?layout=reader&revision=' + txt_report['revision']).data.decode()
    assert '〔插图：海边的灯塔〕' in txt and '〔插图 1〕' in txt
    (books / key / 'assets' / ASSET).unlink()
    assert '缺少本地插图' in client.get(base + '/epub/preview').get_json()['error']


@pytest.mark.parametrize('extra,reason', [
    ({'Book/t.xhtml': '<html><body><img src="lost.png"/></body></html>'}, '缺少资源'),
    ({'Book/图.png': b'\x89PNG\r\n\x1a\n'}, '损坏'),
    ({'Book/t.xhtml': '<garbage/>'}, '页面结构'),
    ({'META-INF/encryption.xml': '<encryption><CipherReference URI="Book/t.xhtml"/></encryption>'}, '已加密'),
])
def test_unreadable_epub_leaves_no_partial_book(tmp_path, extra, reason):
    with pytest.raises(ValueError, match=reason):
        import_local_novel(tmp_path, 'bad.epub', BytesIO(illustrated_epub(extra=extra)))
    assert list(tmp_path.iterdir()) == []


def test_title_page_raster_spine_and_decorative_illustration(tmp_path):
    import json
    from engine.reader_export import build_reader_export
    raw = illustrated_epub(extra={
        'Book/book.opf': '<package><metadata><title>絵本</title></metadata><manifest>'
                         '<item id="title" href="t.xhtml" media-type="application/xhtml+xml"/>'
                         '<item id="art" href="图.png" media-type="image/png"/>'
                         '<item id="end" href="end.xhtml" media-type="application/xhtml+xml"/></manifest>'
                         '<spine><itemref idref="title"/><itemref idref="art"/><itemref idref="end"/></spine></package>',
        'Book/t.xhtml': '<html><body><h1>絵本</h1></body></html>',
        'Book/end.xhtml': '<html><body><p>最后一页。</p><img src="图.png" alt=""/></body></html>',
    })
    key = import_local_novel(tmp_path, '絵本.epub', BytesIO(raw))['key']
    directory = tmp_path / key
    chapters = json.loads((directory / '_state.json').read_text())['chapters']
    assert chapters[0]['title_only'] and chapters[1]['name'] == '第2页'
    assert chapters[2]['images']['〔插图 1〕']['decorative'] is True
    for fmt in ('txt', 'epub'):
        output, manifest = build_reader_export(directory, chapters, book_title='絵本', output_format=fmt)
        with output:
            assert manifest['exported_count'] == 3
            if fmt == 'txt':
                assert output.read().decode().count('〔插图') == 1
            else:
                with ZipFile(output) as epub:
                    assert 'alt=""' in epub.read('EPUB/chapter-3.xhtml').decode()
