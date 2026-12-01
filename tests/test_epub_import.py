import base64
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from engine.local_books import import_local_novel

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAFAAAAAoCAIAAADmAupWAAAAW0lEQVR4nOXOQQEAIBCAMCSUgexib1ucD5Zga59LicRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjMRIjL8D0x70KAFtD5RJ0QAAAABJRU5ErkJggg==')
ASSET = sha256(PNG).hexdigest() + '.png'


def illustrated_epub(*, ncx=False, extra=None, cover=None):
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
    if cover is not None:
        opf = files['Book/book.opf']
        item = '<item id="jacket" href="cover.png" media-type="image/png"'
        if ncx:
            opf = opf.replace('</metadata>', '<meta name="cover" content="jacket"/></metadata>')
        else:
            item += ' properties="cover-image"'
        files['Book/book.opf'] = opf.replace('</manifest>', item + '/></manifest>')
        files['Book/cover.png'] = cover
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


@pytest.mark.parametrize('legacy', [False, True], ids=['new-library', 'pre-upgrade-library'])
@pytest.mark.parametrize('ncx', [False, True], ids=['epub3', 'epub2'])
def test_manifest_cover_outside_spine_survives_roundtrip(tmp_path, monkeypatch, legacy, ncx):
    import json
    from PIL import Image
    from lxml import etree
    from app import app
    from server import novel_api

    cover = BytesIO()
    Image.new('RGB', (12, 18), '#123456').save(cover, format='PNG')
    raw = illustrated_epub(ncx=ncx, cover=cover.getvalue())
    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path))
    client = app.test_client()
    key = client.post('/api/books/import?filename=novel.epub', data=raw).json['key']
    base = '/api/books/' + key + '/epub'
    directory = tmp_path / key
    state_file = directory / '_state.json'
    state = json.loads(state_file.read_bytes())
    cover_path = directory / 'assets' / state['book']['epub_cover']
    if legacy:
        cover_path.unlink()
        for field in ('epub_cover', 'epub_cover_notice'):
            del state['book'][field]
        state_file.write_text(json.dumps(state))
    before = {f.relative_to(directory): f.read_bytes() for f in directory.rglob('*') if f.is_file()}
    preview = client.get(base + '/preview').json
    assert preview['has_cover'] and preview['illustration_count'] == preview['image_file_count'] == 2
    response = client.get(base, query_string={'revision': preview['revision']})
    assert response.status_code == 200, response.data
    with ZipFile(BytesIO(response.data)) as saved:
        opf = etree.fromstring(saved.read('EPUB/package.opf'))
        jacket, = opf.xpath('//*[local-name()="item" and @properties="cover-image"]/@href')
        assert saved.read('EPUB/' + jacket) == cover.getvalue()
        sources = [src for name in saved.namelist() if name.endswith('.xhtml')
                   for src in etree.fromstring(saved.read(name)).xpath('//*[local-name()="img"]/@src')]
        assert len(sources) == 2
        manifest = {i.get('href') for i in opf.find('{*}manifest')}
        for ref in [jacket, *sources]:
            assert ref in manifest
            with Image.open(BytesIO(saved.read('EPUB/' + ref))) as decoded:
                decoded.load()
        assert len(opf.find('{*}spine')) == 3
    response.close()
    assert before == {f.relative_to(directory): f.read_bytes() for f in directory.rglob('*') if f.is_file()}
    if legacy:
        (directory / 'original.epub').write_bytes(illustrated_epub(cover=PNG))
        assert '原文件已改变' in client.get(base + '/preview').json['error']
    else:
        cover_path.write_bytes(PNG)
        assert '已改变' in client.get(base + '/preview').json['error']


