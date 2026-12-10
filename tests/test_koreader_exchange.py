"""Real KOReader Android sidecars and same-title PDFs, served to isolated Chrome."""
import hashlib
import shutil
from pathlib import Path

from playwright.sync_api import expect
from test_pdf_columns import show_tools

FIXTURES = Path(__file__).parent / "fixtures/koreader088"


def key(folder):
    return "local_pdf_" + hashlib.sha256((folder / "Atlas.pdf").read_bytes()).hexdigest()


def test_edition_rechecks_library_original(tmp_path, monkeypatch):
    import app
    from server import novel_api

    monkeypatch.setattr(novel_api, 'BOOKS_DIR', str(tmp_path))
    client = app.app.test_client()
    path = FIXTURES / 'A'
    raw = (path / 'Atlas.pdf').read_bytes()
    book = client.post('/api/books/import?filename=Atlas.pdf', data=raw).json['key']
    assert book == key(path)
    url = '/api/reading-device/pdf/' + book
    assert client.get(url).json['partial_md5'] == '9523bfba36d396c39da5f3b4c6f339ff'
    (tmp_path / book / 'original.pdf').write_bytes((FIXTURES / 'B/Atlas.pdf').read_bytes())
    assert client.get(url).status_code == 409
    assert client.get('/api/reading-device/pdf/not-a-book').status_code == 404


def test_real_device_to_shelf_backread_export_and_late_copy(reader_browser, tmp_path, request, monkeypatch):
    from server import novel_api, state
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "library"))
    base, desktop = reader_browser
    context = desktop.context.browser.new_context(viewport={"width": 375, "height": 780})
    request.addfinalizer(context.close)
    context.route("**/*", lambda route: route.continue_()
                  if route.request.url.startswith(base + "/") else route.abort())
    page = context.new_page()
    a, b = FIXTURES / 'A', FIXTURES / 'B'
    settings = base + '/library?view=settings'

    def select(folder):
        page.locator('#folder').set_input_files(folder)

    page.goto(base + '/library?tab=downloaded')
    page.locator('#local-book-file').set_input_files(a / 'Atlas.pdf')
    page.get_by_role('link', name='打开作品').click()
    show_tools(page)
    expect(page.locator('#mode')).to_be_enabled()
    page.goto(settings)
    page.get_by_role('link', name='与 KOReader 交换 PDF 进度').click()
    select(b)
    expect(page.get_by_role('status')).to_contain_text('书架没有这份原件')
    assert page.request.post(base + '/api/books/import?filename=Atlas.pdf', data=(b / 'Atlas.pdf').read_bytes()).ok

    select(a)
    expect(page.locator('#device-page')).to_have_text('第 3 / 6 页')
    expect(page.locator('#library-page')).to_have_text('第 1 / 6 页')
    page.screenshot(path=tmp_path / 'exchange-preview.png', full_page=True)
    page.get_by_role('button', name='使用设备原页').click()
    page.locator('#read').click()
    show_tools(page)
    expect(page.locator('output')).to_have_text('第 3 / 6 页 · 整页')
    expect(page.locator('#mode')).to_be_enabled()
    page.screenshot(path=tmp_path / 'shelf-import-page3.png')
    page.get_by_role('button', name='上一步').click()
    expect(page.locator('#mode')).to_be_enabled()
    expect(page.locator('output')).to_have_text('第 2 / 6 页 · 整页')
    page.goto(settings)
    page.get_by_role('link', name='与 KOReader 交换 PDF 进度').click()
    select(a)
    expect(page.locator('#library-page')).to_have_text('第 2 / 6 页')
    with page.expect_download() as event:
        page.get_by_role('button', name='导出书架原页到状态文件').click()
    assert event.value.suggested_filename == 'metadata.pdf.lua'
    event.value.save_as(tmp_path / 'metadata.pdf.lua')
    result = (tmp_path / 'metadata.pdf.lua').read_text()
    assert '["last_page"] = 2,' in result and key(a)[10:] in result

    select(a)
    expect(page.locator('#reason')).to_contain_text('晚到')
    expect(page.locator('#import-page')).to_be_disabled()
    page.screenshot(path=tmp_path / 'late-copy.png', full_page=True)
    page.get_by_role('button', name='取消').click()
    select(b)
    expect(page.locator('#library-page')).to_have_text('尚未阅读')
    expect(page.locator('#warning')).to_be_hidden()
    assert page.evaluate('(k) => JSON.parse(localStorage.getItem("pdf-cursor:"+k)).page', key(a)) == 2

    impostor = tmp_path / 'B'
    shutil.copytree(b, impostor)
    # This sidecar genuinely came from KOReader for B but held A's partial checksum.
    shutil.copy(FIXTURES / 'B-first-state.lua', impostor / 'Atlas.sdr/metadata.pdf.lua')
    select(impostor)
    expect(page.locator('#status')).to_contain_text('版本或目录不符')
    expect(page.locator('#review')).to_be_hidden()

    # Another reading tab changes A after preview. The pending import must not overwrite it.
    select(a)
    expect(page.locator('#reason')).to_contain_text('晚到')
    page.locator('#confirm-conflict').check()
    other = page.context.new_page()
    try:
        other.goto(base + '/reader/' + key(a))
        show_tools(other)
        other.get_by_role('button', name='上一步').click()
        expect(other.locator('#mode')).to_be_enabled()
        expect(other.locator('output')).to_contain_text('第 1 / 6 页')
        page.locator('#import-page').click()
        expect(page.locator('#status')).to_contain_text('核对后位置已改变')
        other.reload()
        show_tools(other)
        expect(other.locator('output')).to_contain_text('第 1 / 6 页')
    finally:
        other.close()

    # Same filename, same path, six pages, even the same KOReader samples.
    # An appended PDF comment changes the edition's full digest only.
    replacement = tmp_path / 'A'
    shutil.copytree(a, replacement)
    revised = replacement / 'Atlas.pdf'
    with revised.open('ab') as pdf:
        pdf.write(b'\n% Revised digital edition\n')
    distinct = page.request.post(base + '/api/books/import?filename=Atlas.pdf', data=revised.read_bytes()).json()['key']
    assert distinct != key(a)
    assert page.request.get(base + '/api/reading-device/pdf/' + distinct).json()['partial_md5'] == (
        page.request.get(base + '/api/reading-device/pdf/' + key(a)).json()['partial_md5'])
    select(replacement)
    expect(page.locator('#status')).to_contain_text('路径已与另一版 PDF 交换过')
    expect(page.locator('#review')).to_be_hidden()
