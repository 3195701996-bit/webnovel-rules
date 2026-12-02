from io import BytesIO
import json
from pathlib import Path
import runpy
from urllib.parse import urlencode
from zipfile import ZipFile

from lxml import etree
import pytest
from PIL import Image

from engine.app_utils import cache_key_of
from novel_detail_web_actions import open_novel_tools


@pytest.fixture
def plates(tmp_path, monkeypatch):
    from engine import source_mgr
    from server import novel_api, state
    for module in (state, novel_api):
        monkeypatch.setattr(module, 'BOOKS_DIR', str(tmp_path / 'books'))
    monkeypatch.setattr(source_mgr, 'SOURCES_DIR', str(tmp_path / 'sources'))
    path = Path(__file__).resolve().parents[1] / 'android/app/src/androidTest/assets/online_illustrations/plates.py'
    publisher = runpy.run_path(str(path))['Plates'](tmp_path / 'books')
    try:
        yield publisher
    finally:
        publisher.close()


def test_old_cached_chapter_preserves_text_on_mismatch_or_missing_image(plates):
    from engine.online_illustrations import repair, EditionChanged
    p = plates
    p.directory.mkdir(parents=True)
    url = p.base + 'chap/1.html'
    chapter = dict(name='第一章 双灯', url=url)
    catalog = p.directory / '_state.json'
    catalog.write_text(json.dumps(dict(book=dict(source_uid=p.uid), chapters=[chapter])))
    body = p.directory / (cache_key_of(url) + '.cache')
    original = '第一章 双灯\r\n\r\n先看西岸。\r\n再看东岸。\r\n记录完毕。'
    body.write_bytes((original + '本地批注。').encode())
    before = catalog.read_bytes()
    with pytest.raises(EditionChanged):
        repair(p.directory, 1, url, lambda uid: p.rule)
    assert catalog.read_bytes() == before and body.read_bytes() == (original + '本地批注。').encode()
    body.write_bytes(original.encode())
    assert repair(p.directory, 1, url, lambda uid: p.rule) == dict(saved=1, missing=1)
    rows = json.loads(catalog.read_bytes())['chapters'][0]
    content = body.read_bytes().decode()
    for marker in rows['illustration_sources']:
        content = content.replace('\n' + marker + '\n', '')
    assert content == original
    b = body.read_bytes()
    p.recover()
    assert repair(p.directory, 1, url, lambda uid: p.rule) == dict(saved=2, missing=0)
    assert body.read_bytes() == b and p.requests[-1] == 'art/blue/plate.png'


def test_chrome_download_repair_offline_read_and_save_epub(plates, reader_browser, tmp_path):
    from playwright.sync_api import expect
    p = plates
    base, page = reader_browser
    page.set_default_timeout(10000)
    page.add_init_script("Object.defineProperty(window, 'showSaveFilePicker', {value:undefined})")
    page.goto(base + '/novel_detail?' + urlencode(dict(source_uid=p.uid, book_url=p.url, name=p.title)))
    with page.expect_response(lambda r: r.url.endswith('/api/tasks') and r.request.method == 'POST') as queued:
        page.get_by_role('button', name='下载本书', exact=False).click()
    task = queued.value.json()['id']
    page.wait_for_function("async url => (await (await fetch(url)).json()).status === 'done'", arg='/api/tasks/' + task)
    detail = f'{base}/novel_detail?key={p.key}'
    page.goto(detail)
    open_novel_tools(page)
    page.get_by_role('button', name='补采章节插图').click()
    dialog = page.get_by_role('dialog', name='补采章节插图')
    catalog = json.loads((p.directory / '_state.json').read_bytes())
    first, second = catalog['chapters']
    assert len(first['images']) == len(first['unavailable_images']) == 1 and 'images' not in second
    p.recover()
    prior = list(p.requests)
    dialog.get_by_role('button', name='补采本章').click()
    expect(dialog.get_by_role('status')).to_contain_text('本章已保存 2 处插图，待补 0 处')
    assert p.requests[len(prior):] == ['art/blue/plate.png']
    assert not any(url in p.requests for url in ('outside.png', 'unknown.png', 'promo.png', 'icon.png'))
    p.offline()
    before = p.visits()
    page.goto(f'{base}/reader/{p.key}?ch=1&catalog=local')
    page.wait_for_function("document.querySelectorAll('#paper img').length === 2 && [...document.querySelectorAll('#paper img')].every(i=>i.naturalWidth===120)")
    assert page.locator('#paper .body p').evaluate_all(
        "ps => ps.map(p => p.querySelector('img')?.alt || p.textContent.trim()).filter(Boolean)") == [
            '先看西岸。', '西岸红灯', '再看东岸。', '东岸蓝灯', '记录完毕。']
    assert page.locator('#paper img').evaluate_all("""imgs => imgs.map(i => {
      const c=document.createElement('canvas'), g=c.getContext('2d');g.drawImage(i,0,0);
      return [...g.getImageData(1,1,1,1).data].slice(0,3);
    })""") == [[211,51,61],[29,114,189]]
    page.screenshot(path=tmp_path / 'chapter.png')
    page.goto(detail)
    open_novel_tools(page)
    page.get_by_role('button', name='导出电子书').click()
    export = page.get_by_role('dialog', name='导出电子书', exact=True)
    export.get_by_role('combobox').select_option('epub')
    export.get_by_role('button', name='生成预览').click()
    expect(export).to_contain_text('正文插图 2 处 · 图像文件 2 个')
    with page.expect_download() as event:
        export.get_by_role('button', name='保存阅读版').click()
    out = tmp_path / '双灯.epub'
    event.value.save_as(out)
    with ZipFile(out) as archive:
        body = etree.fromstring(archive.read('EPUB/chapter-1.xhtml'))
        rows = body.xpath('//*[local-name()="p"]')
        assert [(r[0].get('alt') if len(r) else r.text) for r in rows] == [
            '先看西岸。', '西岸红灯', '再看东岸。', '东岸蓝灯', '记录完毕。']
        for i, color in [(1,'red'), (3,'blue')]:
            raw = archive.read('EPUB/' + rows[i][0].get('src'))
            assert raw == p.pixels[f'art/{color}/plate.png']
            assert Image.open(BytesIO(raw)).size == (120,80)
        assert '这段航线仅有文字。' in archive.read('EPUB/chapter-2.xhtml').decode()
    assert p.visits() == before


