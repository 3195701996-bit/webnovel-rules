import json
from xml.sax.saxutils import escape, quoteattr

import pytest

from novel_detail_web_actions import open_novel_tools

from test_epub_import import illustrated_epub


def publication(version, statements):
    declarations = []
    for term, value in statements:
        if version == 2:
            declarations.append(f'<meta name="schema:{term}" content={quoteattr(value)}/>')
        else:
            declarations.append(f'<meta property="schema:{term}">{escape(value)}</meta>')
    opf = f'''<package version="{version}.0" xmlns="http://www.idpf.org/2007/opf"
                 xmlns:dc="http://purl.org/dc/elements/1.1/" prefix="s: https://schema.org/">
        <metadata><dc:title>无障碍测试书</dc:title>{''.join(declarations)}</metadata>
        <manifest><item href="t.xhtml" id="c" media-type="application/xhtml+xml"/></manifest>
        <spine><itemref idref="c"/></spine></package>'''
    return illustrated_epub(extra={'Book/book.opf': opf})


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app
    from server import novel_api, state
    for module in (novel_api, state):
        monkeypatch.setattr(module, 'BOOKS_DIR', str(tmp_path))
    return app.test_client()


def import_book(client, raw, filename='sample.epub'):
    response = client.post('/api/books/import', query_string={'filename': filename}, data=raw)
    assert response.status_code == 201, response.get_json()
    return response.get_json()['key']


@pytest.mark.parametrize('version', [2, 3])
def test_package_declarations_survive_import_and_detail_without_original(library, tmp_path, version):
    raw = publication(version, [
        ('accessibilitySummary', ' 有声说明。\n  仍有缺图。'),
        ('accessibilitySummary', '有声说明。 仍有缺图。'),
        ('accessibilitySummary', 'Second summary.'),
        ('accessibilityFeature', 'alternativeText'), ('accessibilityFeature', 'alternativeText'),
        ('accessibilityFeature', 'futureFeature'), ('accessibilityFeature', '  '),
        ('accessibilityHazard', 'none'),
    ])
    key = import_book(library, raw)
    (tmp_path / key / 'original.epub').unlink()
    detail = library.get('/api/books/' + key).get_json()
    assert detail['done'] == 1
    assert detail['publisher_accessibility'] == {
        'summary': '有声说明。 仍有缺图。\nSecond summary.',
        'features': [{'code': 'alternativeText', 'label': '替代文本'},
                     {'code': 'futureFeature', 'label': 'futureFeature'}],
    }


def test_only_publication_level_schema_claims_apply(library):
    opf = '''<package xmlns="http://www.idpf.org/2007/opf" xmlns:foreign="urn:other"
                    prefix="s: https://schema.org/ other: https://example.invalid/">
        <metadata>
          <meta property="s:accessibilityFeature">none</meta>
          <meta property="other:accessibilityFeature">wrongVocabulary</meta>
          <foreign:meta property="schema:accessibilityFeature">foreignElement</foreign:meta>
          <meta refines="#c" property="schema:accessibilitySummary">chapter only</meta>
        </metadata>
        <manifest><item id="c" href="t.xhtml" media-type="application/xhtml+xml"/></manifest>
        <spine><itemref idref="c"/></spine></package>'''
    key = import_book(library, illustrated_epub(extra={'Book/book.opf': opf}))
    declared = library.get('/api/books/' + key).json['publisher_accessibility']
    assert declared == {'summary': '', 'features': [{'code': 'none', 'label': '未包含无障碍特性'}]}


@pytest.mark.parametrize('damaged', [False, True], ids=['legacy', 'damaged-metadata'])
def test_detail_recovers_only_from_verified_original(library, tmp_path, damaged):
    raw = publication(3, [('accessibilitySummary', '旧版导入说明')])
    key = import_book(library, raw)
    folder = tmp_path / key
    state_file = folder / '_state.json'
    state = json.loads(state_file.read_bytes())
    del state['book']['publisher_accessibility']
    if damaged:
        state['book']['publisher_accessibility'] = {'summary': '无效', 'features': [None]}
    state_file.write_text(json.dumps(state), encoding='utf-8')
    before = state_file.read_bytes()
    detail = '/api/books/' + key
    assert library.get(detail).json['publisher_accessibility'] == {'summary': '旧版导入说明', 'features': []}
    assert state_file.read_bytes() == before
    original = folder / 'original.epub'
    original.write_bytes(publication(3, [('accessibilitySummary', '其他版本')]))
    assert library.get(detail).json['publisher_accessibility'] == {'unavailable': True}
    original.unlink()
    assert library.get(detail).json['publisher_accessibility'] == {'unavailable': True}
    assert library.get(detail).json['done'] == 1


def test_no_declaration_is_inferred_from_chapters_or_images(library):
    key = import_book(library, illustrated_epub())
    assert library.get('/api/books/' + key).json['publisher_accessibility'] == {'summary': '', 'features': []}
    txt_key = import_book(library, '正文'.encode(), 'sample.txt')
    assert library.get('/api/books/' + txt_key).json['publisher_accessibility'] is None


def test_chrome_import_and_read_publisher_information_before_opening_book(library, reader_browser):
    from playwright.sync_api import expect
    base, page = reader_browser
    page.set_viewport_size({'width': 390, 'height': 844})
    summary = '部分图表附有 <b>说明</b>。'
    for raw, present in [
        (publication(3, [('accessibilitySummary', summary), ('accessibilityFeature', 'alternativeText'),
                         ('accessibilityFeature', 'futureFeature')]), True),
        (illustrated_epub(), False),
    ]:
        page.goto(base + '/library')
        page.locator('#local-book-file').set_input_files({'name': 'sample.epub', 'mimeType': 'application/epub+zip',
                                                         'buffer': raw})
        page.get_by_role('link', name='打开作品').click()
        open_novel_tools(page)
        region = page.get_by_role('region', name='无障碍信息（出版者声明）')
        expect(region).to_be_visible()
        if present:
            expect(region.get_by_text(summary, exact=True)).to_be_visible()
            expect(region.get_by_text('声明特性：替代文本、futureFeature')).to_be_visible()
            expect(region.get_by_text('本机尚未验证这些声明。')).to_be_visible()
            expect(region.locator('b')).to_have_count(0)
        else:
            expect(region.get_by_text('未提供信息', exact=True)).to_be_visible()
            expect(region.get_by_text('声明特性：', exact=False)).to_have_count(0)
            expect(region.get_by_text('本机尚未验证这些声明。')).to_have_count(0)


def test_chrome_search_detail_without_publisher_metadata(reader_browser):
    from playwright.sync_api import expect
    base, page = reader_browser
    page.route('**/api/search-detail', lambda route: route.fulfill(json={'ok': True, 'intro': '简介'}))
    page.route('**/api/search-toc', lambda route: route.fulfill(json={'ok': True, 'chapters': []}))
    page.goto(base + '/novel_detail?source_uid=fixture&book_url=urn:fixture')
    open_novel_tools(page)
    region = page.get_by_role('region', name='无障碍信息（出版者声明）')
    expect(region.get_by_text('未提供信息', exact=True)).to_be_visible()
