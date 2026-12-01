"""Exercise publication links from an imported book in the normal Chrome reader."""
from urllib.parse import parse_qs, urlsplit

import pytest
from novel_reader_controls import reveal_reader_tools
from test_epub_import import illustrated_epub

expect = pytest.importorskip('playwright.sync_api').expect


def publication():
    header = '<html xmlns:epub="http://www.idpf.org/2007/ops"><head><title>考察札记</title>'
    css = '<link rel="stylesheet" href="book.css"/></head><body>'
    fill = ''.join(f'<p>沿岸观测记录第{i}段。测量水位与泥沙，并复核日期。</p>' for i in range(28))
    ref = '<a epub:type="noteref" href="notes.xhtml#one">〔注〕</a>'
    first = (header + css + '<h1>沿岸记录</h1><p class="imprint">观测手册初版</p>' +
             '<figure><img src="图.png" alt="沿岸剖面"/><figcaption>剖面示意</figcaption></figure>' +
             '<img src="https://offline.invalid/plate.png" alt="未附图"/>' +
             '<p id="first">首次测量' + ref + '</p>' + fill +
             '<p id="second">复核测量' + ref + '</p>' +
             '<p>同页说明<a epub:type="noteref" href="#one">〔同页注〕</a></p>' + fill +
             '<aside id="one" class="endnote" epub:type="footnote">同页的水位换算。'
             '<a epub:type="backlink" href="#first">回到正文</a></aside></body></html>')
    notes = (header + css + '<h1>附注</h1>' + fill +
             '<section hidden="hidden"><aside class="endnote" id="one" epub:type="footnote">附注中的水位换算。'
             '<a epub:type="noteref" href="end.xhtml">补充例子</a>'
             '<a epub:type="backlink" href="t.xhtml#first">回到正文</a></aside>'
             '<aside class="endnote">另一个隐藏注释。</aside></section>' + fill + '</body></html>')
    manifest = [('nav', 'toc', 'application/xhtml+xml', ' properties="nav"'),
                ('t', 't.xhtml', 'application/xhtml+xml', ''),
                ('end', 'end.xhtml', 'application/xhtml+xml', ''),
                ('notes', 'notes.xhtml', 'application/xhtml+xml', ''),
                ('pic', '图.png', 'image/png', ''), ('css', 'book.css', 'text/css', '')]
    opf = ('<package><metadata><title>潮汐札记</title><creator>观测组</creator></metadata><manifest>' +
           ''.join(f'<item id="{uid}" href="{href}" media-type="{mime}"{flags}/>'
                   for uid, href, mime, flags in manifest) + '</manifest>'
           '<spine><itemref idref="t"/><itemref idref="end"/></spine></package>')
    return illustrated_epub(extra={
        'Book/book.opf': opf, 'Book/t.xhtml': first, 'Book/notes.xhtml': notes,
        'Book/end.xhtml': header + css + '<h1>次日记录</h1><p>补充测量。</p></body></html>',
        'Book/toc': header + '</head><body><nav epub:type="toc"><ol>'
                    '<li><a href="t.xhtml">沿岸记录</a></li><li><a href="end.xhtml">次日记录</a>'
                    '</li></ol></nav></body></html>',
        'Book/book.css': '@import url("https://offline.invalid/remote.css"); '
                         'h2,.imprint{color:rgb(49,72,95);text-align:center}.imprint{font-style:italic}'
                         '.endnote{display:none!important}',
    })


@pytest.fixture
def library(reader_browser, tmp_path, monkeypatch):
    from app import app
    from server import novel_api

    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path))
    client = app.test_client()

    def add(name, data):
        response = client.post('/api/books/import', query_string={'filename': name}, data=data)
        assert response.status_code == 201, response.json
        return response.json['key']

    key = add('潮汐札记.epub', publication())
    chapters = client.get('/api/books/' + key).json['chapters']
    assert len(chapters) == 2
    base, page = reader_browser
    return base, page, key, chapters, add


def open_settings(page):
    reveal_reader_tools(page)
    page.get_by_role('button', name='阅读设置').click()


def opened(page):
    return page.frame_locator('#publisher-layout iframe:not([aria-hidden])')


def viewport_y(link):
    return link.evaluate('link => link.getBoundingClientRect().top')


def set_reference_position(link):
    link.evaluate('link => window.scrollBy(0, link.getBoundingClientRect().top - 170)')
    return viewport_y(link)


