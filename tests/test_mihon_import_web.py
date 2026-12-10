"""Drive both real Web entries; inject transport faults separately from genuine imports."""
import gzip
import json
import time
from contextlib import closing
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import test_book_transfer
from werkzeug.formparser import parse_form_data
from werkzeug.test import EnvironBuilder

expect = pytest.importorskip('playwright.sync_api').expect
libraries = test_book_transfer.libraries
PATH = '/api/imports/mihon/'
SAMPLE = Path(__file__).with_name('fixtures') / 'mihon-library.tachibk'


def button(page, name):
    return page.get_by_role('button', name=name, exact=True)


def choose(page, name, raw):
    page.get_by_label('选择阅读器备份').set_input_files(
        {'name': name, 'mimeType': 'application/octet-stream', 'buffer': raw})


def open_import(base, page, parent):
    page.goto(base + parent)
    page.get_by_role('link', name='导入其他阅读器备份').click()
    expect(page.get_by_role('heading', name='导入其他阅读器备份')).to_be_visible()


@pytest.mark.parametrize('width', [320, 1280])
def test_suwayomi_missing_source_is_reviewed_before_import(reader_browser, libraries, tmp_path, monkeypatch, width):
    from requests.sessions import Session
    from server import manga_api, shelves

    _, use = libraries
    use('suwayomi-source')
    base, page = reader_browser
    page.set_viewport_size({'width': width, 'height': 820})
    errors = []
    page.on('pageerror', lambda err: errors.append(str(err)))
    page.on('console', lambda msg: errors.append(msg.text) if msg.type in ('error', 'warning') else None)
    def offline(*args, **kwargs):
        pytest.fail('Backup migration must not fetch a provider')
    monkeypatch.setattr(Session, 'send', offline)
    stores = [Path(p) for p in (manga_api.MANGA_FAV_FILE, manga_api.MANGA_HISTORY_FILE, shelves._path())]
    def snapshot():
        return [p.read_bytes() if p.exists() else None for p in stores]
    before = snapshot()
    open_import(base, page, '/library?view=settings')
    sample = SAMPLE.with_name('suwayomi-2.4.2373-harbour.tachibk')
    choose(page, sample.name, sample.read_bytes())
    target = page.get_by_label('Harbour Suwayomi 078', exact=True)
    expect(target).to_be_disabled()
    source = page.get_by_role('combobox', name='来源 2499283573021220255')
    source.select_option('copymanga')
    expect(page.get_by_role('status')).to_contain_text('预览完成')
    expect(target).to_be_disabled()
    source.select_option('mangadex')
    expect(target).to_be_enabled()
    target.check()
    expect(button(page, '确认导入（1 部）')).to_be_enabled()
    source.select_option('')
    expect(target).to_be_disabled()
    expect(button(page, '确认导入（0 部）')).to_be_disabled()
    source.select_option('mangadex')
    expect(target).to_be_enabled()
    expect(target).not_to_be_checked()
    assert snapshot() == before
    target.check()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.evaluate('window.scrollTo({top:0,behavior:"instant"})')
    page.screenshot(path=tmp_path / f'suwayomi-mapping-{width}.png', full_page=True)
    button(page, '确认导入（1 部）').click()
    expect(page.get_by_role('status')).to_contain_text('已导入 1 部')
    key = 'mangadex:76baaf07-5678-4e79-b345-000000000078'
    current = snapshot()
    record = json.loads(current[1])[key]
    assert record['pos'] == 'Tide 3 P2' and len(record['read_chapter_ids']) == 2
    assert list(json.loads(current[0])) == [key]
    button(page, '重新预览').click()
    expect(target).to_be_enabled()
    expect(source).to_have_value('mangadex')
    target.check()
    button(page, '确认导入（1 部）').click()
    expect(page.get_by_role('status')).to_contain_text('已是最新 1 部')
    assert snapshot() == current and not errors
    choose(page, SAMPLE.name, SAMPLE.read_bytes())
    expect(page.get_by_role('combobox', name='来源 测试旧源')).to_have_value('')
    expect(page.get_by_label('潮汐图录', exact=True)).to_be_enabled()


