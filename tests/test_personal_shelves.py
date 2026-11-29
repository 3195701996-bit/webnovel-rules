import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

import pytest

from engine.app_utils import book_key_of

ROOT = '/api/shelves'


@pytest.fixture
def shelf(tmp_path, monkeypatch):
    import app
    from server import novel_api, state
    for module in (novel_api, state):
        monkeypatch.setattr(module, 'DATA_DIR', str(tmp_path))
        monkeypatch.setattr(module, 'BOOKS_DIR', str(tmp_path / 'books'))
    return app.app.test_client()


def change(client, op, gid='later', **kwargs):
    return client.post(ROOT, json={'op': op, 'id': gid, **kwargs})


def test_edition_identity_and_independent_memberships(shelf, tmp_path):
    gid = change(shelf, 'create', name='旅行').json['id']
    assert change(shelf, 'create', name='旅行').json['id'] == gid
    remote = dict(kind='novel', title='同名', source='src1', url='https://example.org/a')
    key = book_key_of(remote['source'], remote['url'])
    local = dict(kind='novel', title='同名', key=key)
    manga = dict(kind='manga', title='同名', source='copymanga_web', key=key, local=True)
    for work in (remote, local, manga, dict(manga, source='copymanga'), dict(remote, source='src2')):
        assert change(shelf, 'add', item=work).json['ok']
    assert change(shelf, 'add', gid, item=dict(manga, source='copymanga', local=False)).json['ok']
    assert change(shelf, 'add', gid, item=local).json['ok']
    assert change(shelf, 'add', gid, item=remote).json['ok']
    out = shelf.get(ROOT + '/later').json
    assert out['total'] == 3
    assert [i.get('local') for i in out['entries']] == [None, True, None]
    assert not out['entries'][-1]['cached']
    assert shelf.get(ROOT, query_string={**manga, 'local':'1'}).json['groups'][0]['contains']
    assert not shelf.get(ROOT + '/' + gid).json['entries'][-1]['local']
    state_file = tmp_path / 'books' / key / '_state.json'
    state_file.parent.mkdir(parents=True)
    state_file.write_text('{"chapters":[]}')
    examples = [state_file, state_file.with_name('ch.cache'), tmp_path / 'book_progress.json',
                tmp_path / 'manga' / '_favorites.json', tmp_path / 'manga' / '_history.json']
    for path in examples[1:]:
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(b'original')
    before = {path: path.read_bytes() for path in examples}
    assert shelf.get(ROOT + '/later').json['entries'][-1]['cached']
    assert change(shelf, 'remove', item=local).json['ok']
    assert change(shelf, 'remove', item=local).json['ok']
    assert shelf.get(ROOT, query_string=local).json['groups'][1]['contains']
    assert change(shelf, 'delete', gid, revision=0).status_code == 409
    rev = shelf.get(f'{ROOT}/{gid}').json['group']['revision']
    rev = change(shelf, 'rename', gid, revision=rev, name='出行').json['revision']
    assert change(shelf, 'delete', gid, revision=rev).json['ok']
    assert shelf.get(ROOT + '/' + gid).status_code == 404
    assert shelf.get(ROOT + '/later').json['total'] == 2
    assert all(path.read_bytes() == data for path, data in before.items())


def test_concurrent_paging(shelf):
    from app import app
    def save(i):
        with app.test_client() as client:
            return change(client, 'add', item=dict(kind='novel',key=str(i),title=f'书 {i:02}')).status_code
    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(save, list(range(45))*2)) == {200}
    first = shelf.get(ROOT+'/later').json
    last = shelf.get(ROOT+'/later?page=999').json
    assert first['total'] == first['group']['revision'] == 45
    assert (len(first['entries']), last['page'], last['pages'], len(last['entries'])) == (40,2,2,5)
    ids = [entry['key'] for entry in first['entries']+last['entries']]
    assert len(set(ids)) == 45
    assert shelf.get(ROOT + '/later?q=书+04').json['entries'][0]['key'] == '4'
    assert shelf.get(ROOT + '/later?page=abc').status_code == 400
    assert change(shelf, 'delete', revision=45).status_code == 400


@pytest.mark.parametrize('work', [
    dict(kind='manga', key='../a', source='xx'), dict(kind='novel', key='..'),
    dict(kind='novel',source='s', url='file:///bad'),
    dict(kind='novel',source='s',key='wrong',url='https://example.org'),
    dict(kind='manga',source='x',key='y',local='false')])