@pytest.mark.parametrize('width', [320, 1280])
def test_return_to_clicked_reference(library, width, tmp_path):
    base, fixture_page, key, chapters, _ = library
    context = fixture_page.context.browser.new_context(viewport={'width': width, 'height': 730}, has_touch=width == 320)
    try:
        page = context.new_page()
        external = []
        calls = []
        progress_writes = []
        errors = []

        def observe(route):
            if not route.request.url.startswith(base + '/'):
                external.append(route.request.url)
                return route.abort()
            return route.continue_()

        context.route('**/*', observe)
        page.on('pageerror', lambda exc: errors.append(str(exc)))
        page.on('request', lambda req: calls.append(parse_qs(urlsplit(req.url).query))
                if '/publisher-layout?' in req.url else None)
        page.on('request', lambda req: progress_writes.append(req.post_data)
                if req.url.endswith('/progress') and req.method == 'POST' else None)
        page.goto(f'{base}/reader/{key}?ch=1')
        open_settings(page)
        assert not calls
        opener = page.get_by_role('button', name='出版版式')
        opener.press('Enter')
        dialog = page.get_by_role('dialog', name='出版版式')
        frame = opened(page)
        imprint = frame.get_by_text('观测手册初版')
        expect(imprint).to_have_css('font-style', 'italic')
        expect(imprint).to_have_css('color', 'rgb(49, 72, 95)')
        assert dialog.get_by_role('heading').evaluate("el => getComputedStyle(el).color") != 'rgb(49, 72, 95)'
        assert frame.get_by_alt_text('沿岸剖面').evaluate('el => el.naturalWidth') == 80
        assert calls == [{'chapter_url': [chapters[0]['url']]}]
        progress_writes.clear()
        page.screenshot(path=tmp_path / f'publisher-reading-{width}.png')
        ref = frame.get_by_role('link', name='〔注〕', exact=True).nth(1)
        initial = set_reference_position(ref)
        assert 0 < initial < 300
        dest = ref.get_attribute('data-document')
        anchor = ref.get_attribute('data-anchor')
        with page.expect_response('**/publisher-layout?document=*') as response:
            if width == 320:
                ref.tap()
            else:
                ref.press('Enter')
        assert not response.value.json()['chapter_url']  # This note is outside the spine.
        note = frame.get_by_text('附注中的水位换算。', exact=False).last
        expect(note).to_be_focused()
        expect(note).to_be_in_viewport()
        expect(frame.get_by_text('另一个隐藏注释。')).to_be_hidden()
        assert calls[-1] == {'document': [dest], 'anchor': [anchor]}
        assert page.locator('#publisher-layout').evaluate('el => el.scrollWidth <= el.clientWidth')
        page.screenshot(path=tmp_path / f'publisher-note-{width}.png')
        # The second hop enters a spine document at its start, with no anchor.
        nested = frame.get_by_role('link', name='补充例子')
        nested.press('Enter')
        expect(frame.get_by_role('heading', name='次日记录')).to_be_visible()
        assert 'anchor' not in calls[-1]
        assert frame.locator('body').evaluate('() => scrollY') == 0
        page.keyboard.press('Escape')
        expect(nested).to_be_focused()
        expect(nested).to_be_in_viewport()
        expect(frame.get_by_text('另一个隐藏注释。')).to_be_hidden()
        if width == 320:
            page.set_viewport_size({'width': 390, 'height': 680})
        frame.get_by_role('link', name='回到正文').press('Enter')
        expect(ref).to_be_focused()
        assert abs(viewport_y(ref) - initial) <= 1
        page.screenshot(path=tmp_path / f'publisher-return-{page.viewport_size["width"]}.png')
        same = frame.get_by_role('link', name='〔同页注〕')
        same_note = frame.locator('aside').filter(has_text='同页的水位换算。')
        expect(same_note).to_be_hidden()
        initial = set_reference_position(same)
        same.press('Enter')
        expect(same_note).to_be_focused()
        expect(same_note).to_be_in_viewport()
        page.go_back()
        expect(same).to_be_focused()
        expect(same_note).to_be_hidden()
        assert abs(viewport_y(same) - initial) <= 1
        assert not progress_writes
        dialog.get_by_role('button', name='关闭').click()
        expect(opener).to_be_focused()
        expect(page.locator('#paper h1')).to_have_text(chapters[0]['name'])
        assert not external
        assert not errors
    finally:
        context.close()


