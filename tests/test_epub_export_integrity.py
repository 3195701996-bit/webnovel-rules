"""Exercise the production export with actual (sometimes damaged) ZIP members."""

import hashlib
import json
from io import BytesIO
from urllib.parse import quote
from zipfile import ZipFile

import pytest
from lxml import etree
from PIL import Image

from engine import reader_export
from engine.app_utils import cache_key_of
from engine.epub_export import EpubWriter
from engine.epub_export_integrity import check_export_integrity
from engine.reader_export import build_reader_export


def test_large_article_stream_keeps_paragraphs_attribution_and_source_link():
    data = BytesIO()
    line = '测量 < 2 & 复核'
    body = (line + '\r\n') * 12000 + '末段\u2028复核完成'
    with ZipFile(data, 'w') as archive:
        writer = EpubWriter(archive)
        writer.chapter('巡检', body, {}, byline='甲组 · 现场记录', original_url='https://works.example/?a=1&b=2')
        writer.finish('survey', '现场记录', '', '')
    with ZipFile(data) as archive:
        doc = etree.fromstring(archive.read('EPUB/chapter-1.xhtml'))
    paragraphs = doc.findall('.//{http://www.w3.org/1999/xhtml}p')
    assert paragraphs[0].text == '甲组 · 现场记录'
    assert [p.text for p in paragraphs[1:-3]] == [line] * 12000
    assert [p.text for p in paragraphs[-3:-1]] == ['末段', '复核完成']
    assert paragraphs[-1][0].get('href') == 'https://works.example/?a=1&b=2'


@pytest.fixture
def book(tmp_path):
    directory = tmp_path / 'sample'
    (directory / 'assets').mkdir(parents=True)
    buf = BytesIO()
    Image.new('RGB', (3, 4), 'blue').save(buf, format='PNG')
    image = buf.getvalue()
    filename = hashlib.sha256(image).hexdigest() + '.png'
    (directory / 'assets' / filename).write_bytes(image)
    chapters = []
    for n, title in enumerate(['序章', '未缓存', '番外 & 海']):
        url = f'https://example.invalid/{n}'
        chapters.append({'name': title, 'url': url})
        if n != 1:
            (directory / (cache_key_of(url) + '.cache')).write_text(
                f'{title}\n\n正文 {n}\n〔插图〕', encoding='utf-8')
            chapters[-1]['images'] = {'〔插图〕': {'file': filename, 'alt': '蓝色'}}
    return directory, chapters, filename


def export(book, **kwargs):
    directory, chapters, filename = book
    return build_reader_export(directory, chapters, book_metadata={'epub_cover': filename},
                               output_format='epub', vertical=True, **kwargs)


def change_writes(monkeypatch, edit):
    """Mutate the serialized members. The writer's in-memory records stay valid."""
    original = ZipFile.writestr

    def writestr(archive, name, data, **kwargs):
        changed = edit(name, data)
        if changed is not None:
            return original(archive, *changed, **kwargs)

    monkeypatch.setattr(ZipFile, 'writestr', writestr)


def snapshot(directory):
    return {p.relative_to(directory): p.read_bytes() for p in directory.rglob('*') if p.is_file()}


def test_normal_export_independently_resolves_order_and_images(book):
    directory, _, filename = book
    before = snapshot(directory)
    _, preview = export(book, preview=True)
    artifact, report = export(book)
    assert artifact.tell() == 0
    with artifact, ZipFile(artifact) as archive:
        assert preview == report
        assert archive.testzip() is None
        container = etree.fromstring(archive.read('META-INF/container.xml'))
        opf = container.xpath('string(//*[local-name()="rootfile"]/@full-path)')
        package = etree.fromstring(archive.read(opf))
        ns = {'o': 'http://www.idpf.org/2007/opf', 'h': 'http://www.w3.org/1999/xhtml'}
        items = {i.get('id'): i for i in package.xpath('o:manifest/o:item', namespaces=ns)}
        spine = [items[k].get('href') for k in package.xpath('o:spine/o:itemref/@idref', namespaces=ns)]
        prefix = opf.rsplit('/', 1)[0] + '/'
        nav_item, = [i for i in items.values() if i.get('properties') == 'nav']
        nav = etree.fromstring(archive.read(prefix + nav_item.get('href')))
        assert nav.xpath('//h:nav//h:a/@href', namespaces=ns) == spine
        assert [c['source_index'] for c in report['chapters']] == [1, 3]
        assert len(spine) == 2
        for index, path in enumerate(spine):
            doc = etree.fromstring(archive.read(prefix + path))
            assert doc.xpath('string(//h:h1)', namespaces=ns) == report['chapters'][index]['heading']
            src, = doc.xpath('//h:img/@src', namespaces=ns)
            assert src == 'assets/' + filename
            with Image.open(BytesIO(archive.read(prefix + src))) as picture:
                assert picture.getpixel((1, 1)) == (0, 0, 255)
    assert before == snapshot(directory)


