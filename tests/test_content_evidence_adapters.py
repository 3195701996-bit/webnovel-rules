import html
import json
from urllib.parse import urlsplit

import pytest

from engine.adapters import aozora, biquge_common, ixdzs, jhsssd
from engine.adapters.content_evidence import content_topics
from engine.crawler import Book, CrawlTask
from engine.manga import copy_web, mangadex, zaimanhua
from engine.manga.base import Comic, ComicDetails, MangaError


def test_evidence_is_bounded_without_truncating_or_splitting_topic_labels():
    labels = [None, '', 'x' * 81, 'contract\0review', 'contract\ud800review', 'QA / QC',
              ' Shift\n  Handover', 'Shift Handover', 'X' * 80, *[f'Project {i}' for i in range(128)]]
    topics = content_topics(labels)
    assert len(topics) == 128
    assert [row['topic'] for row in topics[:4]] == ['QA / QC', 'Shift Handover', 'X' * 80, 'Project 0']
    assert topics[-1] == {'origin': 'source', 'topic': 'Project 124'}


def test_mangadex_list_browse_and_detail_use_only_that_editions_tags(monkeypatch):
    adapter = mangadex.MangaDex()
    attributes = {'title': {'en': 'The Port Engineer'}, 'description': {'en': 'Rail logistics'},
                  'publicationDemographic': 'seinen', 'contentRating': 'safe', 'status': 'completed'}
    tag = {'id': 'catalog-tag', 'type': 'tag', 'attributes': {'name': {'en': 'Workplace'}, 'group': 'theme'}}
    rows = [{'id': 'print-a', 'attributes': {**attributes, 'tags': [tag, tag]}},
            {'id': 'print-b', 'attributes': attributes}]
    paths = []

    def get(url):
        path = urlsplit(url).path
        paths.append(path)
        if path == '/manga':
            return {'data': rows, 'total': 2}
        if path.endswith('/feed'):
            return {'data': [], 'offset': 0, 'total': 0}
        return {'data': next(row for row in rows if path == '/manga/' + row['id'])}

    monkeypatch.setattr(mangadex, '_get', get)
    expected = [{'origin': 'community', 'topic': 'Workplace'}]
    for results in (adapter.search('Port Engineer'), adapter.browse('rating')):
        assert results.total == 2 and [work.id for work in results] == ['print-a', 'print-b']
        assert [work.content_topics for work in results] == [expected, []]
        assert results[0].tags == ['Workplace', 'Workplace']
    assert adapter.comic_info('print-a').content_topics == expected
    assert adapter.comic_info('print-b').content_topics == []
    assert paths == ['/manga', '/manga', '/manga/print-a', '/manga/print-a/feed',
                     '/manga/print-b', '/manga/print-b/feed']
    monkeypatch.setattr(mangadex, '_get', lambda url: {'data': rows[1]})
    with pytest.raises(MangaError, match='标识'):
        adapter.comic_info('print-a')


def test_mixed_display_tags_are_not_evidence_and_dataclass_arguments_stay_compatible(monkeypatch):
    # The original positional parameters end with total (Comic) and recommend (ComicDetails).
    legacy = Comic('shift', '注册工程师', '项目主管', '', ['第九次轮班'], '/record', 'archive', 9)
    details = ComicDetails('shift', '注册工程师', '', '', '', '', ['人员排班'], '', '', '', '', '', '', [], [legacy])
    assert legacy.total == 9 and details.recommend == [legacy]
    assert legacy.content_topics == details.content_topics == []
    adapter = zaimanhua.Zaimanhua()
    row = {'comic_id': '31', 'title': '港口调度员', 'authors': '工程主管', 'status': '已完结',
           'types': '职场/行业记录', 'last_update_chapter_name': '交班'}
    detail = {'title': row['title'], 'types': [{'tag_name': '职场'}, {'tag_name': '行业记录'}],
              'last_update_chapter_name': '交班', 'status': [{'tag_name': '已完结'}]}
    def get(path):
        return {'data': {'list': [row]}} if path.startswith('search/') else {'errno': 0, 'data': {'data': detail}}
    monkeypatch.setattr(adapter, '_get', get)
    result, = adapter.search('港口')
    info = adapter.comic_info('31')
    assert result.content_topics == info.content_topics == content_topics(['职场', '行业记录'])
    assert result.tags == ['已完结', '职场', '行业记录'] and info.tags[-1] == '交班'


