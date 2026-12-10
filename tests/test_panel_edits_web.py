from io import BytesIO
import os
from pathlib import Path

import pytest
from zipfile import ZipFile

expect = pytest.importorskip("playwright.sync_api").expect

from PIL import Image
from test_manga_guided_web import settings, start, edge
from test_panel_edits import plain_cbz


def test_editor_download_and_publisher_readback(reader_browser, isolated_comic_library, tmp_path):
    client, _ = isolated_comic_library
    base, page = reader_browser
    data = plain_cbz()
    first = client.post('/api/manga/import?filename=coast.cbz', data=data).json['key']
    def read(key):
        page.goto(f'{base}/manga_reader?source=local_cbz&cid={key}&ch=0&pg=1')
        page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth === 1200 && !loading")
    api = '/api/manga/local_cbz/' + first
    chapter = client.get(api).json['chapters'][0]['id']
    assert client.post(api + '/bookmarks', json=dict(chapter_id=chapter, page=2, label='私人页标')).status_code == 200
    before = client.get(api + '/bookmarks').json
    assert before['items'][0]['label'] == '私人页标' and before['embedded'][0]['name'] == '灯塔'
    read(first)
    settings(page)
    page.get_by_role('button', name='校正本页分镜').click()
    editor = page.get_by_role('dialog', name='校正本页分镜')
    select = editor.get_by_label('当前画格')
    expect(select.locator('option')).to_have_count(4)
    editor.get_by_role('button', name='左右拆分').press('Enter')
    editor.get_by_role('button', name='推后一格').press('Enter')
    expect(select).to_have_value('1')
    editor.get_by_role('button', name='保存本页校订').press('Enter')
    expect(editor.locator('p[role=status]')).to_have_text('本页校订已保存')
    with page.expect_download() as download:
        editor.get_by_role('button', name='导出全书校订副本').press('Enter')
    target = tmp_path / '分镜校订.cbz'
    download.value.save_as(target)
    with ZipFile(BytesIO(data)) as src, ZipFile(target) as copy:
        assert all(src.read(n) == copy.read(n) for n in src.namelist())
    copied = client.post('/api/manga/import?filename=edited.cbz', data=target.read_bytes())
    assert copied.status_code == 201
    assert client.get(api + '/bookmarks').json == before
    derivative = client.get('/api/manga/local_cbz/' + copied.json['key'] + '/bookmarks').json
    assert derivative['embedded'] == before['embedded'] and not derivative['items']
    read(copied.json['key'])
    verify_five_frames(page)


def verify_five_frames(page):
    start(page)
    for i, color in enumerate([(134,89,152),(201,156,94),(109,147,155),(116,144,105),(173,120,134)], 1):
        expect(page.locator('.page-ind')).to_have_text(f'原第 1 页 · 出版者 · 第 {i} / 5 格')
        view = page.locator('.guided-crop').bounding_box()
        with Image.open(BytesIO(page.screenshot())) as shot:
            xy = (int(view['x'] + view['width']/2), int(view['y'] + view['height']/2))
            assert shot.getpixel(xy)[:3] == color
        if i < 5:
            edge(page, 'right')


@pytest.mark.skipif(not os.getenv("PANEL_ANDROID_CBZ"), reason="requires a copy exported by Android DocumentsUI")
def test_read_android_document_in_chrome(isolated_comic_library, reader_browser):
    base, page = reader_browser
    original = plain_cbz()
    copy = Path(os.environ["PANEL_ANDROID_CBZ"])
    with ZipFile(copy) as android, ZipFile(BytesIO(original)) as source:
        assert android.comment == source.comment
        assert set(android.namelist()) == set(source.namelist()) | {'reading.acbf'}
        assert all(source.read(n) == android.read(n) for n in source.namelist())
    page.goto(base + '/library?tab=downloaded')
    with page.expect_response(lambda r: '/api/manga/import?' in r.url) as imported:
        page.locator('#local-book-file').set_input_files(copy)
    assert imported.value.status == 201
    page.get_by_role('link', name='打开作品', exact=True).click()
    page.get_by_role('button', name='从头开始', exact=True).click()
    page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth === 1200 && !loading")
    verify_five_frames(page)
