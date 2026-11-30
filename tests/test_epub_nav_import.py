"""Publication links must address the same cache that an older EPUB import produced."""
import base64
from hashlib import sha256
from zipfile import ZipFile

import pytest

from engine import epub_import
from engine.app_utils import cache_key_of
from engine.novel_locations import local_chapter
from test_epub_import import ASSET, PNG, illustrated_epub


OPS = 'http://www.idpf.org/2007/ops'
DOC = '../text/%E8%AE%B0%20%E5%BD%95.xhtml'
MEMBER = 'Book/text/记 录.xhtml'
PREFACE = '../intro.xhtml'


def nav_part(kind, links, *, hidden=False):
    items = ''.join(f'<li><a href="{href}">{label}</a></li>' for href, label in links)
    hidden_attr = ' hidden="hidden"' if hidden else ''
    return f'<nav pub:type="{kind}"{hidden_attr}><ol>{items}</ol></nav>'


def publication(tmp_path, nav, body, *, ncx=False, spine=('intro', 'text', 'raster', 'end')):
    media = 'application/x-dtbncx+xml' if ncx else 'application/xhtml+xml'
    prop = '' if ncx else ' properties="nav"'
    toc = f'<item id="nav" href="nav/list" media-type="{media}"{prop}/>'
    opf = ('<package><metadata><title>Survey archive</title></metadata><manifest>' + toc +
           '<item id="intro" href="intro.xhtml" media-type="application/xhtml+xml"/>'
           '<item id="text" href="text/记%20录.xhtml" media-type="application/xhtml+xml"/>'
           '<item id="raster" href="图.png" media-type="image/png"/>'
           '<item id="end" href="end.xhtml" media-type="application/xhtml+xml"/>'
           '</manifest><spine toc="nav">' +
           ''.join(f'<itemref idref="{item}"/>' for item in spine) + '</spine></package>')
    nav_doc = nav if ncx else f'<html xmlns:pub="{OPS}"><body>{nav}</body></html>'
    raw = illustrated_epub(extra={
        'Book/book.opf': opf, 'Book/nav/list': nav_doc,
        'Book/intro.xhtml': '<html><body><h1>前言</h1><p id="same">缘起。</p></body></html>',
        MEMBER: f'<html xmlns="http://www.w3.org/1999/xhtml"><body>{body}</body></html>',
    })
    original = tmp_path / 'survey.epub'
    original.write_bytes(raw)
    return original, sha256(raw).hexdigest()


def read_both(tmp_path, original, identity):
    stage = tmp_path / 'stage'
    stage.mkdir()
    chapters, book = epub_import.read_epub(original, stage, identity)
    nav = book['publication_navigation']
    with ZipFile(original) as archive:
        assert epub_import.read_publication_navigation(archive, identity) == nav
    for entries in nav.values():
        for record in entries:
            ch, lines = local_chapter(stage, chapters, record['index'])
            assert record == dict(index=ch['index'], url=ch['url'], revision=ch['revision'],
                                  label=record['label'], paragraph=record['paragraph'])
            assert -1 <= record['paragraph'] < len(lines)
    return chapters, {kind: [(r['label'], r['index'], r['paragraph']) for r in records]
                      for kind, records in nav.items()}


