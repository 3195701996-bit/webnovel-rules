"""End-to-end report and reader identity, including skipped/reordered chapters."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pytest

from engine import reader_export
from engine.app_utils import cache_key_of

BASE = '/api/books/inspection'
OPTIONS = {'clean': '1', 'omit_promotions': '1', 'vertical': '1'}


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app
    from server import novel_api

    directory = tmp_path / 'inspection'
    directory.mkdir()
    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path))
    chapters = [{'name': title, 'url': f'https://book.invalid/章?id={i}&v=%2B'}
                for i, title in enumerate(('缺章', '推书《测试作品》', '雨夜', '雨夜'), 1)]
    for row, text in zip(chapters[1:], ('《测试作品》\n求帮忙追读！', '远处传来钟声。', '她收起蓝色的雨伞。')):
        (directory / (cache_key_of(row['url']) + '.cache')).write_text(text)
    state = {'book': {'name': '检查样书'}, 'chapters': chapters, 'completed': [r['url'] for r in chapters[1:]]}
    (directory / '_state.json').write_text(json.dumps(state))
    return app, directory, state


def damage_members(monkeypatch):
    original = ZipFile.writestr

    def write(archive, name, data, **kwargs):
        if name == 'EPUB/nav.xhtml':
            data = data.replace('chapter-1.xhtml', 'chapter-1.xhtml#bad-id')
        if name == 'EPUB/chapter-2.xhtml':
            data = data.replace('</body>', '<img src="lost.png" alt="海面"/></body>')
        return original(archive, name, data, **kwargs)

    monkeypatch.setattr(ZipFile, 'writestr', write)


def test_inspection_matches_preview_and_collects_separate_faults(library, monkeypatch):
    app, directory, state = library
    client = app.test_client()
    before = {p.name: p.read_bytes() for p in directory.iterdir()}
    preview = client.get(BASE + '/epub/preview', query_string=OPTIONS).json
    params = {**OPTIONS, 'revision': preview['revision']}
    check = BASE + '/epub/check'
    assert client.post(check).status_code == 400
    assert client.post(check, query_string={**params, 'vertical': 0}).status_code == 409
    passed = client.post(check, query_string=params).json
    assert passed['passed'] and passed['issues'] == [] and passed['revision'] == params['revision']
    assert [(r['source_index'], r['export_index']) for r in passed['chapters']] == [(3, 1), (4, 2)]
    damage_members(monkeypatch)
    result = client.post(check, query_string=params)
    assert result.status_code == 200 and 'Content-Disposition' not in result.headers
    report = result.json
    assert not report['passed'] and report['chapters'] == []
    assert {(r['source_index'], r['chapter_url'], r['resource']) for r in report['issues']} == {
        (3, state['chapters'][2]['url'], 'chapter-1.xhtml#bad-id'), (4, state['chapters'][3]['url'], 'lost.png')}
    assert client.get(BASE + '/epub', query_string=params).status_code == 400
    assert before == {p.name: p.read_bytes() for p in directory.iterdir()}
    txt = client.get(BASE + '/txt/preview').json
    with client.get(BASE + '/txt', query_string={'layout': 'reader', 'revision': txt['revision']}) as download:
        assert download.mimetype == 'text/plain' and '她收起蓝色的雨伞。' in download.data.decode()
    (directory / (cache_key_of(state['chapters'][3]['url']) + '.cache')).write_text('正文更新。')
    assert client.post(check, query_string=params).status_code == 409


def delay_inspection(monkeypatch):
    entered, finish = Event(), Event()
    original = reader_export.check_export_integrity

    def wait(*args, **kwargs):
        if kwargs.get('collect'):
            entered.set()
            assert finish.wait(15)
        return original(*args, **kwargs)

    monkeypatch.setattr(reader_export, 'check_export_integrity', wait)
    return entered, finish


def test_busy_book_and_retry(library, monkeypatch):
    app, _, _ = library
    params = {'revision': app.test_client().get(BASE + '/epub/preview').json['revision']}
    check = BASE + '/epub/check'

    def post():
        return app.test_client().post(check, query_string=params)

    entered, finish = delay_inspection(monkeypatch)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(post)
        try:
            assert entered.wait(5)
            assert post().status_code == 429
        finally:
            finish.set()
        assert running.result().json['passed']
    assert post().json['passed']


def open_preview(base, page):
    page.goto(base + '/novel_detail?key=inspection')
    page.get_by_text('更多工具', exact=True).click()
    page.get_by_role('button', name='导出电子书').click()
    dialog = page.get_by_role('dialog', name='导出电子书')
    dialog.get_by_role('combobox').select_option('epub')
    dialog.get_by_label('排除明确推广独立页', exact=False).check()
    dialog.get_by_role('button', name='生成预览').click()
    return dialog


def test_chrome_opens_original_after_catalog_reorders(library, reader_browser, monkeypatch, tmp_path):
    from playwright.sync_api import expect

    from server.state import invalidate_book_state

    _, directory, state = library
    base, page = reader_browser
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.set_viewport_size({'width': 390, 'height': 844})
    dialog = open_preview(base, page)
    check = dialog.get_by_role('button', name='检查 EPUB 成品')
    check.click()
    expect(dialog.get_by_role('status')).to_have_text('成品检查通过，共 2 章。')
    damage_members(monkeypatch)
    check.click()
    expect(dialog.get_by_role('status')).to_have_text('成品检查发现 2 项问题。')
    expect(dialog.get_by_role('button', name='保存阅读版')).to_be_disabled()
    link = dialog.get_by_role('link', name='打开原目录第4项 · 雨夜')
    expect(link.locator('..')).to_contain_text('lost.png')
    page.screenshot(path=tmp_path / 'epub-inspection.png')
    # The report keeps the old ordinal. The reader must follow the original URL.
    original = state['chapters'].pop()
    state['chapters'].insert(0, original)
    path = directory / '_state.json'
    path.write_text(json.dumps(state))
    invalidate_book_state(str(path))
    link.click()
    expect(page.get_by_text('她收起蓝色的雨伞。', exact=True)).to_be_visible()
    assert parse_qs(urlsplit(page.url).query) == {'ch': ['4'], 'chapter_url': [original['url']]}
    assert not errors


def test_chrome_cancel_and_invalidate(library, reader_browser, monkeypatch):
    from playwright.sync_api import expect

    _, directory, state = library
    base, page = reader_browser
    dialog = open_preview(base, page)
    entered, finish = delay_inspection(monkeypatch)
    check = dialog.get_by_role('button', name='检查 EPUB 成品')
    check.click()
    try:
        assert entered.wait(5)
        expect(check).to_be_disabled()
        dialog.get_by_role('button', name='取消').click()
        page.get_by_role('button', name='导出电子书').click()
        expect(dialog.get_by_role('button', name='保存阅读版')).to_be_disabled()
    finally:
        finish.set()
    dialog.get_by_role('button', name='生成预览').click()
    expect(check).to_be_enabled()
    (directory / (cache_key_of(state['chapters'][3]['url']) + '.cache')).write_text('已变更')
    check.click()
    expect(dialog.get_by_role('status')).to_contain_text('请重新预览')
    expect(dialog.get_by_role('button', name='保存阅读版')).to_be_disabled()
    expect(dialog.get_by_role('link')).to_have_count(0)
    dialog.get_by_role('combobox').select_option('txt')
    dialog.get_by_role('button', name='生成预览').click()
    expect(dialog.get_by_role('button', name='保存阅读版')).to_be_enabled()
    expect(check).to_have_count(0)


def test_change_during_zip_inspection_discards_old_result(library, monkeypatch):
    app, directory, state = library
    params = {'revision': app.test_client().get(BASE + '/epub/preview').json['revision']}
    entered, finish = delay_inspection(monkeypatch)
    with ThreadPoolExecutor(max_workers=1) as pool:
        running = pool.submit(lambda: app.test_client().post(BASE + '/epub/check', query_string=params))
        try:
            assert entered.wait(5)
            (directory / (cache_key_of(state['chapters'][3]['url']) + '.cache')).write_text('检查期间修订。')
        finally:
            finish.set()
        result = running.result()
    assert result.status_code == 409 and 'issues' not in result.json


def test_missing_source_image_is_actionable_and_txt_still_exports(library):
    app, directory, state = library
    row = state['chapters'][3]
    missing = '0' * 64 + '.png'
    row['images'] = {'〔海〕': {'file': missing, 'alt': '海面'}}
    (directory / (cache_key_of(row['url']) + '.cache')).write_text('海边。\n〔海〕')
    (directory / '_state.json').write_text(json.dumps(state))
    client = app.test_client()
    failure = client.get(BASE + '/epub/preview')
    assert failure.status_code == 400
    issue = failure.json['issue']
    assert (issue['source_index'], issue['chapter_url'], issue['resource']) == (4, row['url'], missing)
    revision = client.get(BASE + '/txt/preview').json['revision']
    with client.get(BASE + '/txt', query_string={'layout': 'reader', 'revision': revision}) as response:
        assert response.status_code == 200 and response.mimetype == 'text/plain'
        assert '〔插图：海面〕' in response.data.decode()


def test_shifted_spine_never_relabels_broken_chapter(library, monkeypatch):
    app, _, state = library
    client = app.test_client()
    params = {**OPTIONS, 'revision': client.get(BASE + '/epub/preview', query_string=OPTIONS).json['revision']}
    original = ZipFile.writestr

    def write(archive, name, data, **kwargs):
        if name == 'EPUB/package.opf':
            data = data.replace('<itemref idref="chapter-1"/>', '')
        elif name == 'EPUB/chapter-2.xhtml':
            data = data.replace('</body>', '<img src="missing.png" alt="海面"/></body>')
        return original(archive, name, data, **kwargs)

    monkeypatch.setattr(ZipFile, 'writestr', write)
    report = client.post(BASE + '/epub/check', query_string=params).json
    assert not report['passed']
    image, = [r for r in report['issues'] if r['resource'] == 'missing.png']
    assert (image['source_index'], image['chapter_url']) == (4, state['chapters'][3]['url'])


def test_chrome_report_reaches_chapters_beyond_preview_limit(library, reader_browser):
    from playwright.sync_api import expect

    _, directory, state = library
    for index in range(5, 26):
        row = {'name': f'长目录{index}', 'url': f'local://sample/{index}'}
        state['chapters'].append(row)
        state['completed'].append(row['url'])
        (directory / (cache_key_of(row['url']) + '.cache')).write_text(f'原目录第{index}章的独立正文。')
    (directory / '_state.json').write_text(json.dumps(state))
    base, page = reader_browser
    dialog = open_preview(base, page)
    dialog.get_by_role('button', name='检查 EPUB 成品').click()
    expect(dialog.get_by_role('status')).to_have_text('成品检查通过，共 23 章。')
    dialog.get_by_role('button', name='显示更多检查结果').click()
    dialog.get_by_role('link', name='打开原目录第25项 · 长目录25').click()
    expect(page.get_by_text('原目录第25章的独立正文。', exact=True)).to_be_visible()


def test_android_epub_posts_resolve_to_registered_bodyless_routes():
    from tools import check_request_contract as contract

    routes = contract.server_routes()
    expected = {'/api/books/*/epub/cover', '/api/books/*/epub/check'}
    calls = [c for c in contract.client_calls() if c[2] == 'httpPost' and c[3] in expected]
    assert {c[3] for c in calls} == expected
    for _, _, _, path, _, keys, resolved, body in calls:
        assert resolved and body == '' and keys == routes[path][0] == set()