def test_copy_catalog_keeps_themes_on_individual_browse_items():
    rows = [{'path_word': 'eng-a', 'name': '交班', 'theme': [{'name': '工程'}]},
            {'path_word': 'eng-b', 'name': '交班', 'brief': '工程'}]
    body = '<div class="exemptComic-box" total="2" list="' + html.escape(json.dumps(rows)) + '"></div>'
    works = copy_web.parse_browse_html(body)
    assert works[0].content_topics == content_topics(['工程'])
    assert works[1].content_topics == []


def test_novel_adapter_uses_selected_card_and_folder_through_resume(tmp_path, monkeypatch):
    source = {'uid': '港口目录', 'bookSourceName': '港口目录', 'bookSourceUrl': aozora.SITE}
    card = '/cards/000001/card303.html'
    url = aozora.SITE + card
    work = {'card': card, 'title': '港口注册工程师', 'subtitle': '', 'reading': '港口', 'authors': ['主管'],
            'translators': [], 'updated': '2025-04-05', 'terms': ['港口注册工程师']}
    monkeypatch.setattr(aozora, '_catalog', lambda: ({url: work}, {}))
    # Sort the fixture catalog independently of the process-wide order of the bundled books.
    monkeypatch.setattr(aozora, '_catalog_order', aozora._catalog_order.__wrapped__)
    task = CrawlTask(source, url, str(tmp_path))
    search, = task.crawler.search('港口注册工程师')
    browse, = task.crawler.adapter.browse_catalog('catalog:kana', 1)
    task.book = task.crawler.get_book(url)
    expected = [{'origin': 'source', 'topic': 'NDC 913'}]
    assert search['content_topics'] == browse['content_topics'] == task.book.content_topics == expected
    assert search['book_url'] == browse['book_url'] == url
    task._save_state()
    info = json.loads((tmp_path / '_state.json').read_text())['book']
    assert (info['source_uid'], info['book_url'], info['content_topics']) == (source['uid'], url, expected)
    assert task._load_state() and task.book.to_dict()['content_topics'] == expected
    assert 'content_topics' not in Book(source, url).to_dict()


def test_explicit_novel_categories_and_untagged_results(monkeypatch):
    site = {'bookSourceUrl': 'https://example.invalid', 'uid': 'records'}
    adapter = jhsssd.Adapter(site, None)
    row = ('<div class="searchbook"><a href="/15/"><img src="cover"></a>'
           '<h4 class="bookname"><a>港口注册工程师</a></h4><div class="cat">分类：港务</div></div>')
    monkeypatch.setattr(adapter, '_get', lambda *args, **kw: row)
    hit, = adapter.search('工程师')
    expected = content_topics(['港务'])
    assert hit['content_topics'] == expected
    page = '<h1>港口注册工程师</h1><div class="cover"><p>分类：<a>港务</a></p></div><p>分类：航运</p>'
    monkeypatch.setattr(adapter, '_get', lambda *args, **kw: page)
    assert adapter.get_book(hit['book_url'])['content_topics'] == expected

    adapter = ixdzs.Adapter(site, None)
    detail = '<meta name="description" content="作者：技术主管，分类：港务，状态：完结"><h1>合同审查</h1>'
    monkeypatch.setattr(adapter, '_get_c', lambda *args, **kw: detail)
    assert adapter.get_book(hit['book_url'])['content_topics'] == expected

    adapter = biquge_common.Adapter(site, None)
    for head, topics in [('<meta content="港务" property="og:novel:category">', expected), ('', [])]:
        detail = f'<html><head>{head}</head><body><h1>港务</h1><p>分类：合同审查</p></body></html>'
        monkeypatch.setattr(adapter, '_get', lambda *args, raw=detail, **kw: raw)
        assert adapter.get_book(hit['book_url'])['content_topics'] == topics