def test_backup_selected_before_import_script_is_ready(reader_browser, libraries):
    _, use = libraries
    use('early-selection')
    base, page = reader_browser
    page.goto(base + '/library?tab=recent')
    held, requests = [], []
    page.route('**/static/js/mihon_import.js', lambda route: held.append(route))
    page.on('request', lambda req: requests.append(urlsplit(req.url).path) if PATH in req.url else None)
    with page.expect_request('**/static/js/mihon_import.js'):
        page.get_by_role('link', name='导入其他阅读器备份').click()
    try:
        picker = page.get_by_label('选择阅读器备份')
        with page.expect_file_chooser() as chooser:
            picker.press('Enter')
        chooser.value.set_files(str(SAMPLE))
        assert picker.evaluate('(input) => input.files[0].name') == SAMPLE.name
        assert requests == []
    finally:
        held[0].continue_()
    expect(page.get_by_role('status')).to_contain_text('预览完成')
    expect(button(page, '确认导入（0 部）')).to_be_disabled()
    assert requests == [PATH + 'preview']


def multipart(request):
    with closing(EnvironBuilder(method='POST', input_stream=BytesIO(request.post_data_buffer),
                                content_type=request.headers['content-type'])) as env:
        _, fields, files = parse_form_data(env.get_environ())
        with closing(files['backup']) as backup:
            return backup.filename, backup.read(), fields.to_dict()


def test_partial_failures_retain_selection_and_bind_every_retry(reader_browser):
    base, page = reader_browser
    raw = b'\x1f\x8b\x00binary transport fixture'
    rows = [{'id': f'row-{i}', 'version': f'v1-{i}', 'title': f'潮汐图录 {i}', 'source_name': '合成来源',
             'source': 'baozi', 'key': f'edition-{i}', 'status': 'ready', 'reason': '',
             'favorite': True, 'groups': ['海洋'], 'read_count': 3, 'unmatched_read_count': 1, 'can_resume': True}
            for i in range(32)]
    rows[-1].update(status='unmatched', reason='来源无法唯一定位')
    previews, applies = [], []

    def api(route):
        name, content, fields = multipart(route.request)
        assert name == '合成.tachibk' and content == raw
        if route.request.url.endswith('/preview'):
            previews.append(fields)
            assert fields == {}
            return route.fulfill(json={'format': 'Mihon', 'revision': f'r{len(previews)}', 'rows': rows})
        applies.append(fields)
        selected = json.loads(fields['selected'])
        assert json.loads(fields['options']) == {'favorites': False, 'groups': True, 'read': True, 'resume': False}
        if len(applies) == 1:
            assert selected == [{'id': row['id'], 'version': row['version']} for row in (rows[0], rows[30])]
            assert fields['revision'] == 'r1'
            return route.fulfill(json={'ok': True, 'rows': [
                {'id': 'row-0', 'title': rows[0]['title'], 'status': 'imported', 'message': '已导入分组和已读'},
                {'id': 'row-30', 'title': rows[30]['title'], 'status': 'failed', 'message': '存储忙，请重试'}]})
        assert selected == [{'id': 'row-30', 'version': rows[30]['version']}]
        assert fields['revision'] == f'r{len(applies)}'
        if len(applies) == 2:
            return route.fulfill(status=409, json={'error': '本地书目已变化'})
        route.fulfill(json={'ok': True, 'rows': [
            {'id': 'row-30', 'title': rows[30]['title'], 'status': 'unchanged', 'message': '记录已存在'}]})

    page.route('**' + PATH + '*', api)
    open_import(base, page, '/library?view=settings')
    choose(page, '合成.tachibk', raw)
    expect(button(page, '确认导入（0 部）')).to_be_disabled()
    page.get_by_role('checkbox', name='收藏', exact=True).uncheck()
    page.get_by_role('checkbox', name='续读位置', exact=True).uncheck()
    page.get_by_label('潮汐图录 0', exact=True).check()
    button(page, '下一页').press('Enter')
    expect(page.get_by_label('潮汐图录 31')).to_be_disabled()
    expect(page.get_by_text('未匹配：来源无法唯一定位')).to_be_visible()
    page.get_by_label('潮汐图录 30').check()
    assert not applies
    button(page, '确认导入（2 部）').press('Enter')
    expect(page.get_by_role('status')).to_contain_text('失败 1 部')
    expect(page.get_by_text('导入失败：存储忙，请重试')).to_be_visible()
    expect(page.get_by_label('潮汐图录 30')).to_be_checked()
    expect(button(page, '确认导入（1 部）')).to_be_disabled()
    rows[30]['version'] = 'rechecked-30'
    button(page, '重新预览').press('Enter')
    expect(page.get_by_label('潮汐图录 0', exact=True)).not_to_be_checked()
    button(page, '下一页').click()
    expect(page.get_by_text('上次导入失败：存储忙，请重试')).to_be_visible()
    button(page, '确认导入（1 部）').click()
    expect(page.get_by_role('status')).to_contain_text('本地书目已变化')
    expect(button(page, '确认导入（1 部）')).to_be_disabled()
    button(page, '重新预览').click()
    expect(button(page, '确认导入（1 部）')).to_be_enabled()
    button(page, '确认导入（1 部）').press('Enter')
    expect(page.get_by_role('status')).to_contain_text('已是最新 1 部')
    assert len(previews) == len(applies) == 3
    page.get_by_role('link', name='返回设置').click()
    assert page.url == base + '/library?view=settings'


