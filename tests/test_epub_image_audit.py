from pathlib import Path
import runpy
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest
from playwright.sync_api import expect

from engine.epub_export_integrity import _Report, _inspect_image_alternatives
from server import novel_api

SAMPLE = Path(__file__).resolve().parents[1] / 'android/app/src/androidTest/assets/epub_accessibility/harbor.py'
KEY = 'inspection156'


@pytest.fixture
def harbor(tmp_path, monkeypatch):
    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path))
    state = runpy.run_path(str(SAMPLE))['seed'](tmp_path / KEY)
    return state['chapters']


def test_serialized_epub_separates_warnings_review_and_structure(harbor, tmp_path):
    from app import app
    client = app.test_client()
    url = f'/api/books/{KEY}/epub'
    preview = client.get(url + '/preview').json
    params = {'revision': preview['revision']}
    checked = client.post(url + '/check', query_string=params).json
    assert checked['passed'] and checked['issues'] == []
    audit = checked['accessibility']
    assert audit['documents_checked'] >= 3
    assert [row['chapter_url'] for row in audit['warnings']] == [harbor[0]['url']]
    assert [row['chapter_url'] for row in audit['review']] == [harbor[1]['url']]
    saved = client.get(url, query_string={**params, 'layout': 'reader'})
    assert saved.status_code == 200
    file = tmp_path / 'harbor156.epub'
    file.write_bytes(saved.data)
    with ZipFile(file) as archive:
        package = ET.fromstring(archive.read('EPUB/package.opf'))
        def prop(name):
            return [n.text for n in package.findall('.//{*}meta') if n.get('property') == 'schema:' + name]
        assert prop('accessMode') == ['textual', 'visual']
        assert prop('accessModeSufficient') == ['textual,visual']
        assert prop('accessibilityHazard') == ['unknown']
        assert prop('accessibilityFeature') == ['tableOfContents']
        assert ET.fromstring(archive.read('EPUB/nav.xhtml')).find('.//{*}nav').get('role') == 'doc-toc'
        for row in [*audit['warnings'], *audit['review']]:
            assert row['resource'].encode() in archive.read(row['document'])
        assert b'alt=""' in archive.read('EPUB/chapter-3.xhtml')


def test_chrome_opens_chapter_from_accessibility_finding(reader_browser, harbor):
    base, page = reader_browser
    page.goto(base + '/novel_detail?key=' + KEY)
    page.get_by_text('更多工具', exact=True).click()
    page.get_by_role('button', name='导出电子书').click()
    dialog = page.get_by_role('dialog', name='导出电子书')
    dialog.get_by_role('combobox').select_option('epub')
    dialog.get_by_role('button', name='生成预览').click()
    dialog.get_by_role('button', name='检查 EPUB 成品').click()
    expect(dialog.get_by_role('status')).to_have_text('结构检查通过，共 3 章。')
    expect(dialog.get_by_text('插图文字说明：1 项告警，1 项待人工核对。')).to_be_visible()
    group = dialog.locator('details').filter(has=page.get_by_text('查看告警（1）'))
    group.locator('summary').click()
    expect(group).to_contain_text('请补充图中信息')
    expect(dialog.get_by_role('button', name='保存阅读版')).to_be_enabled()
    group.get_by_role('link').click()
    expect(page.get_by_text('须核对潮位图的文字说明。', exact=True)).to_be_visible()


def test_missing_alt_and_label_references():
    doc = ET.fromstring('<html xmlns="http://www.w3.org/1999/xhtml"><body>'
                        '<img src="chart.png"/><img src="ornament.png" alt=""/>'
                        '<div hidden="hidden"><p><img src="hidden.png"/></p></div>'
                        '<span id="caption">桥下水尺五米</span><img src="scale.png" aria-labelledby="caption"/>'
                        '</body></html>')
    audit = {'warnings': [], 'review': [], 'documents_checked': 0}
    report = _Report(True, audit)
    _inspect_image_alternatives(doc, 'notes.xhtml', report)
    assert [row['resource'] for row in audit['warnings']] == ['chart.png']
    assert [row['resource'] for row in audit['review']] == ['scale.png']