def test_chrome_save_epub_with_cover_used_twice_in_body(reader_browser, tmp_path, monkeypatch):
    from server import novel_api
    from app import app
    from lxml import etree
    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path))
    key = app.test_client().post('/api/books/import?filename=sample.epub', data=illustrated_epub(cover=PNG)).json['key']
    base, page = reader_browser
    page.add_init_script("Object.defineProperty(window, 'showSaveFilePicker', {value:undefined})")
    page.goto(f'{base}/novel_detail?key={key}')
    page.wait_for_function("document.querySelector('#cover img')?.naturalWidth > 0")
    assert page.get_by_role("img", name="作品封面").get_attribute("src") == f"/api/books/{key}/assets/{ASSET}"
    page.get_by_text('更多工具', exact=True).click()
    page.get_by_role('button', name='导出电子书').click()
    page.get_by_role('combobox').select_option('epub')
    vertical = page.get_by_label('竖排阅读（从右向左翻页）')
    vertical.check()
    page.get_by_role('button', name='生成预览').click()
    page.get_by_text('含原书封面 · 正文插图 2 处 · 图像文件 1 个').wait_for()
    with page.expect_download() as event:
        page.get_by_role('button', name='保存阅读版').click()
    with ZipFile(event.value.path()) as archive:
        assert 'EPUB/vertical.css' in archive.namelist()
        assert b'page-progression-direction="rtl"' in archive.read('EPUB/package.opf')
        covers = etree.fromstring(archive.read('EPUB/package.opf')).xpath('//*[@properties="cover-image"]/@href')
        assert covers == ['assets/' + ASSET]
        assert archive.read('EPUB/' + covers[0]) == PNG
        assert [name for name in archive.namelist() if '/assets/' in name] == ['EPUB/' + covers[0]]


def test_inline_image_keeps_position_description_and_shared_cover(tmp_path):
    from engine.reader_export import build_reader_export
    import json
    encoded = base64.b64encode(PNG).decode()
    raw = illustrated_epub(cover=PNG, extra={
        'Book/t.xhtml': '<html><body><p>开始。</p><img src="data:image/png;base64,' + encoded
                        + '" alt="插入的风景"/><p>结束。</p></body></html>',
    })
    key = import_local_novel(tmp_path, '插图.epub', BytesIO(raw))['key']
    directory = tmp_path / key
    state = json.loads((directory / '_state.json').read_text())
    file, report = build_reader_export(directory, state['chapters'], output_format='epub', book_metadata=state['book'])
    assert report['has_cover'] and report['illustration_count'] == report['image_file_count'] == 1
    with file, ZipFile(file) as archive:
        content = archive.read('EPUB/chapter-1.xhtml').decode()
        assert content.index('开始。') < content.index('插入的风景') < content.index('结束。')
        assert archive.read('EPUB/assets/' + ASSET) == PNG
    malformed = illustrated_epub(extra={'Book/t.xhtml': '<html><body><img src="data:image/png;base64,%%%"/></body></html>'})
    with pytest.raises(ValueError, match='编码损坏'):
        import_local_novel(tmp_path, '坏图.epub', BytesIO(malformed))
    assert list(tmp_path.iterdir()) == [directory]


def test_external_or_unsupported_inline_art_disclosed_in_export(tmp_path):
    import json
    from engine.reader_export import build_reader_export
    raw = illustrated_epub(extra={
        'Book/t.xhtml': '<html><body><p>开始。</p><img src="https://example.org/illustration.png" alt="山"/>'
                        '<img src="data:image/svg+xml;base64,PHN2Zy8+" alt="树"/></body></html>',
    })
    key = import_local_novel(tmp_path, '未收录插图.epub', BytesIO(raw))['key']
    directory = tmp_path / key
    state = json.loads((directory / '_state.json').read_text())
    file, report = build_reader_export(directory, state['chapters'], output_format='epub', book_metadata=state['book'])
    assert report['unavailable_image_count'] == 2 and report['image_file_count'] == 0
    with file, ZipFile(file) as archive:
        body = archive.read('EPUB/chapter-1.xhtml').decode()
        assert '外部插图未收录：山' in body and '内嵌插图格式暂未支持：树' in body
        assert 'https://example.org' not in body


