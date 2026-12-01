"""Exercise catalog search and computed shelves from the visible Web library."""
import json
from urllib.parse import parse_qs, urlsplit

from novel_detail_web_actions import open_novel_tools

from manga_detail_web_actions import open_manga_tools

import pytest


QUERY = '"港区 调查" -增刊 author:林岑 tag:航运'
TITLE = '港区 调查'
RULE = dict(q=QUERY, kind='novel', status='unstarted')


@pytest.fixture
def collection(tmp_path, monkeypatch, reader_browser):
    import app
    from server import manga_api, novel_api, state

    # Opening /library also schedules an unrelated upstream favorite-update job.
    reader_browser[1].route(
        lambda url: urlsplit(url).path == '/api/manga/favorites/check-updates',
        lambda route: route.fulfill(json={'ok': True, 'running': False, 'checked': 0}),
    )

    paths = dict(DATA_DIR=tmp_path, BOOKS_DIR=tmp_path / 'books',
                 BOOK_PROGRESS_FILE=tmp_path / 'book_progress.json',
                 MANGA_HISTORY_FILE=tmp_path / 'history.json', MANGA_FAV_FILE=tmp_path / 'fav.json',
                 MANGA_LIBRARY_FILE=tmp_path / 'manga.json', MANGA_DOWNLOADS_DIR=tmp_path / 'downloads',
                 MANGA_CACHE_DIR=tmp_path / 'cache')
    for module in (state, novel_api, manga_api):
        for name, path in paths.items():
            if hasattr(module, name):
                monkeypatch.setattr(module, name, str(path))

    def novel(key, title, author='林岑', tags=('航运',)):
        folder = paths['BOOKS_DIR'] / key
        folder.mkdir(parents=True)
        state_file = dict(book=dict(name=title, author=author, tags=tags),
                          chapters=[dict(name='第一章 码头', url='https://example.org/chapter')])
        (folder / '_state.json').write_text(json.dumps(state_file), encoding='utf-8')

    novel('port', TITLE)
    novel('supplement', TITLE + '增刊')
    novel('unrelated', '港区的近岸调查')
    novel('other-author', TITLE + '旧版', author='吴铭')
    novel('other-tag', TITLE + '译本', tags=['地质'])
    paths['MANGA_FAV_FILE'].write_text(json.dumps({
        'copymanga:harbor': dict(title=TITLE + '图志', author='林岑', tags=['航运'])
    }), encoding='utf-8')
    return app.app.test_client(), novel


def search(page, q='', kind='', status=''):
    form = page.locator('#catalog-form')
    form.get_by_role('searchbox').fill(q)
    form.get_by_label('作品类型').select_option(kind)
    form.get_by_label('阅读状态').select_option(status)
    form.get_by_role('button', name='搜索', exact=True).click()


def fits(page):
    assert page.evaluate("""() => [...document.querySelectorAll('main input, main button, main select, main a')]
        .filter(el => el.getClientRects().length)
        .every(el => el.getBoundingClientRect().left >= -1 && el.getBoundingClientRect().right <= innerWidth + 1)""")