@pytest.mark.parametrize('fault', ['missing', 'changed'])
def test_changed_original_and_retry(library, tmp_path, fault):
    base, page, key, chapters, _ = library
    page.goto(f'{base}/reader/{key}?ch=1')
    open_settings(page)
    page.get_by_role('button', name='出版版式').click()
    frame = opened(page)
    ref = frame.get_by_role('link', name='〔注〕', exact=True).nth(1)
    initial = set_reference_position(ref)
    original = tmp_path / key / 'original.epub'
    original.rename(original.with_suffix('.away'))
    if fault == 'changed':
        original.write_bytes(illustrated_epub())
    with page.expect_response('**/publisher-layout?document=*') as response:
        ref.press('Enter')
    assert response.value.status == (404 if fault == 'missing' else 409)
    dialog = page.get_by_role('dialog', name='出版版式')
    expect(dialog.get_by_role('button', name='重试')).to_be_visible()
    expect(ref).to_be_focused()
    assert abs(viewport_y(ref) - initial) <= 1
    original.with_suffix('.away').rename(original)
    dialog.get_by_role('button', name='重试').click()
    expect(frame.get_by_role('link', name='补充例子')).to_be_visible()
    expect(page.locator('#paper h1')).to_have_text(chapters[0]['name'])


def test_opaque_ids_missing_anchor_superseded_and_reopen(library):
    base, page, key, chapters, _ = library
    root, target, anchor = '初稿 + & / #', '附注 ?+/%', '（注 一）%#'
    fetches = []
    held = []
    attempts = 0

    def layout(route):
        nonlocal attempts
        args = parse_qs(urlsplit(route.request.url).query)
        fetches.append(args)
        if args == {'chapter_url': [chapters[1]['url']]}:
            dto = {'document': root, 'anchor': '', 'chapter_url': chapters[1]['url'], 'title': '次日记录',
                   'html': f'<a href="#" data-kind="note" data-document="{target}" data-anchor="{anchor}">批注</a>'}
        else:
            assert args == {'document': [target], 'anchor': [anchor]}
            attempts += 1
            if attempts == 2:
                held.append(route)
                return
            dto = {'document': target, 'anchor': anchor, 'chapter_url': '', 'title': '附注', 'html': '<p>旧资料</p>'}
        route.fulfill(json=dict(dto, css=''))

    page.route('**/publisher-layout?*', layout)
    page.goto(f'{base}/reader/{key}?ch=2')
    open_settings(page)
    opener = page.get_by_role('button', name='出版版式')
    opener.click()
    ref = opened(page).get_by_role('link', name='批注')
    ref.click()
    dialog = page.get_by_role('dialog', name='出版版式')
    expect(dialog.get_by_role('status')).to_contain_text('找不到')
    expect(ref).to_be_focused()
    with page.expect_request('**/publisher-layout?document=*'):
        dialog.get_by_role('button', name='重试').click()
    dialog.get_by_role('button', name='关闭').click()
    expect(opener).to_be_focused()
    opener.press('Enter')
    expect(ref).to_be_visible()
    held.pop().fulfill(json={'document': target, 'anchor': anchor, 'chapter_url': '', 'title': '附注',
                             'html': f'<p id="{anchor}">延迟的旧请求</p>', 'css': ''})
    expect(ref).to_be_visible()
    expect(dialog.get_by_role('button', name='返回引用处')).to_be_hidden()
    assert fetches[-1] == {'chapter_url': [chapters[1]['url']]}


def test_text_import_has_no_publication_entry(library):
    base, page, _, _, add = library
    key = add('简稿.txt', '第一章 潮汐\n\n这是普通文本。'.encode())
    calls = []
    page.on('request', lambda req: calls.append(req.url) if '/publisher-layout?' in req.url else None)
    page.goto(f'{base}/reader/{key}')
    open_settings(page)
    expect(page.get_by_role('button', name='出版版式')).to_have_count(0)
    assert not calls


def test_open_second_chapter_in_same_document_after_repair(library, tmp_path):
    base, page, _, _, add = library
    key = add('分章.epub', illustrated_epub())
    original = tmp_path / key / 'original.epub'
    original.rename(original.with_suffix('.away'))
    page.goto(f'{base}/reader/{key}?ch=2')
    open_settings(page)
    expect(page.locator('#paper h1')).to_have_text('黄昏')
    page.get_by_role('button', name='出版版式').press('Enter')
    dialog = page.get_by_role('dialog', name='出版版式')
    expect(dialog.get_by_role('status')).to_contain_text('原件')
    expect(dialog.locator('iframe')).to_have_count(0)
    original.with_suffix('.away').rename(original)
    dialog.get_by_role('button', name='重试').press('Enter')
    heading = opened(page).get_by_role('heading', name='黄昏')
    expect(heading).to_be_focused()
    expect(heading).to_be_in_viewport()
