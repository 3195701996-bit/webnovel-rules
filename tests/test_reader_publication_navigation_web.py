"""Drive the real reader and its two layouts with deterministic publication addresses."""
from novel_reader_controls import reveal_reader_tools
from urllib.parse import parse_qs, urlsplit

import pytest

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def reader(reader_browser):
    base, page = reader_browser
    chapters = [dict(index=i, name=f'调查记录 {i}', url=f'local:record/{i}', downloaded=True)
                for i in range(1, 1202)]
    book = dict(name='考察手记', chapters=chapters, total=len(chapters), done=len(chapters), percent=100)
    payloads = {}
    for ch in chapters[:3] + chapters[-1:]:
        index = ch['index']
        lines = [f'样本 {index}-{n}。' + '河流水位与上次测量相近。' * 7 for n in range(85)]
        lines[14] = '长段落。' + '观测记录。' * 940
        if index == 3:
            lines = []
        payloads[index] = dict(ch, total=len(chapters), revision=f'revision-{index}',
                               skip_title=True, content='\n\n'.join([ch['name'], *lines]))

    def entry(label, i, para):
        return dict(label=label, index=i, url=payloads[i]['url'], revision=f'revision-{i}', paragraph=para)
    nav = dict(pages=[entry('iv', 1, 50), entry('A-2', 2, 29), entry('42', 1201, 61)],
               landmarks=[entry('资料索引', 2, 77), entry('仅有标题的附录', 3, -1)])
    requests = []
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.on('console', lambda msg: errors.append(msg.text) if msg.type == 'error' else None)
    delayed = {}

    def api(route):
        url = urlsplit(route.request.url)
        path = url.path.removeprefix('/api/books/fieldnotes')
        requests.append((path, url.query))
        if not path:
            data = book
        elif path == '/publication-navigation':
            data = nav
        elif path.startswith('/chapter/'):
            i = int(path.split('/')[-1])
            identity = parse_qs(url.query).get('chapter_url', [''])[0]
            if identity in delayed:
                delayed[identity] = route
                return
            data = payloads.get(i, dict(downloaded=False))
        elif path == '/progress':
            data = dict(ok=True)
        else:
            return route.fulfill(status=404)
        route.fulfill(json=data)

    page.route('**/api/books/fieldnotes**', api)
    def start(width=1180):
        page.set_viewport_size(dict(width=width, height=780))
        page.goto(base + '/reader/fieldnotes?ch=1')
        expect(page).to_have_title('调查记录 1 · 考察手记')
    yield page, start, nav, payloads, requests, delayed
    assert not errors


def open_list(page, name):
    reveal_reader_tools(page)
    toggle = page.locator('#toc-toggle')
    if toggle.is_visible() and toggle.get_attribute('aria-expanded') != 'true':
        toggle.click()
    page.get_by_role('button', name=name, exact=True).click()
    return page.get_by_role('dialog', name=name)


def target(page, paragraph):
    return page.locator('#paper h1') if paragraph == -1 else page.locator('#paper .body > p').nth(paragraph)


def visible_target(page, paragraph):
    element = target(page, paragraph)
    expect(element).to_be_focused()
    assert element.evaluate("""el => {
      const r = el.getClientRects()[0], flow = el.closest('.reader-flow').getBoundingClientRect();
      const header = Math.max(0, document.querySelector('.topbar').getBoundingClientRect().bottom);
      const bottom = document.querySelector('.mobile-bar').getBoundingClientRect().top || innerHeight;
      return r.top >= header - 1 && r.top < bottom && r.left >= flow.left - 1 && r.left < flow.right;
    }""")
    return element