@pytest.mark.parametrize('width', [1180, 320])
def test_catalog_search_detail_paging_and_back(reader_browser, collection, width, tmp_path):
    _, novel = collection
    for i in range(40):
        novel(f'ledger-{i:02}', f'{TITLE}卷{i:02}')
    base, page = reader_browser
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' else None)
    page.set_viewport_size(dict(width=width, height=780))
    page.goto(base + '/library')
    page.get_by_role('link', name='跨书目搜索').click()
    page.get_by_role('heading', name='跨书目搜索').wait_for()
    assert '跨书目搜索' in page.title()
    search(page, QUERY)
    page.get_by_text('共 42 部', exact=True).wait_for()
    search(page, **RULE)
    page.get_by_text('共 41 部', exact=True).wait_for()
    assert page.locator('#rows .shelf-row').count() == 40
    fits(page)
    page.screenshot(path=tmp_path / f'catalog-{width}.png')
    page.get_by_role('button', name='下一页').click()
    page.get_by_text('2 / 2', exact=True).wait_for()
    results_url = page.url
    page.get_by_role('link', name=TITLE + '卷39', exact=True).click()
    page.wait_for_url('**/novel_detail?*')
    assert parse_qs(urlsplit(page.url).query)['key'] == ['ledger-39']
    page.go_back()
    page.get_by_text('2 / 2', exact=True).wait_for()
    assert page.url == results_url
    assert page.get_by_role('searchbox').input_value() == QUERY
    assert page.get_by_role('combobox', name='阅读状态').input_value() == 'unstarted'
    page.go_back()
    page.get_by_text('1 / 2', exact=True).wait_for()
    search(page, q=QUERY, kind='manga', status='unstarted')
    page.get_by_text('共 1 部', exact=True).wait_for()
    comic = page.get_by_role('link', name=TITLE + '图志')
    assert parse_qs(urlsplit(comic.get_attribute('href')).query) == {
        'source': ['copymanga'], 'id': ['harbor'], 'author': ['林岑'], 'tags': ['航运']}
    search(page, q=QUERY, kind='manga', status='dropped')
    page.get_by_text('没有匹配的作品，可调整搜索条件。').wait_for()
    assert page.locator('#rows .shelf-row').count() == 0
    assert not errors


def test_save_edit_conflict_and_automatic_membership(reader_browser, collection, tmp_path):
    client, novel = collection
    base, page = reader_browser
    page.set_viewport_size(dict(width=320, height=700))
    page.goto(base + '/library')
    page.get_by_role('link', name='跨书目搜索').click()
    search(page, **RULE)
    page.get_by_text('共 1 部', exact=True).wait_for()
    results_url = page.url
    page.get_by_role('button', name='保存为智能分组').click()
    dialog = page.get_by_role('dialog')
    dialog.get_by_label('智能分组名称').fill('稍后读')
    dialog.get_by_role('button', name='保存', exact=True).click()
    dialog.get_by_text('已有同名分组', exact=False).wait_for()
    dialog.get_by_label('智能分组名称').fill('港务研究')
    dialog.get_by_role('button', name='保存', exact=True).click()
    page.get_by_role('heading', name='港务研究').wait_for()
    gid = parse_qs(urlsplit(page.url).query)['group'][0]
    path = '/api/shelves/' + gid
    summary = client.get(path).json['group']
    assert summary['rule'] == RULE
    assert page.get_by_role('link', name='← 搜索结果').get_attribute('href') == results_url

    novel('records', TITLE + '档案')
    page.reload()
    page.get_by_text('共 2 部', exact=True).wait_for()
    assert page.get_by_role('button', name='移出', exact=True).count() == 0
    assert page.get_by_role('button', name='排列作品').count() == 0
    page.get_by_role('link', name=TITLE, exact=True).click()
    open_novel_tools(page)
    page.get_by_role('link', name='书架分组').click()
    smart = page.locator('.shelf-row').filter(has_text='港务研究')
    smart.get_by_text('已自动收录', exact=False).wait_for()
    assert smart.get_by_role('button').count() == 0
    page.get_by_role('button', name='稍后读，加入', exact=True).wait_for()
    page.go_back()
    page.go_back()
    page.get_by_role('heading', name='港务研究').wait_for()

    # A status change and another editor's update arrive while this dialog is open.
    page.get_by_role('button', name='编辑规则').click()
    assert dialog.get_by_role('searchbox').input_value() == QUERY
    dialog.get_by_role('searchbox').fill('草稿')
    item = dict(kind='novel', key='port', title=TITLE)
    assert client.post('/api/reading-status', json=dict(item=item, revision=0, status='paused')).json['status'] == 'paused'
    changed = dict(RULE, status='reading')
    assert client.post('/api/shelves', json=dict(op='rule', id=gid, revision=summary['revision'], rule=changed)).json['ok']
    dialog.get_by_role('button', name='保存', exact=True).click()
    dialog.get_by_text('分组已变化', exact=False).wait_for()
    assert dialog.get_by_role('searchbox').input_value() == '草稿'
    assert dialog.get_by_role('button', name='保存', exact=True).is_disabled()
    dialog.get_by_role('button', name='载入最新规则').click()
    dialog.get_by_text('已载入最新规则', exact=False).wait_for()
    assert dialog.get_by_label('阅读状态').input_value() == 'reading'
    dialog.get_by_label('阅读状态').select_option('paused')
    fits(page)
    page.screenshot(path=tmp_path / 'rule-editor-320.png')
    dialog.get_by_role('button', name='保存', exact=True).click()
    page.get_by_text('已保存规则，目录已更新').wait_for()
    assert page.locator('#rows a').all_text_contents() == [TITLE]
    assert client.get(path).json['group']['rule'] == dict(RULE, status='paused')
    page.get_by_role('button', name='随机选一本').click()
    page.locator('#picked').get_by_role('link', name=TITLE, exact=True).wait_for()
    assert client.post('/api/reading-status', json=dict(item=item, revision=1, status='dropped')).json['status'] == 'dropped'
    page.reload()
    page.get_by_text('暂无符合规则的作品', exact=False).wait_for()
    page.goto(base + '/library')
    page.get_by_role('link', name='书架分组').click()
    group_row = page.locator('.shelf-row').filter(has_text='港务研究')
    group_row.get_by_text('智能分组 · 0 部').wait_for()
    group_row.get_by_role('link', name='港务研究').click()
    page.get_by_role('button', name='编辑规则').wait_for()