def test_validation_and_replacing_pending_file(reader_browser):
    base, page = reader_browser
    held = []
    page.route('**' + PATH + 'preview', lambda route: held.append(route))
    open_import(base, page, '/library?tab=downloaded')
    with page.expect_request('**' + PATH + 'preview'):
        choose(page, '旧档.proto.gz', b'old file')
    choose(page, '另一份.zip', b'zip')
    expect(page.get_by_role('status')).to_contain_text('32 MiB')
    held.pop().fulfill(json={'format': 'Mihon', 'revision': 'obsolete', 'rows': []})
    expect(page.get_by_role('heading', name='核对导入内容')).to_be_hidden()
    expect(button(page, '重新预览')).to_be_hidden()
    # A real browser File checks the exact binary size limit without an upload.
    page.locator('#backup').evaluate("""input => {
      const dt = new DataTransfer();
      dt.items.add(new File([new Uint8Array(32 * 1024 * 1024 + 1)], '大备份.tachibk'));
      input.files = dt.files; input.dispatchEvent(new Event('change', {bubbles:true}));
    }""")
    expect(page.get_by_role('status')).to_contain_text('最大 32 MiB')
    assert not held
    button(page, '清除所选文件').click()
    expect(page.get_by_label('选择阅读器备份')).to_be_focused()
    page.get_by_role('link', name='返回已下载').click()
    assert urlsplit(page.url).query == 'tab=downloaded'