def test_scroll_exact_line_return_and_lazy_lookup(reader):
    page, start, nav, _, requests, _ = reader
    nav['pages'] += [dict(nav['pages'][0], label=str(n)) for n in range(100, 5100)]
    start()
    old = target(page, 14)
    # Set the reading edge several screens into a single paragraph.
    line_y = """p => {
      const range = new Range(); range.setStart(p.firstChild, 1300); range.setEnd(p.firstChild, 1301);
      return range.getBoundingClientRect().top;
    }"""
    y = old.evaluate(line_y)
    page.evaluate('y => window.scrollTo({top:y - 60, behavior:"instant"})', y)
    original = old.evaluate(line_y)
    dialog = open_list(page, '纸书页码')
    expect(dialog.locator('li')).to_have_count(40)
    dialog.get_by_role('button', name='下一组').click()
    expect(dialog.locator('li')).to_have_count(40)
    assert page.locator('#chapter-list .ch').count() == 200
    query = dialog.get_by_role('searchbox')
    query.fill('A-')
    query.press('Enter')
    expect(dialog.get_by_role('button', name='A-2')).to_be_focused()
    query.fill('5099')
    expect(dialog.locator('li')).to_have_count(1)
    query.fill('４２')
    query.press('Enter')
    expect(page.locator('#paper h1')).to_have_text('调查记录 1201')
    visible_target(page, 61)
    assert page.locator('#chapter-list .ch').count() == 1
    # The text reflows before Return. The same original line should be at
    # the same viewport inset after relayout, even deep inside the paragraph.
    page.set_viewport_size(dict(width=970, height=700))
    page.get_by_role('button', name='返回跳转前位置').click()
    expect(old).to_be_focused()
    assert abs(old.evaluate(line_y) - original) < 35  # within one rewrapped line
    expect(page.get_by_role('button', name='返回跳转前位置')).to_have_count(0)
    assert ('/chapter/1201', 'chapter_url=local%3Arecord%2F1201') in requests
    assert ('/chapter/1', 'chapter_url=local%3Arecord%2F1') in requests

    before = page.evaluate('scrollY')
    dialog = open_list(page, '纸书页码')
    dialog.get_by_role('searchbox').fill('IV')
    dialog.get_by_role('searchbox').press('Enter')
    visible_target(page, 50)
    page.get_by_role('button', name='返回跳转前位置').click()
    expect(old).to_be_focused()
    assert abs(page.evaluate('scrollY') - before) <= 1


def test_paged_mobile_reflow_heading_and_nested_return(reader):
    page, start, _, _, requests, _ = reader
    start(width=390)
    assert ('/publication-navigation', '') not in requests
    reveal_reader_tools(page)
    page.get_by_role('button', name='阅读设置').click()
    page.get_by_label('阅读方式').select_option('paged')
    page.keyboard.press('Escape')
    controls = page.get_by_role('navigation', name='屏幕翻页')
    controls.get_by_role('button', name='下一屏').click()
    first = controls.locator('output').inner_text()
    assert first.startswith('2 /')
    dialog = open_list(page, '纸书页码')
    expect(page.locator('.reader-side')).to_be_hidden()
    expect(page.locator('#chapter-list .ch').first).to_be_hidden()
    expect(page.locator('#toc-overlay')).to_be_hidden()
    dialog.get_by_role('button', name='关闭').click()
    expect(page.locator('.reader-side')).to_be_visible()
    dialog = open_list(page, '纸书页码')
    dialog.get_by_role('searchbox').fill('a-2')
    dialog.get_by_role('searchbox').press('Enter')
    visible_target(page, 29)
    assert not controls.locator('output').inner_text().startswith('1 /')
    reveal_reader_tools(page)
    assert page.locator('#toc-toggle').get_attribute('aria-expanded') == 'false'
    back = page.get_by_role('button', name='返回跳转前位置')
    assert back.bounding_box()['y'] + back.bounding_box()['height'] <= controls.bounding_box()['y']
    back.click()
    expect(controls.locator('output')).to_have_text(first)

    dialog = open_list(page, '纸书页码')
    dialog.get_by_role('button', name='iv ').click()
    visible_target(page, 50)
    page.set_viewport_size(dict(width=420, height=700))
    reveal_reader_tools(page)
    page.get_by_role('button', name='阅读设置').click()
    page.get_by_role('button', name='A+').click()
    page.keyboard.press('Escape')
    # Verify the same paragraph's first fragment stays on screen after reflow.
    assert target(page, 50).evaluate('p => {const r=p.getClientRects()[0]; return r.left>=0 && r.right<=innerWidth+1}')
    dialog = open_list(page, '书内导航')
    dialog.get_by_role('button', name='仅有标题的附录').click()
    visible_target(page, -1)
    expect(page.locator('#paper .body p')).to_have_count(0)
    expect(controls.locator('output')).to_have_text('1 / 1 屏')
    dialog = open_list(page, '书内导航')
    dialog.get_by_role('button', name='资料索引').click()
    visible_target(page, 77)
    page.get_by_role('button', name='返回跳转前位置').click()
    visible_target(page, -1)
    page.get_by_role('button', name='返回跳转前位置').click()
    expect(page.locator('#paper h1')).to_have_text('调查记录 1')
    assert target(page, 50).evaluate('p => {const r=p.getClientRects()[0]; return r.left>=0 && r.right<=innerWidth+1}')


