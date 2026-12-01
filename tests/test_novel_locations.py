from novel_reader_controls import reveal_reader_tools
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from engine.app_utils import cache_key_of
from engine import novel_locations as loc


@pytest.fixture
def book(tmp_path, monkeypatch):
    import app
    import server.novel_api as api
    directory = tmp_path / 'books' / '测试书'
    directory.mkdir(parents=True)
    monkeypatch.setattr(api, 'BOOKS_DIR', str(directory.parent))
    monkeypatch.setattr(api, 'DATA_DIR', str(tmp_path))
    chapters = [dict(url=f'local://novel/{i}', name=f'第{i}章') for i in range(1, 5)]
    chapters[0]['images'] = {'插图标记': {'file': 'f' * 64 + '.png'}}
    def state(entries):
        (directory / '_state.json').write_text(json.dumps({'book': {'name': '测试书'},
            'chapters': entries, 'completed': [c['url'] for c in entries]}), encoding='utf-8')
        api.invalidate_book_state(str(directory / '_state.json'))
    def write(i, text):
        path = directory / (cache_key_of(chapters[i - 1]['url']) + '.cache')
        path.write_text(text, encoding='utf-8')
        return path
    state(chapters)
    write(1, '第1章\n\n🙂起点 A.b A.b。\n插图标记\n尾声')
    write(2, '第二处 A.B')
    write(3, '').write_bytes(b'\xff')
    return app.app.test_client(), '/api/books/测试书', directory, chapters, state, write


def test_search_is_local_literal_and_complete(book):
    c, root, d, _, _, _ = book
    state = (d / '_state.json').read_bytes()
    page = c.get(root + '/text-search', query_string={'q':'a.b'}).json
    assert (page['searched'], page['missing'], page['next']) == (4, 2, None)
    assert [(a['index'], a['paragraph'], a['start'], a['quote']) for a in page['items']] == [
        (1, 0, 4, 'A.b'), (1, 0, 8, 'A.b'), (2, 0, 4, 'A.B')]
    assert c.get(root + '/text-search?q=插图标记').json['items'] == []
    assert c.get(root + '/text-search?q=第1章').json['items'] == []
    assert c.get(root + '/text-search?q=').status_code == 400
    assert (d / '_state.json').read_bytes() == state
    assert not (d / '_progress.json').exists()


def test_search_pagination_rare_common_and_stale(book, monkeypatch):
    c, root, _, _, _, write = book
    monkeypatch.setattr(loc, 'PAGE_HITS', 2)
    monkeypatch.setattr(loc, 'PAGE_CHAPTERS', 1)
    write(1, '哈' * 7)
    def get(cursor=''):
        return c.get(root + '/text-search', query_string={'q':'哈', 'cursor':cursor})
    page = get().json
    old = page['next']
    hits, scanned, missing = [], 0, 0
    while True:
        hits += [a['start'] for a in page['items']]
        scanned += page['searched']
        missing += page['missing']
        if not page['next']:
            break
        page = get(page['next']).json
    assert hits == list(range(7)) and (scanned, missing) == (4, 2)
    write(1, '改过的正文')
    assert get(old).status_code == 409
    assert c.get(root + '/text-search', query_string={'q':'他', 'cursor':old}).status_code == 409


