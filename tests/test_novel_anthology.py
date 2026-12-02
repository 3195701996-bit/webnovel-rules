from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode
from zipfile import ZipFile

from lxml import etree
import pytest

SAMPLES = Path(__file__).resolve().parents[1] / 'android/app/src/androidTest/assets/anthology'
ROUTE = '/api/novel-anthology.epub'


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    from app import app
    from server import novel_api, state
    root = tmp_path / 'books'
    for module in novel_api, state:
        monkeypatch.setattr(module, 'BOOKS_DIR', str(root))
    client = app.test_client()
    keys = []
    for sample in ('a.epub', 'b.epub'):
        response = client.post('/api/books/import?filename=' + sample, data=(SAMPLES / sample).read_bytes())
        assert response.status_code == 201, response.json
        keys.append(response.json['key'])
    return client, root, keys


def snapshot(root):
    return {p.relative_to(root): sha256(p.read_bytes()).digest() for p in root.rglob('*') if p.is_file()}


def assert_content(raw):
    with ZipFile(BytesIO(raw)) as archive:
        def page(member):
            return etree.fromstring(archive.read('EPUB/' + member))
        toc = page('nav.xhtml').findall('.//{*}nav/{*}ol/{*}li')
        assert [g.find('{*}span').text for g in toc] == ['乙卷灯记', '甲卷灯记']
        for group, short, sample in zip(toc, '乙甲', ['b.epub', 'a.epub'], strict=True):
            refs = group.findall('./{*}ol/{*}li/{*}a')
            assert [a.text for a in refs] == ['序章', '夜航']
            chapter, first = refs[0].get('href').split('#')
            second = refs[1].get('href').split('#')[1]
            doc = page(chapter)
            assert doc.xpath('//*[@id=$target]', target=first)[0].text == '序章'
            assert doc.xpath('//*[@id=$target]', target=second)[0].text == '夜航'
            image = doc.find('.//{*}img')
            with ZipFile(SAMPLES / sample) as original:
                assert archive.read('EPUB/' + image.get('src')) == original.read('EPUB/cover.jpg')
            ref = doc.xpath('//*[@role="doc-noteref"]')[0]
            notes, anchor = ref.get('href').split('#')
            note = page(notes).xpath('//*[@id=$target]', target=anchor)[0]
            assert short + '卷专属脚注。' in ''.join(note.itertext())
            assert note.find('.//{*}a').get('href') == chapter + '#' + ref.get('id')
        package = page('package.opf')
        assert len(package.findall('.//{*}item[@media-type="image/jpeg"]')) == 2


@pytest.mark.parametrize("width", [320, 1280])
def test_shelf_sort_and_download_in_chrome(shelf, reader_browser, tmp_path, width):
    from playwright.sync_api import expect
    client, root, keys = shelf
    before = snapshot(root)
    base, page = reader_browser
    page.set_viewport_size(dict(width=width, height=720))
    page.goto(base + '/library?tab=downloaded')
    page.get_by_role('link', name='合订 EPUB').click()
    for name in ('甲卷灯记', '乙卷灯记'):
        page.get_by_role('checkbox', name=name, exact=False).check()
    page.get_by_role('button', name='上移乙卷灯记').click()
    expect(page.locator('#order li').first).to_contain_text('1. 乙卷灯记')
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.screenshot(path=tmp_path / 'shelf.png', full_page=True)
    with page.expect_download() as saved:
        page.get_by_role('button', name='保存 EPUB').click()
    output = tmp_path / 'chrome.epub'
    saved.value.save_as(output)
    assert_content(output.read_bytes())
    for key, short in zip(keys, '甲乙'):
        page.goto(f'{base}/reader/{key}?ch=1&catalog=local&private=1')
        expect(page.locator('#paper')).to_contain_text(short + '卷的岸灯。')
        expect(page.locator('#paper img')).to_have_attribute('alt', short + '卷灯色')
    assert snapshot(root) == before


def test_reject_duplicate_and_changed_original(shelf):
    client, root, (a,b) = shelf
    assert client.get(ROUTE, query_string={'book':[a,a]}).status_code == 400
    assert client.get(ROUTE, query_string={'book':[a,'../bad']}).status_code == 404
    (root/a/'original.epub').write_bytes((SAMPLES/'b.epub').read_bytes())
    response = client.get(ROUTE, query_string={'book':[a,b]})
    assert response.status_code == 422 and '原文件已改变' in response.json['error']


def test_cached_text_and_epub_together(shelf):
    client, root, (a,_) = shelf
    txt = client.post('/api/books/import?filename=纸本.txt', data='第一章 潮汐\n本地潮位。'.encode()).json['key']
    response = client.get(ROUTE + '?' + urlencode([('book',a),('book',txt)]))
    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        assert '本地潮位。' in archive.read('EPUB/b2-1.xhtml').decode()
    response.close()


def test_epub2_nested_navigation_and_note_outside_spine(shelf):
    client, root, (a, _) = shelf
    raw = BytesIO()
    with ZipFile(SAMPLES / 'b.epub') as source, ZipFile(raw, 'w') as changed:
        for name in source.namelist():
            data = source.read(name)
            if name.endswith('package.opf'):
                data = (data.replace(b'properties="nav"', b'').replace(b'href="nav.xhtml" media-type="application/xhtml+xml"',
                         b'href="toc.ncx" media-type="application/x-dtbncx+xml"')
                        .replace(b'<spine>', b'<spine toc="nav">').replace(b'<itemref idref="notes" linear="no"/>', b'')
                        .replace(b'version="3.0"', b'version="2.0"'))
            if name.endswith('nav.xhtml'):
                changed.writestr('EPUB/toc.ncx', '<ncx><navMap><navPoint><navLabel><text>上卷</text></navLabel>'
                                 '<content src="text.xhtml#prologue"/><navPoint><navLabel><text>夜航</text></navLabel>'
                                 '<content src="text.xhtml#night"/></navPoint></navPoint></navMap></ncx>')
            else:
                changed.writestr(name, data)
    key = client.post('/api/books/import?filename=旧版.epub', data=raw.getvalue()).json['key']
    before = snapshot(root)
    with client.get(ROUTE, query_string={'book':[key,a]}) as response:
        assert response.status_code == 200, response.data
        with ZipFile(BytesIO(response.data)) as archive:
            toc = etree.fromstring(archive.read('EPUB/nav.xhtml'))
            grouped = toc.find('.//{*}ol/{*}li/{*}ol/{*}li')
            assert grouped.find('{*}a').text == '上卷'
            assert grouped.find('{*}ol/{*}li/{*}a').text == '夜航'
            page = etree.fromstring(archive.read('EPUB/b1-1.xhtml'))
            note = page.xpath('//*[@role="doc-noteref"]')[0].get('href').split('#')[0]
            assert '乙卷专属脚注。' in archive.read('EPUB/' + note).decode()
    assert snapshot(root) == before