@pytest.mark.parametrize('fault', ['revision', 'url', 'paragraph'])
def test_stale_target_preserves_reader_and_toc(reader, fault):
    page, start, nav, chapters, _, _ = reader
    if fault == 'paragraph':
        nav['pages'][0]['paragraph'] = 999
    start()
    dialog = open_list(page, '纸书页码')
    if fault != 'paragraph':
        chapters[1][fault] = 'changed-after-display'
    dialog.get_by_role('button', name='iv ').click()
    expect(dialog.get_by_role('status')).to_contain_text('目标位置已变更')
    expect(page.locator('#publication-back')).to_be_hidden()
    expect(page.locator('#paper h1')).to_have_text('调查记录 1')
    dialog.get_by_role('button', name='关闭').click()
    page.locator('#toc-search').fill('调查记录 1201')
    page.locator('#chapter-list .ch').click()
    expect(page.locator('#paper h1')).to_have_text('调查记录 1201')


def test_stale_return_and_cancelled_response(reader):
    page, start, _, chapters, _, delayed = reader
    start()
    dialog = open_list(page, '书内导航')
    delayed['local:record/2'] = None
    with page.expect_request('**/chapter/2?chapter_url=*'):
        dialog.get_by_role('button', name='资料索引').click()
    dialog.get_by_role('button', name='仅有标题的附录').click()
    visible_target(page, -1)
    with page.expect_response('**/chapter/2?chapter_url=*'):
        delayed.pop('local:record/2').fulfill(json=chapters[2])
    chapters[1]['revision'] = 'new-edition'
    page.get_by_role('button', name='返回跳转前位置').click()
    expect(page.locator('#publication-back-status')).to_contain_text('目标位置已变更')
    expect(page.locator('#paper h1')).to_have_text('调查记录 3')


@pytest.mark.parametrize('kind', ['pages', 'landmarks', 'both'])
def test_absent_sections_hide_independently(reader, kind):
    page, start, nav, _, _, _ = reader
    for key in nav:
        if key == kind or kind == 'both':
            nav[key] = []
    with page.expect_response('**/publication-navigation'):
        start()
    for key, entries in nav.items():
        button = page.locator(f'[data-list="{key}"]')
        if entries:
            expect(button).to_be_visible()
        else:
            expect(button).to_be_hidden()
    page.locator('#chapter-list .ch').nth(1).click()
    expect(page.locator('#paper h1')).to_have_text('调查记录 2')


def test_paged_return_recovers_text_inside_a_multicolumn_paragraph(reader):
    page, start, nav, _, _, _ = reader
    nav['pages'].append(dict(nav['pages'][0], label='长段', paragraph=14))
    start(width=390)
    reveal_reader_tools(page)
    page.get_by_role('button', name='阅读设置').click()
    page.get_by_label('阅读方式').select_option('paged')
    page.keyboard.press('Escape')
    dialog = open_list(page, '纸书页码')
    dialog.get_by_role('button', name='长段').click()
    visible_target(page, 14)
    page.keyboard.press('ArrowRight')
    page.keyboard.press('ArrowRight')
    para = target(page, 14)
    offset = para.evaluate("""p => {
        const flow = p.closest('.reader-flow').getBoundingClientRect();
        const caret = document.caretRangeFromPoint(flow.left + 15, flow.top + 20);
        return caret.startContainer === p.firstChild ? caret.startOffset : -1;
    }""")
    assert offset > 100
    dialog = open_list(page, '书内导航')
    dialog.get_by_role('button', name='仅有标题的附录').click()
    visible_target(page, -1)
    page.set_viewport_size(dict(width=490, height=730))
    page.get_by_role('button', name='返回跳转前位置').click()
    expect(para).to_be_focused()
    assert para.evaluate("""(p, offset) => {
        const r = new Range(); r.setStart(p.firstChild, offset); r.setEnd(p.firstChild, offset + 1);
        const box = r.getBoundingClientRect(), flow = p.closest('.reader-flow').getBoundingClientRect();
        return box.left >= flow.left - 1 && box.right <= flow.right + 1 &&
            box.top >= flow.top - 1 && box.bottom <= flow.bottom + 1;
    }""", offset)


