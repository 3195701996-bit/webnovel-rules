import hashlib
import io
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import expect

FIXTURE = Path(__file__).resolve().parents[1] / 'android/app/src/androidTest/assets/pdf151/two-columns.pdf'
COLORS = ('d6eaf4', 'f2d8b9', 'c5e8cc', 'ecd0df', 'd6cffa', 'b6e7df', 'f6e6ac', 'cbd7eb')
SLOT = ('左上', '左下', '右上', '右下')


def show_tools(page):
    if page.locator("#pdf-header").is_hidden():
        page.get_by_role("button", name="显示阅读工具", exact=True).click()


def test_import_original_and_pdf_boundaries(tmp_path, monkeypatch):
    import app
    from server import novel_api
    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path / 'books'))
    client = app.app.test_client()
    endpoint = '/api/books/import?filename=chart.pdf'
    raw = FIXTURE.read_bytes()
    assert client.post(endpoint, data=b'invalid PDF').status_code == 400
    assert not list((tmp_path / 'books').iterdir())
    key = client.post(endpoint, data=raw).json['key']
    assert key == 'local_pdf_' + hashlib.sha256(raw).hexdigest()
    assert client.post(endpoint, data=raw).json['created'] is False
    original = client.get(f'/api/books/{key}/original')
    assert original.data == raw and original.mimetype == 'application/pdf'
    for n in (0, 3):
        assert client.get(f'/api/pdf/{key}/page/{n}.png').status_code == 404
    assert client.get('/api/pdf/unregistered/page/1.png').status_code == 404


def test_narrow_chrome_reads_pixels_in_column_order_and_returns(reader_browser, tmp_path):
    base, page = reader_browser
    page.set_viewport_size({'width': 360, 'height': 760})
    page.goto(base + '/library?tab=downloaded')
    with page.expect_file_chooser() as event:
        page.locator('label.shelf-import').filter(has=page.locator('#local-book-file')).click()
    event.value.set_files(str(FIXTURE))
    page.get_by_role('link', name='打开作品').click()
    show_tools(page)
    mode = page.locator('#mode')
    view = page.locator('main')
    output = page.locator('output')

    def capture():
        return Image.open(io.BytesIO(view.screenshot())).convert('RGB')

    def sample(image, x, y):
        # Every original page and each quadrant has the physical aspect ratio 2:3.
        w = min(image.width, image.height * 2 / 3)
        h = w * 1.5
        return bytes(image.getpixel((round((image.width-w)/2+w*x), round((image.height-h)/2+h*y)))).hex()

    def quadrant(n):
        show_tools(page)
        expect(output).to_have_text(f'第 {n//4 + 1} / 2 页 · {SLOT[n%4]}')
        expect(mode).to_be_enabled()
        assert sample(capture(), .5, .70) == COLORS[n]

    expect(mode).to_be_enabled()
    mode.click()
    quadrant(0)
    expect(page.locator('#prev')).to_be_disabled()
    for n in range(1, 8):
        page.get_by_role('button', name='下一步').click()
        quadrant(n)
    expect(page.locator('#next')).to_be_disabled()
    for n in range(6, 1, -1):
        page.keyboard.press('ArrowLeft')
        quadrant(n)
    mode.click()
    expect(mode).to_have_text('返回原栏')
    whole = capture()
    assert [sample(whole, x, .545) for x in (.12, .88)] == ['176b72'] * 2
    for x, y in ((.25, 295), (.5, 288), (.75, 292)):
        assert sample(whole, x, 1 - y/600) == 'ffd15c'
    assert [sample(whole, x, .85) for x in (.25, .75)] == [COLORS[1], COLORS[3]]
    page.screenshot(path=tmp_path / 'web-whole.png')
    expect(page.locator('#next')).to_be_disabled()
    mode.click()
    quadrant(2)
    page.screenshot(path=tmp_path / 'web-column.png')
    page.get_by_role('link', name='返回书架').click()
    page.locator('#books .card').filter(has_text='two-columns').get_by_role('button', name='阅读', exact=True).click()
    quadrant(2)
    page.keyboard.press('ArrowLeft')
    quadrant(1)