def test_split_chapters_visible_paragraphs_and_landmark_shortcuts(tmp_path):
    # The ordinary TOC is deliberately last and reverses the two target chapters.
    pages = [(DOC + '#end', '42'), (DOC + '#start', 'i'), (DOC + '#p%20x', '42'),
             (DOC + '#picture', 'Plate'), (DOC + '#same', '43'), (PREFACE + '#same', 'iv'),
             (DOC + '#caption', 'Figure note'), (DOC + '#p%20x', '42'), ('../图.png', 'Plate II')]
    landmarks = [(PREFACE, '正文'), (DOC, '第一章'), (DOC, '正文'), (DOC + '#start', '正文'),
                 (DOC + '#p%20x', '测量方法'), (DOC + '#note', '图录'),
                 (DOC + '#picture', '图录'), (DOC + '#same', '图录'), (DOC + '#end', '附录')]
    toc = [(DOC + '#end', '附录'), (PREFACE, '前言'), (DOC + '#start', '第一章')]
    nav = (nav_part('page-list', pages, hidden=True) + nav_part('landmarks', landmarks, hidden=True) +
           nav_part('loi', [(DOC + '#same', 'unrelated')]) + nav_part('toc', toc))
    body = ('<section><h1 id="start">1. 第一章</h1><p>〔插图 1〕</p>'
            '<p>水位<span id="p x"/>变化。</p><p id="note"><img id="picture" src="../图.png"/></p>'
            '<p id="same">第三次记录。</p><p><img src="../图.png"/><a name="caption"/>附注。</p></section>'
            '<h2 id="end">附录</h2><p>采样表。</p>')
    original, identity = publication(tmp_path, nav, body)
    chapters, records = read_both(tmp_path, original, identity)
    assert [c['name'] for c in chapters] == ['前言', '第一章', '附录', '第4页', 'end']
    assert records['pages'] == [('42', 3, -1), ('i', 2, -1), ('42', 2, 1), ('Plate', 2, 2),
                                ('43', 2, 3), ('iv', 1, 0), ('Figure note', 2, 5), ('Plate II', 4, -1)]
    assert records['landmarks'] == [('正文', 2, -1), ('测量方法', 2, 1), ('图录', 2, 2), ('图录', 2, 3)]
    stage = tmp_path / 'stage'
    chapter = chapters[1]
    assert chapter['url'] == f'urn:webnovel:local:{identity}:2'
    assert (stage / (cache_key_of(chapter['url']) + '.cache')).read_text() == (
        '1. 第一章\n〔插图 1〕\n水位变化。\n〔插图 2〕\n第三次记录。\n〔插图 3〕\n附注。')
    assert {record['file'] for record in chapter['images'].values()} == {ASSET}
    assert (stage / 'assets' / ASSET).read_bytes() == PNG


def test_ignore_ambiguous_hidden_external_missing_and_orphan_targets(tmp_path):
    invalid = ['#dup', '#dup-hidden', '#hidden', '#script', '#nested', '#css', '#aria', '#lost',
               '#orphan', '#before-split', '#last', '#head', '#nav', '#not-a-name']
    pages = [(DOC + f, f) for f in invalid]
    pages += [('  https://example.org/a#ok  ', 'remote'), ('//host/text#ok', 'remote'),
              ('/invalid#ok', 'bad path'), ('../../../outside#ok', 'outside'), ('http://[bad', 'invalid'),
              ('../记%20录.xhtml#ok', 'basename only'), ('missing.xhtml#ok', 'missing member'),
              (DOC + '#ok', '   '), ('  ' + DOC + '#ok  ', 'valid')]
    nav = nav_part('toc', [(DOC + '#next', 'Next')]) + nav_part('page-list', pages)
    body = ('<p id="ok">Visible.</p><p id="dup">First.</p><p id="dup">Second.</p>'
            '<p id="dup-hidden">Third.</p><p hidden="" id="dup-hidden">Fourth.</p>'
            '<aside hidden=""><p id="hidden">Absent.</p></aside><script id="script">skip</script>'
            '<nav id="nav"><a id="nested">Skip.</a></nav><p style="display: none !important" id="css">CSS.</p>'
            '<span aria-hidden="true"><span id="aria">Hidden.</span></span>'
            '<p name="not-a-name">No anchor.</p><section><span id="orphan"/></section>'
            '<a id="before-split"/><h2 id="next">Next</h2><p>Last.</p><span id="last"/>')
    original, ident = publication(tmp_path, nav, body)
    _, records = read_both(tmp_path, original, ident)
    assert records == {'pages': [('valid', 2, 0)], 'landmarks': []}