def test_jump_and_return_follow_verified_urls_through_toc_reorder(reader):
    page, start, nav, chapters, _, _ = reader
    start()
    dialog = open_list(page, '书内导航')
    book = page.evaluate("fetch('/api/books/fieldnotes').then(r => r.json())")
    toc = book['chapters']
    toc[0], toc[1] = dict(toc[1], index=1), dict(toc[0], index=2)
    for entries in nav.values():
        for entry in entries:
            if entry['index'] in (1, 2):
                entry['index'] = 3 - entry['index']
    page.route('**/api/books/fieldnotes', lambda route: route.fulfill(json=book))

    def chapter_by_url(route):
        url = parse_qs(urlsplit(route.request.url).query)['chapter_url'][0]
        original = int(url.split('/')[-1])
        route.fulfill(json=dict(chapters[original], index=3-original))

    page.route('**/chapter/*?chapter_url=*', chapter_by_url)
    dialog.get_by_role('button', name='资料索引').click()
    visible_target(page, 77)
    expect(page.locator('#chapter-list .current')).to_have_text('1. 调查记录 2')
    dialog = open_list(page, '书内导航')
    expect(dialog.get_by_role('button', name='资料索引')).to_contain_text('第 1 章')
    dialog.get_by_role('button', name='关闭').click()
    page.get_by_role('button', name='返回跳转前位置').click()
    visible_target(page, -1)
    expect(page.locator('#chapter-list .current')).to_have_text('2. 调查记录 1')


@pytest.mark.parametrize("labels,expected", [
    ([(0, "41"), (1, "42")], "调查记录 1，纸书第 42 页，第 3 段"),
    ([(0, "41"), (1, "42"), (1, "42a")], "调查记录 1，第 3 段"),
    ([], "调查记录 1，第 3 段"),
])
def test_announce_at_keyboard_caret_and_continue_same_sentence(reader, labels, expected):
    page, start, nav, payloads, _, _ = reader
    ch = payloads[1]
    ch["content"] = "\n".join([ch["name"], "第一页末句。", "第二页开头。", "第二页继续这一句。"])
    nav["pages"] = [dict(label=label, index=1, url=ch["url"], revision=ch["revision"], paragraph=p)
                    for p, label in labels]
    nav["pages"].append(dict(label="错页", index=1, url=ch["url"], revision="old", paragraph=2))
    start()
    page.locator("#keyboard-reading-entry").press("Enter")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowDown")
    page.keyboard.press("ArrowRight")
    para = page.locator("#paper .body > p").nth(2)
    expect(para).to_be_focused()
    expect(page.locator("#paper .body > p").first).to_be_in_viewport()
    offset = page.evaluate("getSelection().focusOffset")
    assert offset == 1
    page.keyboard.press("Alt+Shift+i")
    expect(page.locator("#keyboard-reading-position")).to_have_text(expected)
    session = page.context.new_cdp_session(page)
    try:
        tree = session.send("Accessibility.getFullAXTree")["nodes"]
        live = next(n for n in tree if n.get("role", {}).get("value") == "status" and any(
            p["name"] == "atomic" and p["value"]["value"] for p in n.get("properties", [])) and any(
                child.get("name", {}).get("value") == expected and child["nodeId"] in n.get("childIds", [])
                for child in tree))
        assert any(p["name"] == "live" and p["value"]["value"] == "polite" for p in live["properties"])
    finally:
        session.detach()
    expect(para).to_be_focused()
    assert page.evaluate("getSelection().focusOffset") == offset
    page.keyboard.press("ArrowRight")
    assert page.evaluate("getSelection().focusOffset") == offset + 1