@pytest.mark.parametrize('image_tags,has_cover', [(1, True), (2, False)])
def test_epub2_guide_cover_page_without_metadata(tmp_path, image_tags, has_cover):
    import json
    raw = illustrated_epub(extra={
        'Book/book.opf': '<package><metadata><title>封面页</title></metadata><manifest>'
                         '<item id="wrap" href="front/cover.xhtml" media-type="application/xhtml+xml"/>'
                         '<item id="pic" href="图.png" media-type="image/png"/>'
                         '<item id="end" href="end.xhtml" media-type="application/xhtml+xml"/></manifest>'
                         '<spine><itemref idref="end"/></spine>'
                         '<guide><reference type="cover" href="front/cover.xhtml"/></guide></package>',
        'Book/front/cover.xhtml': '<html><body>' + '<img src="../图.png"/>' * image_tags + '</body></html>',
    })
    key = import_local_novel(tmp_path, '旧格式.epub', BytesIO(raw))['key']
    book = json.loads((tmp_path / key / '_state.json').read_text())['book']
    assert book['epub_cover'] == (ASSET if has_cover else '')
    assert bool(book['epub_cover_notice']) != has_cover


def test_chrome_fetch_remote_book_cover_then_export_offline(tmp_path, reader_browser, monkeypatch):
    import json
    from app import app
    from engine import novel_cover
    from engine.app_utils import cache_key_of
    from server import novel_api
    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path))
    directory = tmp_path / 'downloaded'
    directory.mkdir()
    chapter = {'name': '夏天', 'url': 'https://example.org/story/1'}
    state = {'book': {'name':'故事','book_url':'https://example.org/story/','cover':'../cover.png'},
             'chapters':[chapter], 'completed':[chapter['url']], 'failed':{}}
    state_file = directory / '_state.json'
    state_file.write_text(json.dumps(state))
    (directory / (cache_key_of(chapter['url']) + '.cache')).write_text('夏日很长。')
    calls = []
    def fetch(url):
        calls.append(url)
        return PNG
    monkeypatch.setattr(novel_cover, '_fetch', fetch)
    client = app.test_client()
    endpoint = '/api/books/downloaded/epub'
    previous = client.get(endpoint + '/preview').json
    assert previous['can_fetch_cover'] and not calls
    base, page = reader_browser
    page.goto(base + '/novel_detail?key=downloaded')
    page.get_by_text('更多工具', exact=True).click()
    page.get_by_role('button', name='导出电子书').click()
    page.get_by_role('combobox').select_option('epub')
    page.get_by_role('button', name='生成预览').click()
    page.get_by_role('button', name='下载书源封面').click()
    page.get_by_text('含原书封面 · 正文插图 0 处 · 图像文件 1 个').wait_for()
    assert calls == ['https://example.org/cover.png']
    assert client.post(endpoint + '/cover').json['ok'] and len(calls) == 1
    assert client.get(endpoint, query_string={'revision': previous['revision']}).status_code == 409
    report = client.get(endpoint + '/preview').json
    response = client.get(endpoint, query_string={'revision': report['revision']})
    with ZipFile(BytesIO(response.data)) as archive:
        assert archive.read('EPUB/assets/' + ASSET) == PNG
    response.close()
    assert state == json.loads(state_file.read_bytes()) and len(calls) == 1
    cover = directory / novel_cover.cache_name(calls[0])
    cover.write_bytes(b'damaged')
    assert client.get(endpoint + '/preview').json['can_fetch_cover']
    monkeypatch.setattr(novel_cover, '_fetch', lambda url: b'not an image')
    assert client.post(endpoint + '/cover').status_code == 422 and cover.read_bytes() == b'damaged'
    monkeypatch.setattr(novel_cover, '_fetch', fetch)
    assert client.post(endpoint + '/cover').json['ok'] and cover.read_bytes() == PNG
