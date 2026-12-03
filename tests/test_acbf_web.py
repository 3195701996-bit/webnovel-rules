from io import BytesIO

import pytest
from PIL import Image

from test_acbf import SAMPLE
from test_manga_guided_web import controls, edge, start

expect = pytest.importorskip('playwright.sync_api').expect


def test_shelf_import_publisher_frames_and_language(isolated_comic_library, reader_browser):
    base, page = reader_browser
    requests = []
    page.on('request', lambda req: requests.append(req.url))
    page.goto(base + '/library?tab=downloaded')
    with page.expect_response(lambda r: '/api/manga/import?' in r.url) as imported:
        page.locator('#local-book-file').set_input_files(SAMPLE)
    assert imported.value.status == 201
    page.get_by_role('link', name='打开作品', exact=True).click()
    page.get_by_role('button', name='从头开始', exact=True).click()
    page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth > 0 && !loading")
    start(page)

    def frame(n, i, color):
        expect(page.locator('.page-ind')).to_have_text(f'原第 {n} 页 · 出版者 · 第 {i} / 3 格')
        view = page.locator('.guided-crop').bounding_box()
        page.mouse.move(1, 1)
        with Image.open(BytesIO(page.screenshot())) as shot:
            assert shot.getpixel((int(view['x'] + view['width']/2), int(view['y'] + view['height']/2)))[:3] == color
    green, red, blue = (91,128,68), (176,70,54), (41,79,146)
    frame(1,1,green)
    # Artwork outside the slanted top-right edge is purple in the original.
    image = page.locator('.guided-crop .page-img').bounding_box()
    with Image.open(BytesIO(page.screenshot())) as shot:
        corner = shot.getpixel((int(image['x'] + .96*image['width']), int(image['y'] + .54*image['height'])))
        assert corner[:3] != (171,63,157)
    controls(page)
    page.locator('#publisher-language').select_option('zh')
    expect(page.locator('#publisher-transcript')).to_contain_text('本页没有 zh 对白')
    edge(page, 'left')
    frame(1,2,red)
    edge(page, 'left')
    frame(1,3,blue)
    edge(page, 'left')
    frame(2,1,blue)
    expect(page.locator('.publisher-area', has_text='蓝灯已亮。')).to_be_visible()
    expect(page.locator('#publisher-transcript')).to_have_text('蓝灯已亮。')
    area = page.locator('.publisher-area', has_text='蓝灯已亮。').bounding_box()
    x, y = int(area['x'] + 6), int(area['y'] + 6)
    def rendered_color():
        with Image.open(BytesIO(page.screenshot())) as shot:
            return shot.getpixel((x, y))[:3]
    assert rendered_color() == (255,255,255)
    controls(page)
    page.locator('#publisher-language').select_option('')
    assert rendered_color() == blue
    page.locator('#publisher-language').select_option('en')
    frame(2,1,blue)
    expect(page.locator('#publisher-transcript')).to_have_text('Blue lamp lit.')
    edge(page, 'left')
    frame(2,2,green)
    edge(page, 'left')
    frame(2,3,red)
    edge(page, 'left')
    expect(page.locator('.page-ind')).to_contain_text('本页没有可用的出版者分镜，显示整页')
    edge(page, 'right')
    frame(2,3,red)
    assert all(u.startswith(base+'/') for u in requests)
    assert not any(path in u for u in requests for path in ('/api/manga/panels', '/ocr', '/translate'))


def test_half_page_does_not_use_full_sheet_publisher_coordinates(isolated_comic_library, reader_browser):
    client, _ = isolated_comic_library
    origin, page = reader_browser
    imported = client.post('/api/manga/import?filename=harbour.cbz', data=SAMPLE.read_bytes())
    assert imported.status_code == 201
    key = imported.json['key']
    api = '/api/manga/local_cbz/' + key
    chapter = client.get(api).json['chapters'][0]['id']
    result = client.post(api + '/chapter/' + chapter + '/scan-half/1',
                         json=dict(action='split', first='right', seam=208))
    assert result.status_code == 200
    page.goto(origin + '/manga_reader?source=local_cbz&cid=' + key + '&ch=0&pg=1')
    page.wait_for_function("document.querySelector('#manga-page-0')?.naturalWidth === 192")
    start(page)
    expect(page.locator('.page-ind')).to_contain_text('本页没有可用的出版者分镜，显示整页')
    assert not page.locator('.publisher-area').count()
    edge(page, 'left')
    page.wait_for_function("document.querySelector('#manga-page-1')?.naturalWidth === 208")
    expect(page.locator('.page-ind')).to_contain_text('本页没有可用的出版者分镜，显示整页')
    edge(page, 'left')
    expect(page.locator('.page-ind')).to_have_text('原第 2 页 · 出版者 · 第 1 / 3 格')