def test_generic_rules_keep_all_explicit_genres_per_edition_and_ignore_prose(monkeypatch):
    from engine.adapters.content_evidence import rule_content_topics
    from engine.crawler import SourceCrawler
    from engine.rules import RuleEngine, parse_html

    rules = {'bookList': 'article', 'name': 'a@text', 'bookUrl': 'a@href', 'kind': '.genre@text'}
    source = {'uid': 'archive', 'bookSourceUrl': 'https://archive.invalid', 'searchUrl': '/find?q={{key}}',
              'ruleSearch': rules, 'ruleBookInfo': rules}
    records = [('<article><a href="/a">工程师交班记录</a><em class="genre">职场</em>'
                '<em class="genre">港口</em></article>'),
               '<article><a href="/b">工程师交班记录</a><p>职场</p></article>']
    crawler = SourceCrawler(source)
    monkeypatch.setattr(crawler.fetcher, 'get', lambda url, **kw: ''.join(records) if '/find?' in url else records[1])
    a, b = crawler.search('工程师')
    assert a['content_topics'] == content_topics(['职场', '港口'])
    assert a['kind'] == '职场' and b['content_topics'] == []
    assert crawler.get_book(b['book_url']).content_topics == []
    engine = RuleEngine()
    doc = parse_html('<html><head><meta content="职业" property="og:novel:category"></head>'
                     '<body><p class="intro">港口</p><p class="status">完结</p></body></html>')
    assert rule_content_topics('[property=og:novel:category]@content', engine, doc) == content_topics(['职业'])
    for rule in ['.genre@text||.intro@text', '.status@text', '.intro@text', '.genre@text##.*##港口']:
        assert rule_content_topics(rule, engine, doc) == []



def test_mangadex_localized_tag_and_malformed_tag_preserve_display_contract(monkeypatch):
    row = {'id': 'edition', 'attributes': {'title': {'en': 'Surveyors'}, 'tags': [
        {'type': 'tag', 'attributes': {'name': {'zh': '测绘'}}},
        {'type': 'author', 'attributes': {'name': {'en': 'Chief Surveyor'}}},
        {'type': 'tag', 'attributes': {'name': {}}}]}}
    monkeypatch.setattr(mangadex, '_get', lambda _: {'total': 1, 'data': [row]})
    work, = mangadex.MangaDex().search('Surveyors')
    assert work.tags == ['', 'Chief Surveyor', '']
    assert work.content_topics == [{'origin': 'community', 'topic': '测绘'}]


@pytest.mark.parametrize('asset', ['m.jhsssd.com.json', '精华书阁_m.jhsssd.com_.json'])
def test_bundled_jhsssd_generic_selectors_require_a_label_on_each_line(asset, monkeypatch):
    from pathlib import Path

    from engine.crawler import SourceCrawler

    config = json.loads((Path(__file__).resolve().parents[1] / 'sources' / asset).read_text())
    # Use the shipped rules with a neutral mirror so the normal generic reader executes them.
    config.update(uid='shift-catalog', bookSourceUrl='https://shift-registry.invalid')
    crawler = SourceCrawler(config)
    assert crawler.adapter is None
    def card(number, label):
        return (f'<div class="searchbook"><h4 class="bookname"><a href="/{number}/">轮班技术员</a></h4>'
                f'<div class="author">作者：值班主管</div><div class="cat">{label}</div></div>')

    search = card(40, '分类：<a>工程调度</a>') + card(41, '共48章') + card(42, '记录提到分类：合同')
    details = ('<div class="cover"><p>轮班技术员</p><p>作者：值班主管</p><p>状态：完结</p>'
               '<p>共48章</p><p>分类: <a>合同审查</a></p><p>周报提到分类：港务</p>'
               '<p>分类：工程，状态：完结</p></div>')
    monkeypatch.setattr(crawler.fetcher, 'get', lambda url, **kw: search if 'search' in url else details)
    first, count, prose = crawler.search('轮班')
    assert first['content_topics'] == content_topics(['工程调度'])
    assert count['content_topics'] == prose['content_topics'] == []
    assert crawler.get_book(first['book_url']).content_topics == content_topics(['合同审查'])
