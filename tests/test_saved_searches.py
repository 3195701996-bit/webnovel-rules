import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit

import pytest


@pytest.fixture
def store(tmp_path, monkeypatch):
    import app
    from server import state
    monkeypatch.setattr(state, 'DATA_DIR', str(tmp_path))
    return app.app.test_client()


API = '/api/saved-searches'


def test_concurrent_identity_corruption_and_removal(store, tmp_path):
    data = dict(kind='novel', q='  夏 & 秋  ', source='library', sort='word', type='author')
    def save(number):
        import app
        with app.app.test_client() as client:
            return client.post(API, json={'query': data, 'name': str(number)}).json['item']['id']
    with ThreadPoolExecutor(4) as workers:
        keys = list(workers.map(save, range(10)))
    assert len(set(keys)) == 1
    item, = store.get(API).json['items']
    assert parse_qs(urlsplit(item['href']).query)['q'] == ['夏 & 秋']
    assert item['query']['type'] == 'author' and '字数最多' in item['description']
    assert store.post(API, json={'query': {**data, 'sort': 'update'}}).json['item']['id'] != keys[0]
    assert store.delete(f'{API}/{keys[0]}').json == {'ok': True}
    assert [row['query']['sort'] for row in store.get(API).json['items']] == ['update']
    assert store.post(API, json={'query': {'kind': 'manga_category', 'source': '', 'category': '/x'}}).status_code == 400
    assert store.post(API, json={'query': {'kind': ['manga']}}).status_code == 400
    path = tmp_path / 'saved_searches.json'
    path.write_text('broken')
    assert store.get(API).status_code == store.post(API, json={"query": data}).status_code == 409
    assert path.read_text() == 'broken'


def support_routes(page):
    page.route('**/api/manga/favorites/check-updates*', lambda r: r.fulfill(json={'ok': True, 'running': False}))
    page.route('**/api/manga/sources', lambda r: r.fulfill(json={'sources': [{'key': 'jm', 'name': '禁漫天堂'}]}))
    page.route('**/api/sources', lambda r: r.fulfill(json={'sources': [
        {'uid': 'books', 'bookSourceName': '样本书目', 'enabled': True, 'supports_search': True}]}))
    page.route('**/api/explore/sources', lambda r: r.fulfill(json={
        'sources': [{'uid': 'books', 'name': '样本书目', 'categories': [{'title': '短篇榜', 'url': '/rank?p={{page}}'}]}],
        'manga': {'sources': [{'key': 'copymanga', 'name': '拷贝漫画',
                              'categories': [{'key': 'theme=love', 'name': '爱情'}]}]}}))


@pytest.mark.parametrize('kind', ['novel', 'manga', 'novel_category', 'manga_category'])
def test_browser_save_from_normal_controls_then_replay_fresh_from_shelf(store, reader_browser, kind):
    base, page = reader_browser
    support_routes(page)
    seen = []
    noun = '夏 & 秋'
    def reply(route):
        args = parse_qs(urlsplit(route.request.url).query, keep_blank_values=True)
        seen.append(args)
        if kind == 'manga_category':
            route.fulfill(json={'results': [{'source': 'copymanga', 'id': 's', 'title': '本次漫画'}], 'has_more': False})
        elif kind == 'novel_category':
            route.fulfill(json={'page': 1, 'books': [{'source_uid': 'books', 'book_url': '/n', 'name': '本次榜单'}]})
        else:
            route.fulfill(content_type='text/event-stream', body='data: '+json.dumps(
                {'finished': True, 'groups': [], 'results': [], 'done': 1, 'total': 1})+'\n\n')
    endpoint = {'novel': '/api/search/stream', 'manga': '/api/manga/search/stream',
                'novel_category': '/api/explore', 'manga_category': '/api/manga/browse'}[kind]
    page.route('**' + endpoint + '?*', reply)
    if kind == 'novel':
        page.goto(base + '/')
        page.locator('#search-q').fill(noun)
        page.locator('#search-source').select_option('books')
        page.locator('#search-type').select_option('author')
        page.locator('#search-sort').select_option('word')
        button = page.get_by_role('button', name='保存搜索')
    elif kind == 'manga':
        page.goto(base + '/manga')
        page.wait_for_selector('#src option[value="jm"]', state='attached')
        page.locator('#src').select_option('')
        page.locator('#q').fill(noun)
        button = page.get_by_role('button', name='保存搜索')
    elif kind == 'novel_category':
        page.goto(base + '/explore')
        page.get_by_role('button', name='样本书目', exact=False).click()
        page.get_by_role('button', name='短篇榜').click()
        page.get_by_text('本次榜单', exact=True).wait_for()
        button = page.get_by_role('button', name='保存此榜单')
    else:
        page.goto(base + '/manga')
        page.get_by_role('button', name='分类', exact=True).click()
        page.get_by_role('button', name='爱情').click()
        for text in ('韩漫', '已完结', '热度正序'):
            page.get_by_role('button', name=text).click()
        page.get_by_text('本次漫画', exact=True).wait_for()
        button = page.get_by_role('button', name='保存此分类')
    for _ in range(2):
        with page.expect_response(lambda r: r.url.endswith(API) and r.request.method == 'POST'):
            button.click()
    item, = store.get(API).json['items']
    assert item['query']['kind'] == kind
    page.goto(base + '/library')
    page.get_by_role('link', name='已保存的搜索').click()
    page.evaluate("""() => {sessionStorage.setItem('manga_tab_v1','fav');localStorage.setItem('manga_src_last_v1','jm');
      sessionStorage.setItem('manga_browse_v203',JSON.stringify({source:'copymanga',category:'theme=love',rows:[],page:9}));}""")
    seen.clear()
    with page.expect_response(lambda r: endpoint + '?' in r.url):
        page.get_by_role('link', name=item['name'], exact=True).click()
    expected = {
        'novel': dict(q=noun, source='books', type='author', sort='word'),
        'manga': dict(q=noun, page='1', order='mr'),
        'novel_category': dict(source='books', url='/rank?p={{page}}', page='1'),
        'manga_category': dict(source='copymanga', category='theme=love', page='1', region='1', status='1', ordering='popular'),
    }[kind]
    assert seen == [{key: [value] for key, value in expected.items()}]
    page.goto(base + '/saved-searches')
    page.get_by_role('button', name='移除 ' + item['name']).click()
    page.get_by_text('还没有保存的搜索', exact=False).wait_for()
    assert store.get(API).json['items'] == []


@pytest.mark.parametrize('query', [
    dict(kind='novel', q='遗失来源', source='removed'),
    dict(kind='manga', q='遗失来源', source='removed'),
    dict(kind='novel_category', source='books', category='/gone'),
    dict(kind='manga_category', source='copymanga', category='removed'),
])
def test_replay_of_removed_source_or_category_never_searches_other_sources(store, reader_browser, query):
    base, page = reader_browser
    support_routes(page)
    requests = []
    page.on('request', lambda request: requests.append(urlsplit(request.url).path))
    link = store.post(API, json={'query': query}).json['item']['href']
    page.goto(base + link)
    page.get_by_text('暂不可用，可重新选择', exact=False).wait_for()
    assert not set(requests).intersection({'/api/search/stream', '/api/manga/search/stream', '/api/manga/browse', '/api/explore'})