def test_reorder_reclean_missing_and_ambiguous(book):
    c, root, _, chapters, state, write = book
    write(1, '早上\n相同的句子\n中午\n相同的句子\n晚安')
    a = c.get(root + '/text-search?q=相同的句子').json['items'][1]
    assert c.post(root + '/bookmarks', json={'anchor':a}).json['ok']
    state([chapters[1], dict(chapters[0], name='修正标题'), *chapters[2:]])
    write(1, '新增加的引言\n早上\n相同的句子\n中午\n相同的句子\n晚安')
    def resolve(anchor):
        return c.post(root + '/locations/resolve', json={'anchor':anchor, 'read':True})
    got = resolve(a).json
    assert got['count'] == 1 and got['chapter']['name'] == '修正标题'
    assert (got['items'][0]['index'], got['items'][0]['paragraph']) == (2, 4)
    assert c.post(root + '/bookmarks', json={'anchor':got['items'][0]}).json['ok']
    saved = c.get(root + '/bookmarks').json['items']
    assert len(saved) == 1 and saved[0]['paragraph'] == 4
    write(1, '统一\n相同的句子\n结束\n统一\n相同的句子\n结束')
    got = resolve(a).json
    assert got['count'] == 2 and 'chapter' not in got
    assert resolve(got['items'][1]).json['items'][0]['paragraph'] == 4
    write(1, '完全替换过的章节')
    assert resolve(a).status_code == 409
    state(chapters[1:])
    assert resolve(a).status_code == 409
    assert len(c.get(root + '/bookmarks').json['items']) == 1


def test_concurrent_marks_survive_and_corruption_preserved(book):
    import app
    c, root, directory, _, _, _ = book
    ch = c.get(root + '/chapter/1').json
    assert ch['skip_title']
    a = dict(url=ch['url'], revision=ch['revision'], paragraph=2)
    b = c.get(root + '/text-search?q=A.b').json['items'][1]
    def save(arg):
        with app.app.test_client() as client:
            return client.post(root + '/bookmarks', json={'anchor':arg}).status_code
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert list(pool.map(save, [a, b] * 3)) == [200] * 6
    items = c.get(root + '/bookmarks').json['items']
    assert len(items) == 2
    assert c.delete(root + '/bookmarks/' + items[0]['id']).json['ok']
    assert len(c.get(root + '/bookmarks').json['items']) == 1
    store = directory.parent.parent / 'novel_bookmarks.json'
    store.write_text('{')
    assert c.get(root + '/bookmarks').status_code == 409
    assert c.post(root + '/bookmarks', json={'anchor':b}).status_code == 409
    assert store.read_bytes() == b'{'


def test_notes_do_not_change_locations_and_toc_rename_invalidates_etag(book):
    c, root, _, chapters, state, _ = book
    chapter = c.get(root + '/chapter/1')
    a = c.get(root + '/text-search?q=A.b').json['items'][1]
    c.post(root + '/bookmarks', json={'anchor': a})
    item = c.get(root + '/bookmarks').json['items'][0]
    path = root + '/bookmarks/' + item['id']
    assert c.post(path, json={'note':'🙂 再读'}).json['ok']
    saved = c.get(root + '/bookmarks').json['items'][0]
    assert saved == dict(item, note='🙂 再读')
    assert c.post(path, json={'note':'太' * 501}).status_code == 400
    state([dict(chapters[0], name='新标题'), *chapters[1:]])
    changed = c.get(root + '/chapter/1', headers={'If-None-Match':chapter.headers['ETag']})
    assert changed.status_code == 200 and changed.json['skip_title'] is False
    c.delete(path)
    assert c.post(path, json={'note':'滞后的修改'}).status_code == 404