@pytest.mark.parametrize('width,filename', [(320, '海洋.proto.gz'), (1280, '海洋.tachibk')])
def test_real_backup_preview_apply_reimport_and_readback(reader_browser, libraries, tmp_path, monkeypatch, width, filename):
    from requests.sessions import Session

    from server import manga_api, shelves, state

    client, use = libraries
    use('mihon-library')
    base, page = reader_browser
    page.set_viewport_size({'width': width, 'height': 740})
    page.set_default_timeout(7000)
    prefix = '11111111-2222-4333-8444-000000000'
    key = prefix + '100'
    c1, c2, c3, appendix = [prefix + f'{i:03}' for i in range(1, 5)]
    # The backup's unmatched chapter has exactly the same name as this real local chapter.
    chapters = [{'id': cid, 'name': name} for cid, name in
                [(c2, '灯塔'), (appendix, '附录'), (c1, '海湾'), (c3, '礁石')]]
    folder = Path(state.MANGA_CACHE_DIR) / 'mangadex' / key
    folder.mkdir(parents=True)
    (folder / '_info_full.json').write_text(json.dumps({'ts': time.time(), 'data': {
        'id': key, 'source': 'mangadex', 'title': '潮汐图录', 'volumes': [], 'chapters': chapters}}))
    monkeypatch.setattr(state, '_manga_chapters_cache', {})
    raw = SAMPLE.read_bytes()
    external = []
    page.on('request', lambda req: external.append(req.url) if req.url.startswith(('http:', 'https:'))
            and not req.url.startswith(base + '/') else None)

    def forbid_provider(session, request, **kwargs):
        external.append(request.url)
        pytest.fail('Unexpected outbound request: ' + request.url)

    monkeypatch.setattr(Session, 'send', forbid_provider)
    if width == 320:
        assert client.post('/api/manga/history', json={'source': 'mangadex', 'comic_id': key, 'title': '潮汐图录',
                           'chapter_id': c2, 'chapter_label': '灯塔', 'idx': 0, 'pos': '灯塔 P4'}).status_code == 200
    stores = [Path(manga_api.MANGA_FAV_FILE), Path(shelves._path()), Path(manga_api.MANGA_HISTORY_FILE)]

    def snapshot():
        return [file.read_bytes() if file.exists() else None for file in stores]

    def history():
        return page.request.get(base + '/api/manga/history', params={'source': 'mangadex', 'comic_id': key}).json()['history']

    before = snapshot()
    open_import(base, page, '/library?view=settings' if width == 320 else '/library?tab=recent')
    calls = []
    page.on('request', lambda req: calls.append(urlsplit(req.url).path) if '/api/' in req.url else None)
    backup = tmp_path / filename
    backup.write_bytes(raw)
    with page.expect_file_chooser() as chooser:
        page.get_by_label('选择阅读器备份').press('Enter')
    with page.expect_response('**' + PATH + 'preview') as preview:
        chooser.value.set_files(backup)
    assert preview.value.ok and preview.value.json()['format'] == 'Mihon'
    target = page.get_by_role('listitem').filter(has=page.get_by_label('潮汐图录', exact=True))
    expect(target).to_contain_text('可定位已读 2 话，另有 1 话未能按章节 URL 定位')
    expect(page.get_by_label('同名的其他版本')).to_be_disabled()
    assert snapshot() == before and calls == [PATH + 'preview']
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.get_by_label('潮汐图录', exact=True).check()
    page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
    page.screenshot(path=tmp_path / f'mihon-preview-{width}.png', full_page=True)
    if width == 320:
        for name in ('收藏', '已读章节', '续读位置'):
            page.get_by_role('checkbox', name=name, exact=True).uncheck()
        submit = button(page, '确认导入（1 部）')
        submit.scroll_into_view_if_needed()
        box = submit.bounding_box()
        touch = page.context.new_cdp_session(page)
        touch.send('Emulation.setTouchEmulationEnabled', {'enabled': True})
        point = {'x': box['x'] + box['width'] / 2, 'y': box['y'] + box['height'] / 2}
        touch.send('Input.dispatchTouchEvent', {'type': 'touchStart', 'touchPoints': [point]})
        touch.send('Input.dispatchTouchEvent', {'type': 'touchEnd', 'touchPoints': []})
        expect(page.get_by_role('status')).to_contain_text('已导入 1 部')
        group_only = snapshot()
        assert group_only[0] == before[0] and group_only[1] != before[1] and group_only[2] == before[2]
        button(page, '重新预览').click()
        expect(page.get_by_label('潮汐图录', exact=True)).to_be_enabled()
        for name in ('收藏', '已读章节', '续读位置'):
            page.get_by_role('checkbox', name=name, exact=True).check()
        page.get_by_label('潮汐图录', exact=True).check()
    with page.expect_response('**' + PATH + 'apply') as applied:
        button(page, '确认导入（1 部）').press('Enter')
    expect(page.get_by_role('status')).to_contain_text('已导入 1 部')
    result = snapshot()
    button(page, '重新预览').click()
    button(page, '全选可导入作品').click()
    with page.expect_response('**' + PATH + 'apply') as repeated:
        button(page, '确认导入（1 部）').click()
    expect(page.get_by_role('status')).to_contain_text('已是最新 1 部')
    assert snapshot() == result and not set(calls) - {PATH + 'preview', PATH + 'apply'}
    receipts = {'preview': preview.value.json(), 'apply': applied.value.json(), 'repeat': repeated.value.json()}
    (tmp_path / 'responses.json').write_text(json.dumps(receipts, indent=2, ensure_ascii=False))
    favorite, = json.loads(result[0]).items()
    assert favorite[0] == 'mangadex:' + key and favorite[1]['title'] == '潮汐图录'
    disk_record, = json.loads(result[2]).values()
    record, = history()
    expected_ids = {c1, c2, c3} if width == 320 else {c1, c3}
    for rec in (disk_record, record):
        assert set(rec['read_chapter_ids']) == expected_ids
        assert (rec['chapter_id'], rec['pos']) == ((c2, '灯塔 P4') if width == 320 else (c3, '礁石 P7'))
    group, = [g for g in page.request.get(base + '/api/shelves').json()['groups'] if g['name'] == '海洋']
    assert group['count'] == 1
    page.goto(base + '/shelves?group=' + group['id'])
    expect(page.locator('#rows')).to_contain_text('潮汐图录')
    # The ordinary favorites tab has an independent startup update policy. Reuse
    # its per-engine session receipt so this local readback doesn't start a crawl.
    instance = page.request.get(base + '/api/health').json()['runtime']['instance_id']
    page.evaluate("id => sessionStorage.setItem('manga-favorite-update-check:' + id, '1')", instance)
    page.goto(base + '/library?tab=favorites')
    card = page.locator('#favorite-manga-books a').filter(has_text='潮汐图录').first
    expect(card).to_be_visible()
    card.click()
    expect(page.locator('#chapters .chap-item.read')).to_have_count(len(expected_ids))
    expect(page.locator('#chapters .chap-item.read').filter(has_text='附录')).to_have_count(0)
    page.screenshot(path=tmp_path / f'mihon-catalog-{width}.png')
    assert not external