def test_invalid_edition(shelf, work):
    assert change(shelf, 'add', item={**work, 'title':'测试'}).status_code == 400
    assert shelf.get(ROOT + '/later').json['total'] == 0


def test_malformed_membership_cannot_be_deleted(shelf, tmp_path):
    gid = change(shelf, 'create', name='要保留').json['id']
    path = tmp_path / 'personal_shelves.json'
    data = json.loads(path.read_bytes())
    data['groups'][gid]['entries']['bad'] = {'title':'权限', 'kind':'manga'}
    path.write_text(json.dumps(data))
    before = path.read_bytes()
    assert shelf.get(ROOT + '/' + gid).status_code == 409
    assert change(shelf, 'delete', gid, revision=0).status_code == 409
    assert path.read_bytes() == before


def test_chrome_manage_from_imported_detail(shelf, reader_browser):
    base, page = reader_browser
    raw = '第一章 抵达\n一直沿河走。'.encode()
    key = shelf.post('/api/books/import?filename=行记.txt', data=raw).json['key']
    page.set_viewport_size(dict(width=390, height=760))
    page.goto(f'{base}/novel_detail?key={key}')
    page.get_by_role('link', name='书架分组').click()
    page.get_by_label('新分组名称').fill('出门读')
    page.get_by_role('button', name='新建分组').click()
    for group in ('出门读','稍后读'):
        page.get_by_role('button', name=group+'，加入', exact=True).click()
        page.get_by_role('button', name=group+'，已加入', exact=True).wait_for()
    page.get_by_role('link', name='← 返回作品').click()
    page.wait_for_url('**/novel_detail?*')
    page.goto(base + '/library')
    page.get_by_role('link', name='书架分组').click()
    page.get_by_role('link', name='出门读').click()
    page.get_by_role('link', name='行记').wait_for()
    page.get_by_label('在分组中查找').fill('无结果')
    page.get_by_text('没有匹配的作品').wait_for()
    page.get_by_label('在分组中查找').fill('')
    page.get_by_role('button', name='移出', exact=True).click()
    page.get_by_text('已移出分组').wait_for()
    page.get_by_role('button', name='撤销移出').click()
    page.get_by_role('link', name='行记').wait_for()
    assert page.evaluate('document.documentElement.scrollWidth <= window.innerWidth')
    page.get_by_role('button', name='重命名').click()
    page.get_by_label('更改分组名称').fill('旅途')
    page.get_by_role('button', name='保存名称').click()
    page.get_by_role('heading', name='旅途').wait_for()
    page.once('dialog', lambda dialog: dialog.accept())
    page.get_by_role('button', name='删除分组').click()
    page.get_by_role('link', name='稍后读').click()
    page.get_by_role('link', name='行记').click()
    page.wait_for_url('**/novel_detail?*')
    assert shelf.get(f'/api/books/{key}/original').data == raw


@pytest.mark.parametrize('other_in_list', [False, True])
def test_chrome_saves_requested_remote_edition(shelf, reader_browser, other_in_list):
    base, page = reader_browser
    edition = {'source_uid':'target', 'book_url':'https://example.org/edition', 'name':'重名书'}
    page.goto(base + '/shelves')
    origins = [dict(source_uid='stale',book_url='https://example.org/old')]
    if other_in_list:
        origins.append(edition)
    page.evaluate("editions => sessionStorage.setItem('novel_detail_sources', JSON.stringify(editions))", origins)
    requested = []
    def metadata(route):
        requested.append(route.request.post_data_json)
        route.fulfill(json={'ok': True, 'chapters': []})
    page.route('**/api/search-*', metadata)
    page.goto(base + '/novel_detail?' + urlencode(edition))
    page.get_by_role('link',name='书架分组').click()
    page.get_by_role('button',name='稍后读，加入').click()
    page.get_by_role('button',name='稍后读，已加入').wait_for()
    item, = shelf.get(ROOT+'/later').json['entries']
    assert requested and all(r['source_uid'] == 'target' and r['book_url'] == edition['book_url'] for r in requested)
    assert item['source'] == 'target' and item['url'] == edition['book_url'] and not item['cached']
    page.goto(base + '/shelves?group=later')
    remote_link = page.get_by_role('link',name='重名书')
    assert 'source_uid=target' in remote_link.get_attribute('href')
