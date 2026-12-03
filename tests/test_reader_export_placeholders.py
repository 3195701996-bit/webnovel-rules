"""Missing chapter positions survive local export, download and EPUB update."""

import io
import json
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

from engine.app_utils import cache_key_of
from engine.epub_editions import MANIFEST


@pytest.fixture
def book(tmp_path, monkeypatch):
    from app import app
    from server import novel_api

    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path))
    directory = tmp_path / 'missing-pages'
    directory.mkdir()
    chapters = [{'url': f'local:novel/{n}', 'name': f'第{n}章'} for n in range(1, 71)]
    for n, chapter in enumerate(chapters, 1):
        if n not in (42, 70):
            (directory / (cache_key_of(chapter['url']) + '.cache')).write_text(f'这是章节 {n} 的正文。')
    promo = {'url': 'local:novel/promo', 'name': '推书《测试作品》'}
    (directory / (cache_key_of(promo['url']) + '.cache')).write_text('《测试作品》\n求帮忙追读！')
    state = {'book': {'name': '缺章回读'}, 'chapters': chapters[:20] + [promo] + chapters[20:],
             'failed': {chapters[41]['url']: 'private failure detail'}}
    (directory / '_state.json').write_text(json.dumps(state))
    return app.test_client(), directory, chapters


def preview(client, fmt, **options):
    url = f'/api/books/missing-pages/{fmt}/preview'
    response = client.get(url, query_string={'omit_promotions': '1', **options})
    assert response.status_code == 200, response.json
    return response.json


def download(client, fmt, report, **options):
    return client.get(f'/api/books/missing-pages/{fmt}', query_string={
        'layout': 'reader', 'omit_promotions': '1', 'revision': report['revision'], **options})


def test_both_formats_keep_only_missing_chapters_and_replace_repaired_in_place(book):
    client, directory, chapters = book
    options = {'keep_missing': '1'}
    before = {f.name: f.read_bytes() for f in directory.iterdir()}
    old = {}
    for fmt in ('epub', 'txt'):
        default = preview(client, fmt)
        assert (default['exported_count'], default['placeholder_count']) == (68, 0)
        report = old[fmt] = preview(client, fmt, **options)
        assert report['revision'] != default['revision']
        assert (report['available_count'], report['placeholder_count'], report['exported_count']) == (68, 2, 70)
        assert [(c['name'], c['reason']) for c in report['missing']] == [
            ('第42章', 'failed'), ('第70章', 'not_downloaded')]
        assert [c['name'] for c in report['omitted']] == ['推书《测试作品》']
        assert [c['heading'] for c in report['chapters'][40:43]] == ['第41章', '第42章 〔缺章〕', '第43章']
        response = download(client, fmt, report, **options)
        assert response.status_code == 200
        if fmt == 'epub':
            old_file = response.data
        else:
            txt = response.data.decode()
            assert txt.index('章节 41 的正文') < txt.index('第42章 〔缺章〕') < txt.index('章节 43 的正文')
            assert '本章下载失败' in txt and '本章尚无已下载的正文' in txt
            assert 'private failure detail' not in txt and '推书' not in txt
    assert before == {f.name: f.read_bytes() for f in directory.iterdir()}
    (directory / (cache_key_of(chapters[41]['url']) + '.cache')).write_text('第42章重新下载的正文。')
    for fmt, previous in old.items():
        assert download(client, fmt, previous, **options).status_code == 409
        new = preview(client, fmt, **options)
        assert (new['available_count'], new['placeholder_count']) == (69, 1)
        assert new['chapters'][41]['heading'] == '第42章' and new['chapters'][69]['heading'] == '第70章 〔缺章〕'
    url = '/api/books/missing-pages/epub/update'
    params = dict(omit_promotions='1', **options)
    args = {'data': old_file, 'content_type': 'application/epub+zip'}
    changes = client.post(url + '/preview', query_string=params, **args).json
    assert changes['revised'] == [{'name': '第42章', 'index': 42}]
    assert not any(changes[k] for k in ('added', 'removed', 'reordered', 'metadata_changed'))
    updated = client.post(url, query_string=dict(params, revision=changes['revision']), **args)
    assert updated.status_code == 200
    with ZipFile(io.BytesIO(old_file)) as first, ZipFile(io.BytesIO(updated.data)) as second:
        a, b = [json.loads(z.read(MANIFEST))['chapters'] for z in (first, second)]
        assert [r['cid'] for r in a] == [r['cid'] for r in b]
        for n, word in ((42, '第42章重新下载的正文'), (70, '本章尚无已下载的正文')):
            page = ET.fromstring(second.read('EPUB/' + b[n - 1]['cid'] + '.xhtml'))
            assert word in ''.join(page.itertext())