def test_resume_preserves_manual_image_repair_and_replaces_a_bad_asset(plates):
    from engine.crawler import CrawlTask
    from engine.online_illustrations import repair
    p = plates
    def task():
        return CrawlTask(p.rule, p.url, str(p.directory), resume=True)
    task().crawl()
    resumed = task()
    assert resumed._load_state()
    p.recover()
    url = p.base + 'chap/1.html'
    load = lambda uid: p.rule
    assert repair(p.directory, 1, url, load)['saved'] == 2
    resumed._save_state()
    saved = json.loads((p.directory / '_state.json').read_bytes())['chapters'][0]
    assert len(saved['images']) == 2
    image = next(value for value in saved['images'].values() if value['alt'] == '西岸红灯')
    asset = p.directory / 'assets' / image['file']
    asset.write_bytes(b'bad')
    prior = list(p.requests)
    repair(p.directory, 1, url, load)
    assert p.requests[len(prior):] == ['art/red/plate.png']
    assert asset.read_bytes() == p.pixels['art/red/plate.png']


def test_aozora_keeps_gaiji_text_separate_from_semantic_plate():
    from engine.adapters.aozora import _sections
    url = 'https://aozora.example/cards/1/files/book.html'
    document = ('<div class="main_text"><h2 id="ch">灯台</h2>夜明け'
                '<img class="gaiji" src="gaiji.png" alt="灯"/>。'
                '<img class="illustration" src="../art/plate.png" alt="挿絵：朝の港"/>終。</div>')
    _, text = _sections(document, '港', url)['ch']
    assert text.splitlines() == ['夜明け灯。', '〔插图 1：挿絵：朝の港〕', '終。']
    assert list(text.pictures.values()) == [dict(url='https://aozora.example/cards/1/art/plate.png', alt='挿絵：朝の港')]


def test_text_only_book_download_retry_and_epub_remain_text_only(plates, monkeypatch):
    from engine.crawler import CrawlTask
    from engine.online_illustrations import repair
    from engine.reader_export import build_reader_export
    p = plates
    original_page = p.page

    def plain(path):
        if path == 'chap/1.html':
            p.requests.append(path)
            return 200, '<article><p>白纸上记录潮位。</p><img src="../unmarked.png"></article>'
        return original_page(path)

    monkeypatch.setattr(p, 'page', plain)
    CrawlTask(p.rule, p.url, str(p.directory)).crawl()
    path = p.directory / '_state.json'
    before = path.read_bytes()
    state = json.loads(before)
    url = p.base + 'chap/1.html'
    body = p.directory / (cache_key_of(url) + '.cache')
    saved = body.read_bytes()
    assert repair(p.directory, 1, url, lambda uid: p.rule) == dict(saved=0, missing=0)
    assert body.read_bytes() == saved and path.read_bytes() == before
    assert not (p.directory / 'assets').exists() and 'unmarked.png' not in p.requests
    p.offline()
    output, report = build_reader_export(p.directory, state['chapters'], book_title=p.title, output_format='epub')
    assert report['image_file_count'] == report['illustration_count'] == 0
    with output, ZipFile(output) as archive:
        assert '白纸上记录潮位。' in archive.read('EPUB/chapter-1.xhtml').decode()
        assert all('/assets/' not in name for name in archive.namelist())