def test_browser_opens_exact_match_after_modal_close_and_reorder(book, monkeypatch, tmp_path):
    """A restored dialog trigger used to scroll the highlighted word back off screen."""
    import threading
    import app
    import server.novel_api as api
    from werkzeug.serving import make_server
    playwright = pytest.importorskip('playwright.sync_api')
    monkeypatch.setattr(api, 'BOOK_PROGRESS_FILE', str(tmp_path / 'progress.json'))
    _, root, _, chapters, state, write = book
    lines = [f'段落{i}，' + '正文。' * 18 for i in range(90)]
    lines[60] = '🙂第一处再遇。' + '走过河岸。' * 100 + '🙂第二处再遇。'
    write(2, '第2章\n' + '\n'.join(lines))
    server = make_server('127.0.0.1', 0, app.app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with playwright.sync_playwright() as p:
            try:
                browser = p.chromium.launch(channel='chrome', headless=True)
            except playwright.Error as error:
                if 'not found' in str(error).lower() or "doesn't exist" in str(error):
                    pytest.skip('未安装 Chrome')
                raise
            with browser:
                base = f'http://127.0.0.1:{server.server_port}'
                page = browser.new_page(viewport={'width':1100, 'height':780})
                page.route('**/*', lambda route: route.continue_() if route.request.url.startswith(base + '/')
                           else route.abort())
                expect = playwright.expect
                page.goto(base + '/reader/测试书?ch=1')
                expect(page.locator('#paper h1')).to_have_text('第1章')
                dialog = page.locator('#novel-locations')
                page.locator('#locations-open').click()
                dialog.get_by_label('查找已下载正文').fill('再遇')
                dialog.get_by_role('button', name='查找', exact=True).click()
                expect(dialog.locator('li')).to_have_count(2)
                dialog.locator('li').nth(1).get_by_text('保存书签').click()
                expect(dialog.locator('[role=status]')).to_contain_text('1 枚书签')
                assert page.request.get(base + root + '/progress').json()['idx'] == 1

                def open_and_verify():
                    dialog.get_by_text('从这里阅读').click()
                    mark = page.locator('#paper mark')
                    expect(mark).to_have_text('再遇')
                    assert mark.evaluate('m => m.previousSibling.textContent.endsWith("🙂第二处")')
                    assert mark.evaluate('m => Math.abs(m.getBoundingClientRect().top - innerHeight / 2) < 70')

                open_and_verify()
                page.reload()
                expect(page.locator('#paper h1')).to_have_text('第1章')
                page.set_viewport_size({'width':390, 'height':844})
                reveal_reader_tools(page)
                page.locator('#toc-toggle').click()
                page.locator('#locations-open').click()
                expect(dialog.locator('li')).to_have_count(1)
                state([chapters[1], chapters[0], *chapters[2:]])
                write(2, '第2章\n新段落\n' + '\n'.join(lines))
                open_and_verify()
                reveal_reader_tools(page)
                assert page.locator('#toc-toggle').get_attribute('aria-expanded') == 'false'

                write(2, '\n'.join(['相同开头，再遇，然后离开。'] * 35))
                reveal_reader_tools(page)
                page.locator('#toc-toggle').click()
                page.locator('#locations-open').click()
                dialog.get_by_text('从这里阅读').click()
                expect(dialog.locator('li')).to_have_count(30)
                dialog.get_by_text('更多候选位置').click()
                expect(dialog.locator('li')).to_have_count(35)
                dialog.locator('li').last.get_by_text('从这里阅读').click()
                expect(page.locator('#paper .body > p').last.locator('mark')).to_have_text('再遇')
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_each_ambiguous_candidate_can_be_selected(book, monkeypatch):
    c, root, _, _, _, write = book
    monkeypatch.setattr(loc, 'PAGE_HITS', 1)
    write(1, '原来\n引文\n结束')
    anchor = c.get(root + '/text-search?q=引文').json['items'][0]
    write(1, '\n'.join(['相同\n引文\n语境'] * 3))
    path = root + '/locations/resolve'
    def choose(cursor=''):
        return c.post(path, json={'anchor':anchor, 'cursor':cursor, 'read':True})
    first = choose().json
    second = choose(first['next']).json
    last = choose(second['next']).json
    assert last['next'] is None
    for n, page in enumerate([first, second, last]):
        assert page['count'] == 3 and 'chapter' not in page
        point = page['items'][0]
        assert point['paragraph'] == n * 3 + 1
        chosen = c.post(path, json={'anchor':point, 'read':True}).json
        assert chosen['count'] == 1 and chosen['items'] == [point]
    write(1, '又一次编辑')
    assert choose(first['next']).status_code == 409


def test_conflicting_cache_filename_cannot_replay_an_old_jump_or_bookmark(book):
    client, root, directory, chapters, save, _ = book
    uri = chapters[0]["url"]
    read = client.get(root + "/chapter/1", query_string={"chapter_url": uri})
    assert read.status_code == 200
    selected = client.get(root + "/text-search?q=起点").json["items"][0]
    conflict = {"name": "修订稿", "url": uri.replace("/1", "?1")}
    assert conflict["url"] != uri and cache_key_of(conflict["url"]) == cache_key_of(uri)
    save([conflict, *chapters])
    before = (directory / "_state.json").read_bytes()
    for i, url in ((1, conflict["url"]), (2, uri)):
        stale = client.get(root + f"/chapter/{i}", query_string={"chapter_url": url},
                           headers={"If-None-Match": read.headers["ETag"]})
        assert stale.status_code == 409
    assert client.post(root + "/locations/resolve", json={"anchor": selected, "read": True}).status_code == 409
    assert client.get(root + "/text-search?q=起点").json["items"] == []
    assert client.get(root + "/text-search?q=第二处").json["items"][0]["url"] == chapters[1]["url"]
    assert (directory / "_state.json").read_bytes() == before
    save(chapters)
    assert client.post(root + "/locations/resolve", json={"anchor": selected, "read": True}).json["count"] == 1


def test_display_text_search_keeps_source_anchor_and_cursor(book, monkeypatch):
    c, root, _, _, _, write = book
    write(1, "㓆🧭头发发展。髮發。头发发展。")
    monkeypatch.setattr(loc, "PAGE_HITS", 1)
    def get(query, mode, cursor=""):
        return c.get(root + "/text-search", query_string={"q": query, "han": mode, "cursor": cursor})
    p = get("髮發", "s2t").json
    assert p["next"]
    assert get("髮發", "original", p["next"]).status_code == 409
    hits = p["items"][:]
    while p["next"]:
        p = get("髮發", "s2t", p["next"]).json
        hits.extend(p["items"])
    assert [(h["start"], h["quote"]) for h in hits] == [(3, "发发"), (7, "髮發"), (11, "发发")]
    assert get("发发", "s2t").json["items"][0]["quote"] == "发发"
    assert get("𠗣", "s2t").json["items"][0]["quote"] == "㓆"
    assert get("㓆", "unknown").status_code == 400


def test_names_find_display_and_source_across_boundaries_without_changing_book(book):
    client, root, _, _, _, write = book
    line = '🙂测绘员莱恩在开发区；莱在外站。'
    path = write(1, '第1章\n' + line)
    original = path.read_bytes()
    rules = [{'source': '莱', 'display': '短'}, {'source': '莱恩', 'display': '髮𠮷师'},
             {'source': '髮𠮷师', 'display': '递归替换错误'}]
    def find(q):
        result = client.post(root + '/text-search', json=dict(q=q, han='s2t', aliases=rules))
        assert result.status_code == 200
        return result.json['items']
    for q in ('𠮷', '莱恩', '髮𠮷师'):
        hit, = find(q)
        assert (hit['start'], hit['quote']) == (line.index('莱恩'), '莱恩')
    hit, = find('員髮𠮷')
    assert (hit['quote'], hit['start']) == ('员莱恩', line.index('员'))
    hit, = find('师在開發')
    assert hit['quote'] == '莱恩在开发'
    assert client.post(root + '/bookmarks', json={'anchor':hit}).status_code == 200
    saved, = client.get(root + '/bookmarks').json['items']
    assert saved['quote'] == '莱恩在开发'
    assert client.get(root + '/text-search', query_string={'q': '髮𠮷师'}).json['items'] == []
    assert find('递归替换错误') == []
    assert path.read_bytes() == original


def test_alias_search_shared_letters_show_one_occurrence_and_cursor_tracks_active_names(book, monkeypatch):
    client, root, _, _, _, write = book
    write(1, '第1章\nABA ABA')
    write(2, '测量记录')
    monkeypatch.setattr(loc, 'PAGE_HITS', 1)
    rules = [{'source':'AB', 'display':'AAA'}, {'source':'Q', 'display':'long'}]
    def page(cursor='', names=rules):
        return client.post(root + '/text-search', json=dict(q='A', aliases=names, cursor=cursor))
    first = page().json
    assert page(first['next'], rules[::-1]).status_code == 200
    assert page(first['next'], rules[:1]).status_code == 409
    results = []
    cursor = ''
    for _ in range(10):
        response = page(cursor).json
        results.extend((row['start'], row['quote']) for row in response['items'])
        cursor = response['next']
        if not cursor:
            break
    assert not cursor
    assert results == [(0, 'AB'), (2, 'A'), (4, 'AB'), (6, 'A')]


def test_alias_match_contracts_long_source_names_and_still_saves_and_resolves(book):
    client, root, _, _, _, write = book
    long = '北' * 80
    path = write(1, '第1章\n' + long * 6)
    hit, = client.post(root + '/text-search', json=dict(q='甲' * 6, aliases=[{'source':long, 'display':'甲'}])).json['items']
    assert hit['quote'] == long * 6
    assert client.post(root + '/bookmarks', json={'anchor':hit}).status_code == 200
    path.write_text('第1章\n开场\n' + long * 6)
    result = client.post(root + '/locations/resolve', json={'anchor':hit}).json
    assert result['count'] == 1 and result['items'][0]['paragraph'] == 1


@pytest.mark.parametrize('data', [
    {'aliases': None}, {'aliases': {}}, {'aliases': [{'source': '测', 'display': ''}]},
    {'aliases': [{'source': '测', 'display': 'a\nB'}]}, {'aliases': [{'source': '测', 'display': 'A\u2029B'}]},
    {'aliases': [{'source': '测', 'display': '\udfff'}]}, {'aliases': [{'source': ' ', 'display': '合'}]},
    {'aliases': [{'source': '甲', 'display':'甲'}]*2}, {'aliases': [{'source': '甲', 'display': '𠮷'*81}]},
    {'aliases': [{'source':str(i), 'display':'乙'} for i in range(33)]},
    {'q': []}, {'cursor': {}}, {'han': 1}, {'q': '\ud800'},
])
def test_alias_search_rejects_invalid_settings(book, data):
    client, root, *_ = book
    response = client.post(root + '/text-search', json={'q': '测', **data})
    assert response.status_code == 400 and response.json['error']


def test_overlapping_raw_and_displayed_matches_keep_distinct_ranges_across_pages(book, monkeypatch):
    client, root, _, _, _, write = book
    monkeypatch.setattr(loc, 'PAGE_HITS', 1)
    write(1, '第1章\n甲甲')
    hits = []
    cursor = ''
    for _ in range(5):
        page = client.post(root + '/text-search', json={
            'q': '甲甲', 'aliases': [{'source': '甲', 'display': '甲甲'}], 'cursor': cursor,
        }).json
        hits.extend((item['start'], item['quote']) for item in page['items'])
        cursor = page['next']
        if not cursor:
            break
    assert not cursor
    assert hits == [(0, '甲'), (0, '甲甲'), (1, '甲')]


def test_active_alias_search_preserves_meaningful_surrounding_spaces(book):
    client, root, _, _, _, write = book
    write(1, '第1章\n刻度〔 A 〕〔A〕〔甲〕')
    rules = [{'source': '甲', 'display': ' A '}]
    hits = client.post(root + '/text-search', json={'q':' A ', 'aliases':rules}).json['items']
    assert [(hit['start'], hit['quote']) for hit in hits] == [(3, ' A '), (11, '甲')]
    assert client.post(root + '/text-search', json={'q':'   ', 'aliases':rules}).status_code == 400
    raw = client.get(root + '/text-search', query_string={'q':' A '}).json['items']
    assert [hit['quote'] for hit in raw] == ['A', 'A', 'A']