def test_ncx_page_list_scoped_ordered_and_separate_from_navmap(tmp_path):
    def point(tag, href, label):
        return (f'<{tag}><navLabel><text>{label}</text></navLabel>'
                f'<content src="{href}"/></{tag}>')
    ncx = ('<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/"><navMap>' +
           point('navPoint', DOC + '#chapter', 'Report') + '</navMap><pageList>' +
           point('pageTarget', DOC + '#last', 'ix') + point('pageTarget', DOC + '#chapter', 'viii') +
           point('pageTarget', DOC + '#missing', 'x') + '</pageList><navList>' +
           point('navTarget', DOC + '#last', 'Other navigation') + '</navList></ncx>')
    body = '<p>Before.</p><h1 id="chapter">Report</h1><p>First.</p><p id="last">Last.</p>'
    original, ident = publication(tmp_path, ncx, body, ncx=True)
    chapters, records = read_both(tmp_path, original, ident)
    assert len(chapters) == 5  # the text document splits at exactly one navPoint
    assert records == {'pages': [('ix', 3, 1), ('viii', 3, -1)], 'landmarks': []}


@pytest.mark.parametrize('use_links', [False, True])
def test_recovery_reads_only_required_spine_prefix_and_no_image_bytes(tmp_path, monkeypatch, use_links):
    nav = nav_part('toc', [(DOC, 'Methods')])
    body = ('<h1>Methods</h1><p>〔插图 1〕</p><img src="../图.png"/>'
            '<img src="data:image/png;base64,' + base64.b64encode(PNG).decode() + '"/>'
            '<img src="https://example.org/img" alt="External"/>'
            '<img src="data:image/svg+xml;base64,PHN2Zy8+"/>'
            '<p>Sample <span id="mark"/>collected.</p>')
    if use_links:
        nav += nav_part('page-list', [(DOC + '#mark', '21')])
    original, ident = publication(tmp_path, nav, body, spine=('intro', 'raster', 'text', 'end'))
    stage = tmp_path / 'existing'
    stage.mkdir()
    _, book = epub_import.read_epub(original, stage, ident)
    before = {p: p.read_bytes() for p in stage.rglob('*') if p.is_file()}
    with ZipFile(original) as archive:
        read = archive.read
        opened = []

        def track(name):
            opened.append(name.filename)
            return read(name)

        monkeypatch.setattr(archive, 'read', track)
        monkeypatch.setattr(epub_import.base64, 'b64decode', lambda *a, **kw: pytest.fail('decoded image'))
        nav = epub_import.read_publication_navigation(archive, ident)
    assert nav == book['publication_navigation']
    assert bool(nav['pages']) == use_links
    bodies = [name for name in opened if name not in {'META-INF/container.xml', 'Book/book.opf', 'Book/nav/list'}]
    assert bodies == (['Book/intro.xhtml', MEMBER] if use_links else [])
    assert before == {p: p.read_bytes() for p in stage.rglob('*') if p.is_file()}


def test_repeated_spine_target_is_ambiguous_and_other_document_still_resolves(tmp_path):
    nav = nav_part('page-list', [(DOC, 'file'), (DOC + '#same', 'ambiguous'), (PREFACE + '#same', 'iv')])
    original, ident = publication(tmp_path, nav, '<p id="same">Survey.</p>', spine=('text', 'text', 'intro'))
    _, records = read_both(tmp_path, original, ident)
    assert records == {'pages': [('iv', 3, 0)], 'landmarks': []}


def test_fragment_only_links_are_local_to_the_nav_document(tmp_path):
    nav = (nav_part('page-list', [('#mark', 'vii'), (DOC + '#mark', 'absent spine item')]) +
           '<nav pub:type="landmarks"><ol><li><a href="#table">Tables</a></li></ol></nav>'
           '<h1>Survey</h1><p>Archive.</p><p id="table">Table <a id="mark"/>one.</p>')
    original, ident = publication(tmp_path, nav, '<p id="mark">Not in spine.</p>', spine=('nav',))
    chapters, records = read_both(tmp_path, original, ident)
    assert len(chapters) == 1
    assert records == {'pages': [('vii', 1, 1)], 'landmarks': [('Tables', 1, 1)]}