def test_empty_book_and_bad_flag_are_rejected(book):
    client, directory, _ = book
    for f in directory.glob('*.cache'):
        f.unlink()
    path = '/api/books/missing-pages/epub/preview'
    for flag in ('1', 'true'):
        assert client.get(path, query_string={'keep_missing': flag}).status_code == 400


def test_browser_downloads_epub_before_and_after_repair(book, reader_browser, tmp_path, monkeypatch):
    from playwright.sync_api import expect

    from server import state

    _, directory, chapters = book
    monkeypatch.setattr(state, 'BOOKS_DIR', str(directory.parent))
    base, page = reader_browser
    page.set_viewport_size({'width': 390, 'height': 844})
    page.add_init_script("Object.defineProperty(window, 'showSaveFilePicker', {value:undefined})")
    page.goto(base + '/novel_detail?key=missing-pages')
    page.get_by_text('更多工具', exact=True).click()
    page.get_by_role('button', name='导出电子书').click()
    dialog = page.get_by_role('dialog', name='导出电子书')
    dialog.get_by_role('combobox').select_option('epub')
    dialog.get_by_label('排除明确推广独立页', exact=False).check()
    keep = dialog.get_by_label('在目录原位保留缺章，并注明原因')
    expect(keep).not_to_be_checked()
    keep.check()
    for missing, filename in ((2, 'before.epub'), (1, 'after.epub')):
        dialog.get_by_role('button', name='生成预览').click()
        expect(dialog.get_by_text(f'目录中有 {missing} 个缺章占位', exact=False)).to_be_visible()
        dialog.get_by_role('button', name='检查 EPUB 成品').click()
        expect(dialog.get_by_role('status')).to_contain_text('成品检查通过，共 70 章')
        with page.expect_download() as event:
            dialog.get_by_role('button', name='保存阅读版').click()
        path = tmp_path / filename
        event.value.save_as(path)
        with ZipFile(path) as archive:
            nav = ET.fromstring(archive.read('EPUB/nav.xhtml'))
            links = [a.text for a in nav.findall('.//{*}a')]
            assert links[41] == ('第42章 〔缺章〕' if missing == 2 else '第42章')
            assert links[69] == '第70章 〔缺章〕'
        if missing == 2:
            (directory / (cache_key_of(chapters[41]['url']) + '.cache')).write_text('第42章重新下载的正文。')


def test_volume_package_and_mail_preview_honor_the_same_choice(book, monkeypatch):
    from server import state

    client, directory, _ = book
    monkeypatch.setattr(state, 'BOOKS_DIR', str(directory.parent))
    volumes = '/api/books/missing-pages/volume-export'
    catalog = client.get(volumes).json
    selection = {'catalog': catalog['catalog'], 'volumes': [v['id'] for v in catalog['volumes']],
                 'formats': ['txt'], 'keep_missing': True, 'omit_promotions': True}
    report = client.post(volumes + '/preview', json=selection).json
    assert report['ready'] and report['files'][0]['placeholder_count'] == 2
    with client.post(volumes, json=dict(selection, revision=report['revision'])) as response:
        assert response.status_code == 200
        with ZipFile(io.BytesIO(response.data)) as package:
            txt = package.read(report['files'][0]['name']).decode()
            assert '第42章 〔缺章〕' in txt and '第70章 〔缺章〕' in txt
    url = '/reader-mail/missing-pages'
    assert '含 2 个缺章占位' in client.get(url + '?keep_missing=1&omit_promotions=1').get_data(as_text=True)
    assert '个缺章占位' not in client.get(url).get_data(as_text=True)


def test_missing_reason_is_rechecked_before_writing(book):
    client, directory, chapters = book
    metadata = directory / '_state.json'
    state = json.loads(metadata.read_text())
    state['completed'] = [chapters[69]['url']]
    metadata.write_text(json.dumps(state))
    options = {'keep_missing': '1'}
    report = preview(client, 'epub', **options)
    assert report['missing'][1]['reason'] == 'missing_cache'
    state.pop('completed')
    metadata.write_text(json.dumps(state))
    assert download(client, 'epub', report, **options).status_code == 409