def test_real_changed_catalog_and_failed_group_can_be_retried(reader_browser, libraries, tmp_path):
    from server import manga_api, state

    client, use = libraries
    use('mihon-retry')
    base, page = reader_browser
    page.set_viewport_size({'width': 390, 'height': 800})
    assert client.post('/api/shelves', json={'op': 'create', 'name': '海洋', 'rule': {'kind': 'manga'}}).json['ok']
    open_import(base, page, '/library?view=settings')
    choose(page, SAMPLE.name, SAMPLE.read_bytes())
    target = page.get_by_label('潮汐图录', exact=True)
    target.check()
    key = '11111111-2222-4333-8444-000000000100'
    cid = '11111111-2222-4333-8444-000000000001'
    cache = Path(state.MANGA_CACHE_DIR) / 'mangadex' / key
    cache.mkdir(parents=True)
    (cache / '_info_full.json').write_text(json.dumps({'ts': time.time(), 'data': {
        'title': '潮汐图录', 'chapters': [{'id': cid, 'name': '海湾'}]}}))
    with page.expect_response('**' + PATH + 'apply') as stale:
        button(page, '确认导入（1 部）').click()
    assert stale.value.status == 409
    expect(target).to_be_checked()
    expect(button(page, '确认导入（1 部）')).to_be_disabled()
    button(page, '重新预览').click()
    expect(page.get_by_text('可定位已读 1 话', exact=False)).to_be_visible()
    button(page, '确认导入（1 部）').click()
    expect(page.get_by_role('status')).to_contain_text('失败 1 部')
    row = page.get_by_role('listitem').filter(has=target)
    expect(row).to_contain_text('导入失败')
    expect(target).to_be_checked()
    assert not Path(manga_api.MANGA_FAV_FILE).exists() and not Path(manga_api.MANGA_HISTORY_FILE).exists()
    page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
    page.screenshot(path=tmp_path / 'mihon-retry-390.png', full_page=True)
    button(page, '重新预览').click()
    page.get_by_role('checkbox', name='分组', exact=True).uncheck()
    button(page, '确认导入（1 部）').click()
    expect(page.get_by_role('status')).to_contain_text('已导入 1 部')
    record, = client.get('/api/manga/history').json['history']
    assert record['read_chapter_ids'] == [cid] and 'chapter_id' not in record
    # An ambiguous duplicate in the backup is a separate reportable unmatched row.
    duplicate = gzip.compress(gzip.decompress(SAMPLE.read_bytes()) * 2, mtime=0)
    choose(page, '重复作品.tachibk', duplicate)
    expect(page.get_by_role('listitem')).to_have_count(4)
    expect(page.get_by_text('共 4 部，可导入 0 部，未匹配 4 部。', exact=False)).to_be_visible()
    expect(button(page, '确认导入（0 部）')).to_be_disabled()