@pytest.mark.parametrize(('member', 'old', 'new', 'evidence'), [
    ('package.opf', 'idref="chapter-2"', 'idref="gone"', ('package.opf', '原目录第3项', 'gone')),
    ('package.opf', 'idref="chapter-2"', 'idref="img-0"', ('书脊', 'img-0')),
    ('nav.xhtml', 'href="chapter-2.xhtml"', 'href="chapter-2.xhtml#lost"', ('nav.xhtml', '#lost', '原目录第3项')),
    ('nav.xhtml', 'chapter-2.xhtml', 'missing.xhtml', ('目录项', 'missing.xhtml')),
    ('nav.xhtml', 'chapter-2.xhtml', 'chapter-1.xhtml', ('缺少目录项', '原目录第3项')),
    ('chapter-2.xhtml', '</body>', '<a href="chapter-1.xhtml#gone">前章</a></body>',
     ('原目录第3项', 'chapter-1.xhtml#gone')),
    ('chapter-2.xhtml', 'src="assets/', 'src="lost/', ('原目录第3项', 'chapter-2.xhtml', 'lost/')),
    ('chapter-2.xhtml', '</body>', '', ('原目录第3项', 'chapter-2.xhtml')),
    ('package.opf', 'media-type="image/png"', 'media-type="text/css"', ('封面', 'assets/')),
    ('package.opf', 'media-type="image/png"', 'media-type="image/jpeg"', ('插图清单类型', 'image/jpeg')),
    ('package.opf', 'id="img-0"', 'id="nav"', ('package.opf', 'nav')),
    ('package.opf', 'href="assets/', 'href="relocated/', ('chapter-1.xhtml', 'assets/')),
    ('chapter-2.xhtml', '<p>', '<p id="duplicate">', ('chapter-2.xhtml', '#duplicate')),
    ('vertical.css', None, None, ('vertical.css',)),
    ('assets/', None, None, ('chapter-1.xhtml', 'assets/')),
    ('assets/', None, b'wrong bytes with a valid ZIP CRC', ('chapter-1.xhtml', '插图内容')),
])
def test_broken_zip_members_fail_before_handoff(book, monkeypatch, member, old, new, evidence):
    directory, _, _ = book
    before = snapshot(directory)
    temporary = reader_export.tempfile.TemporaryFile(mode='w+b')
    monkeypatch.setattr(reader_export.tempfile, 'TemporaryFile', lambda **kwargs: temporary)

    def edit(name, data):
        if name == 'EPUB/' + member or (member == 'assets/' and name.startswith('EPUB/assets/')):
            if old is None:
                return None if new is None else (name, new)
            assert old in data
            data = data.replace(old, new)
        return name, data

    change_writes(monkeypatch, edit)
    with pytest.raises(ValueError) as caught:
        export(book)
    assert all(token in str(caught.value) for token in evidence), str(caught.value)
    assert temporary.closed
    assert before == snapshot(directory)


def test_encoded_names_fragments_and_external_hyperlinks(book, monkeypatch):
    # Include encoded delimiters, a literal '+', and literal '%2F' in the ZIP name.
    filename = '章 +#?%2F.xhtml'
    href = quote(filename)
    anchor = '段+#二'
    fragment = '#' + quote(anchor)

    def edit(name, data):
        if name == 'EPUB/chapter-2.xhtml':
            name = 'EPUB/' + filename
            data = data.replace('<h1>', f'<h1 id="{anchor}">')
            data = data.replace('</body>', f'<a href="{fragment}">本章</a></body>')
            data = data.replace('encoding="utf-8"', 'encoding="utf-16"').encode('utf-16')
        elif name == 'EPUB/nav.xhtml':
            data = data.replace('chapter-2.xhtml', href + '?view=1' + fragment)
        elif name == 'EPUB/package.opf':
            data = data.replace('chapter-2.xhtml', href)
        elif name == 'EPUB/chapter-1.xhtml':
            links = [href + fragment, 'https://example.invalid/a#missing',
                     '//example.invalid/elsewhere', 'mailto:author@example.invalid']
            data = data.replace('</body>', ''.join(f'<a href="{u}">链接</a>' for u in links) + '</body>')
        return name, data

    change_writes(monkeypatch, edit)
    artifact, _ = export(book)
    with artifact, ZipFile(artifact) as archive:
        doc = etree.fromstring(archive.read('EPUB/' + filename))
        assert doc.xpath('string(//*[@id]/@id)') == anchor


def test_failed_download_returns_locatable_json_without_attachment(book, monkeypatch):
    from app import app
    from server import novel_api

    directory, chapters, filename = book
    (directory / '_state.json').write_text(json.dumps({
        'book': {'name': '样书', 'epub_cover': filename}, 'chapters': chapters,
    }))
    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(directory.parent))
    client = app.test_client()
    endpoint = '/api/books/sample/epub'
    preview = client.get(endpoint + '/preview').get_json()

    def edit(name, data):
        if name == 'EPUB/chapter-2.xhtml':
            data = data.replace('src="assets/', 'src="missing/')
        return name, data

    change_writes(monkeypatch, edit)
    response = client.get(endpoint, query_string={'revision': preview['revision']})
    assert response.status_code == 400 and response.is_json
    error = response.get_json()['error']
    assert '原目录第3项' in error and 'missing/' + filename in error
    assert 'Content-Disposition' not in response.headers


@pytest.mark.parametrize('damage', ['crc', 'truncated'])
def test_unreadable_zip_bytes_are_reported(book, damage):
    directory, _, filename = book
    artifact, report = export(book)
    with artifact:
        data = bytearray(artifact.read())
    if damage == 'crc':
        # The production writer stores images without compression.
        image_bytes = (directory / 'assets' / filename).read_bytes()
        data[data.index(image_bytes)] ^= 1
        expected = ('chapter-1.xhtml', filename, 'CRC')
    else:
        del data[-22:]  # End of central directory
        expected = ('ZIP',)
    with pytest.raises(ValueError) as caught:
        check_export_integrity(BytesIO(data), report['chapters'])
    assert all(word in str(caught.value) for word in expected)