def test_search_error_then_retry_from_library(reader_browser, collection):
    base, page = reader_browser
    page.goto(base + '/library')
    page.route('**/api/shelves/search?*', lambda route: route.fulfill(status=503, body='Unavailable'), times=1)
    page.get_by_role('link', name='跨书目搜索').click()
    page.get_by_text('书架响应异常（HTTP 503）', exact=False).wait_for()
    page.get_by_role('button', name='刷新').click()
    page.get_by_text('共 6 部', exact=True).wait_for()
    search(page, q='"未闭合')
    page.get_by_text('请检查搜索词的引号和转义符').wait_for()
    assert page.get_by_role('searchbox').input_value() == '"未闭合'
    assert page.locator('#rows').inner_text() == ''
    search(page, **RULE)
    page.get_by_role('link', name=TITLE, exact=True).wait_for()


def search_stream(route, groups, initial=None):
    events = [dict(groups=groups if initial is None else initial, done=1, total=1),
              dict(finished=True, groups=groups, total=1)]
    route.fulfill(content_type='text/event-stream', body=''.join('data: ' + json.dumps(e) + '\n\n' for e in events))


def add_from_detail(page):
    if urlsplit(page.url).path == '/novel_detail':
        open_novel_tools(page)
    page.get_by_role('link', name='书架分组').click()
    with page.expect_request(lambda req: req.method == 'POST' and urlsplit(req.url).path == '/api/shelves') as sent:
        page.get_by_role('button', name='稍后读，加入', exact=True).click()
    page.get_by_role('button', name='稍后读，已加入', exact=True).wait_for()
    body = sent.value.post_data_json
    assert (body['op'], body['id']) == ('add', 'later')
    return body['item']