def test_landmark_relabeling_a_chapter_does_not_duplicate_toc_or_hide_bodymatter(tmp_path):
    nav = nav_part('toc', [(PREFACE, 'Preface'), (DOC, 'Observations')])
    nav += (f'<nav pub:type="landmarks"><ol><li><a pub:type="chapter" href="{DOC}">'
            f'Open observations</a></li><li><a pub:type="bodymatter" href="{DOC}">'
            f'Begin reading</a></li><li><a pub:type="chapter" href="{DOC}#sample">'
            'Sampling notes</a></li></ol></nav>')
    original, ident = publication(tmp_path, nav, '<p>First visit.</p><p id="sample">Results.</p>',
                                  spine=('intro', 'text'))
    _, records = read_both(tmp_path, original, ident)
    assert records['landmarks'] == [('Begin reading', 2, -1), ('Sampling notes', 2, 1)]


def test_wrapper_at_split_and_inline_anchor_after_illustration(tmp_path):
    nav = (nav_part('toc', [(DOC + '#title', 'Field notes')]) +
           nav_part('page-list', [(DOC + '#wrapper', '1'), (DOC + '#after-image', '2'),
                                  (DOC + '#broken-image', 'orphan')]))
    body = ('<p>Preface.</p><section id="wrapper"><h1 id="title">Field notes</h1>'
            '<p><img src="../图.png"/><a name="after-image"/></p>'
            '<img id="broken-image"/><p>Text after image.</p></section>')
    original, ident = publication(tmp_path, nav, body, spine=('text',))
    _, records = read_both(tmp_path, original, ident)
    assert records == {'pages': [('1', 2, -1), ('2', 2, 0)], 'landmarks': []}


@pytest.mark.parametrize('modern_pages, ncx_available, expected', [
    (False, True, 'vii'), (True, True, 'VII-a'), (False, False, None),
])
def test_hybrid_epub_uses_ncx_pages_without_changing_modern_toc(tmp_path, modern_pages, ncx_available, expected):
    opf = ('<package><metadata><title>Survey</title></metadata><manifest>'
           '<item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/>'
           '<item id="ncx" href="legacy.ncx" media-type="application/x-dtbncx+xml"/>'
           '<item id="c" href="t.xhtml" media-type="application/xhtml+xml"/>'
           '</manifest><spine toc="ncx"><itemref idref="c"/></spine></package>')
    nav = nav_part('toc', [('t.xhtml', 'Field report')])
    if modern_pages:
        nav += nav_part('page-list', [('t.xhtml#p', 'VII-a')])
    docs = {'Book/book.opf': opf, 'Book/nav.xhtml': f'<html xmlns:pub="{OPS}"><body>{nav}</body></html>',
            'Book/t.xhtml': '<html><body><p id="p">Field observations.</p></body></html>'}
    if ncx_available:
        docs['Book/legacy.ncx'] = ('<ncx><navMap><navPoint><navLabel>Old heading</navLabel>'
                                   '<content src="t.xhtml"/></navPoint></navMap><pageList><pageTarget>'
                                   '<navLabel>vii</navLabel><content src="t.xhtml#p"/>'
                                   '</pageTarget></pageList></ncx>')
    raw = illustrated_epub(extra=docs)
    original = tmp_path / 'survey.epub'
    original.write_bytes(raw)
    chapters, records = read_both(tmp_path, original, sha256(raw).hexdigest())
    assert [ch['name'] for ch in chapters] == ['Field report']
    assert records['pages'] == ([(expected, 1, 0)] if expected else [])