def test_pdf_progress_preview_commit_keyboard_and_reopen(reader_browser, tmp_path, monkeypatch):
    from server import novel_api
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path / "books"))
    base, page = reader_browser
    page.set_viewport_size({"width": 360, "height": 760})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.goto(base + "/library?tab=downloaded")
    page.locator("#local-book-file").set_input_files(str(FIXTURE))
    page.get_by_role("link", name="打开作品").click()
    show_tools(page)
    slider = page.get_by_role("slider", name="PDF 原页进度")
    mode = page.locator("#mode")
    expect(slider).to_be_enabled()
    mode.click()
    page.locator("#next").click()
    expect(page.locator("output")).to_have_text("第 1 / 2 页 · 左下")
    pages = []
    page.on("request", lambda r: pages.append(r.url) if "/api/pdf/" in r.url else None)
    slider.evaluate("(s)=>{s.value='2';s.dispatchEvent(new Event('input',{bubbles:true}));}")
    expect(page.locator("output")).to_have_text("跳到第 2 / 2 页")
    page.wait_for_timeout(4200)  # Hold a preview past the normal idle timeout.
    expect(slider).to_be_visible()
    assert pages == []
    slider.dispatch_event("change")
    expect(mode).to_be_enabled()
    expect(page.locator("output")).to_have_text("第 2 / 2 页 · 左上")
    assert len(pages) == 1 and pages[0].endswith("/page/2.png")
    page.reload()
    show_tools(page)
    expect(slider).to_be_enabled()
    expect(page.locator("output")).to_have_text("第 2 / 2 页 · 左上")
    slider.focus()
    page.keyboard.press("ArrowLeft")
    expect(mode).to_be_enabled()
    expect(page.locator("output")).to_have_text("第 1 / 2 页 · 左上")
    page.screenshot(path=str(tmp_path / "pdf-progress-mobile.png"))
    assert not errors
    assert not page.locator("vite-error-overlay,nextjs-portal").count()
    assert page.locator("body").evaluate("e=>e.scrollWidth<=innerWidth")


@pytest.mark.parametrize("width", [360, 1180])
def test_pdf_small_center_controls_hide_without_consuming_outer_page_taps(reader_browser, tmp_path, monkeypatch, width):
    from server import novel_api
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path / "books"))
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 800})
    page.goto(base + "/library?tab=downloaded")
    page.locator("#local-book-file").set_input_files(str(FIXTURE))
    page.get_by_role("link", name="打开作品").click()
    expect(page.locator("main img")).to_be_visible()
    expect(page.locator("#pdf-header")).to_be_hidden()
    expect(page.locator("#pdf-footer")).to_be_hidden()
    image = page.locator("main")
    bounds = image.bounding_box()
    page.mouse.click(bounds["x"] + bounds["width"] * .5, bounds["y"] + bounds["height"] * .4)
    expect(page.locator("#pdf-footer")).to_be_hidden()
    page.get_by_role("button", name="显示阅读工具").click()
    expect(page.locator("#pdf-header")).to_be_visible()
    expect(page.get_by_role("slider", name="PDF 原页进度")).to_be_visible()
    toggle = page.locator("#pdf-tools-toggle").bounding_box()
    assert toggle["width"] <= min(bounds["width"] * .22 + 1, 96 if width >= 600 else width)
    expect(page.locator("#pdf-footer")).to_be_hidden(timeout=6500)
    bounds = image.bounding_box()
    page.mouse.click(bounds["x"] + bounds["width"] * .9, bounds["y"] + bounds["height"] * .5)
    page.wait_for_function("document.querySelector('main img').src.endsWith('/page/2.png') && !document.querySelector('main img').hidden")
    expect(page.locator("#pdf-footer")).to_be_hidden()
    page.get_by_role("button", name="显示阅读工具").click()
    expect(page.locator("output")).to_have_text("第 2 / 2 页 · 整页")
    page.get_by_role("button", name="双栏阅读").click()
    expect(page.locator("#pdf-footer")).to_be_hidden(timeout=6500)
    page.get_by_role("button", name="显示阅读工具").click()
    page.keyboard.press("Escape")
    expect(page.locator("#pdf-header")).to_be_hidden()
    page.screenshot(path=str(tmp_path / f"pdf-immersive-{width}.png"))