def test_remote_novel_uses_selected_edition_on_search_and_source_switch(reader_browser, collection):
    client, _ = collection
    base, page = reader_browser
    first = dict(source_uid='edition-a', book_url='https://example.org/a', source_name='甲版')
    second = dict(source_uid='edition-b', book_url='https://example.org/b', source_name='乙版',
                  author='乙版编者', tags=['口述史', '港务'])
    groups = [dict(name='港口档案', author='汇总作者', tags=['汇总标签'], sources=[first, second])]
    early = [dict(groups[0], sources=[first, dict(second, tags=[])])]
    page.route('**/api/search/stream?*', lambda route: search_stream(route, groups, early))
    page.route('**/api/search-toc*', lambda route: route.fulfill(json=dict(ok=True, chapters=[])))
    page.route('**/api/search-detail', lambda route: route.fulfill(json=(
        dict(ok=True, name='港口档案', author='林岑') if route.request.post_data_json['source_uid'] == 'edition-b'
        else dict(ok=False, error='该版详情暂不可用'))))
    page.goto(base + '/')
    page.get_by_label('书名或作者').fill('港口档案')
    page.get_by_label('书名或作者').press('Enter')
    page.get_by_label('选择下载来源').select_option('1')
    page.get_by_role('button', name='查看详情').click()
    assert parse_qs(urlsplit(page.url).query)['source_uid'] == ['edition-b']
    item = add_from_detail(page)
    assert (item['source'], item['url'], item['author'], item['tags']) == (
        'edition-b', second['book_url'], '林岑', ['口述史', '港务'])
    page.get_by_role('link', name='← 返回作品').click()
    pending = []
    page.route('**/api/search-detail', lambda route: pending.append(route))
    with page.expect_request(lambda req: urlsplit(req.url).path == '/api/search-detail'
                             and req.post_data_json['source_uid'] == 'edition-a'):
        page.get_by_role('combobox', name='切换书源').select_option('0')
    assert page.locator('#shelf-picker').is_hidden()
    pending[-1].fulfill(json=dict(ok=False, error='该版详情暂不可用'))
    other = add_from_detail(page)
    assert other['source'] == 'edition-a' and other['url'] == first['book_url']
    assert 'author' not in other and 'tags' not in other
    result = client.get('/api/shelves/search', query_string=dict(q='author:林岑 tag:口述史')).json
    assert [(row['source'], row['url']) for row in result['entries']] == [('edition-b', second['book_url'])]


@pytest.mark.parametrize(('multi_source', 'detail_has_metadata'), [(False, False), (False, True), (True, False)])
def test_remote_manga_detail_and_search_metadata(reader_browser, collection, multi_source, detail_has_metadata):
    client, _ = collection
    base, page = reader_browser
    groups = [dict(title='港口图志', author=author, tags=tags,
                   sources=[dict(source='copymanga', id=key, source_name='拷贝')])
              for key, author, tags in [('east', '东港编者', ['东岸']), ('west', '西港编者', ['港务', '测绘'])]]
    if multi_source:
        groups = [dict(title='港口图志', author='汇总作者', tags=['汇总标签'], sources=[
            dict(source='mangadex', id='east', source_name='东港版', author='东港编者', tags=['东岸']),
            dict(source='copymanga', id='west', source_name='西港版', author='西港编者', tags=['港务', '测绘'])])]
    page.route('**/api/manga/search/stream?*', lambda route: search_stream(route, groups))
    detail = dict(title='港口图志', chapters=[], tags=[])
    if detail_has_metadata:
        detail.update(author=['林岑', '江临'], tags='档案，地理')
    page.route('**/api/manga/copymanga/west', lambda route: route.fulfill(json=detail))
    page.goto(base + '/manga')
    page.get_by_label('漫画名或禁漫码').fill('港口图志')
    page.locator('#manga-search-row').get_by_role('button', name='搜索', exact=True).click()
    cards = page.locator('#results .manga-card')
    if multi_source:
        cards.get_by_text('港口图志', exact=True).click()
        page.get_by_role('dialog').get_by_role('button', name='西港版').click()
    else:
        cards.filter(has_text='西港编者').press('Enter')
    open_manga_tools(page)
    item = add_from_detail(page)
    author, tags = ('林岑、江临', ['档案', '地理']) if detail_has_metadata else ('西港编者', ['港务', '测绘'])
    assert (item['kind'], item['key'], item['source'], item['local']) == ('manga', 'west', 'copymanga', False)
    assert (item['author'], item['tags']) == (author, tags)
    rows = client.get('/api/shelves/search', query_string=dict(kind='manga', q='tag:' + tags[-1])).json['entries']
    assert [(row['key'], row['author']) for row in rows] == [('west', author)]
