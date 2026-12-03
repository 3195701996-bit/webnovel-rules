"""Translate the same original drawings as the Android reader through the real OCR and model."""
import base64
from io import BytesIO
import os
from pathlib import Path
import subprocess

import pytest
from PIL import Image, ImageChops, ImageOps
from playwright.sync_api import expect

from test_manga_dialogue_web import open_dialog
from test_manga_guided_web import edge, open_comic as open_comic

ART = Path(__file__).parents[1] / 'android/app/src/androidTest/assets/translation031'
# Measured on the drawings, independent of the OCR response and its computed boxes.
HORIZONTAL = [(75, 125, 315, 190), (323, 375, 615, 444)]
VERTICAL = [(515, 52, 590, 266), (164, 269, 243, 489)]


def pixels(png):
    return Image.open(BytesIO(png)).convert('RGB')


def check_regions(before, after, boxes):
    width, height = before.size
    delta = ImageChops.difference(before, after)
    counts = []
    for x, y, r, b in boxes:
        box = (int(x*width/800), int(y*height/720), round(r*width/800), round(b*height/720))
        counts.append(sum(any(rgb) for rgb in delta.crop(box).getdata()))
        delta.paste((0, 0, 0), box)
    assert min(counts) > 120, counts
    assert delta.getbbox() is None, delta.getbbox()
    return counts


def read_painted_words(image, art):
    # Read the *rendered glyphs*, independently from the displayed transcript.
    regions = VERTICAL if art == 'vertical' else HORIZONTAL
    language = 'chi_sim' if art == 'harbour' else 'eng'
    words = []
    for box in regions:
        scale = (image.width / 800, image.height / 720) * 2
        crop = image.crop(tuple(round(v*s) for v, s in zip(box, scale))).convert('L')
        if art == 'vertical':
            crop = crop.transpose(Image.Transpose.ROTATE_90)
        ink = crop.point(lambda v: 255 if v < 80 else 0).getbbox()
        assert ink is not None
        crop = crop.crop(ink)
        crop = ImageOps.expand(crop.resize((crop.width*2, crop.height*2), Image.Resampling.LANCZOS), 20, fill=255)
        buf = BytesIO()
        crop.save(buf, 'PNG')
        result = subprocess.run(['tesseract', 'stdin', 'stdout', '-l', language, '--psm', '13' if language == 'chi_sim' else '7'],
                                input=buf.getvalue(), capture_output=True, check=True)
        words.append(result.stdout.decode().strip().lower().replace(' ', ''))
    return words


def check_painted_words(image, art):
    expected = {'harbour': ['蓝河', '红色火车'], 'garden': ['arbresverts', 'lunejaune'],
                'vertical': ['themoonrises', 'openthewindow']}
    found = read_painted_words(image, art)
    assert all(word in text for word, text in zip(expected[art], found)), (art, found)
    return found


@pytest.fixture
def installed(tmp_path, monkeypatch):
    from server import state
    path = os.environ.get('WR_TRANSLATION_MODEL_DIR')
    if not path:
        pytest.skip('requires the #054 verified local models')
    monkeypatch.setattr(state, 'DATA_DIR', str(tmp_path))
    (tmp_path / 'translation-models').mkdir()
    for asset in Path(path).iterdir():
        (tmp_path / 'translation-models' / asset.name).hardlink_to(asset)


def test_local_bubbles_pixels_and_page_ownership(open_comic, tmp_path, installed):
    files = {p.stem: p.read_bytes() for p in ART.glob('*.png')}

    def verify(page, art, number, lang, target, originals, expected):
        raw = files[art]
        url = page.locator(f'#manga-page-{number-1}').evaluate('img=>img.currentSrc')
        dlg = open_dialog(page)
        dlg.get_by_label('识别语言').select_option(lang)
        expect(dlg.locator('[data-position]')).to_contain_text('1 / 2', timeout=25000)
        dlg.get_by_role('button', name='画内翻译').click()
        frame = page.frame_locator('#manga-dialogue iframe')
        expect(frame.locator('#page')).to_have_text(f'原第 {number} 页')
        frame.locator('#target').select_option(target)
        canvas = frame.locator('canvas')
        def capture(label):
            data = canvas.evaluate("c=>c.toDataURL('image/png').split(',')[1]")
            display = canvas.screenshot(path=tmp_path / f'{art}-{label}.png')
            return pixels(base64.b64decode(data)), pixels(display)
        original, screen = capture('before')
        assert ImageChops.difference(original, pixels(raw)).getbbox() is None
        toggle = frame.locator('#toggle')
        toggle.click()
        expect(frame.get_by_role('status')).to_have_text('本页已显示 2 处译文', timeout=60000)
        result = frame.locator('ol li').all_text_contents()
        assert len(result) == 2
        for row, source, word in zip(result, originals, expected):
            assert row.startswith(source + ' · ') and word in row.split(' · ')[1].lower(), result
        changed, painted = capture('on')
        check_painted_words(painted, art)
        regions = VERTICAL if lang == 'zh-vert' else HORIZONTAL
        print(art, result, check_regions(original, changed, regions), check_regions(screen, painted, regions))
        # Once translated, toggling must work even with the local HTTP connection cut.
        page.context.set_offline(True)
        try:
            toggle.click()
            restored, restored_screen = capture('off')
            assert not ImageChops.difference(original, restored).getbbox()
            assert not ImageChops.difference(screen, restored_screen).getbbox()
            toggle.click()
            assert not ImageChops.difference(changed, capture('again')[0]).getbbox()
        finally:
            page.context.set_offline(False)
        dlg.get_by_role('button', name='返回对白').click()
        dlg.get_by_role('button', name='返回原页').click()
        assert page.evaluate('readerProgressState().current') == number
        assert page.request.get(url).body() == raw

    page, _ = open_comic('paged', 920, [files['harbour'], files['garden']])
    first_book = page.url
    verify(page, 'harbour', 1, 'en', 'zh', ['Blue river', 'Red train'], ['河', '车'])
    edge(page, 'right')
    page.wait_for_function("_pageIdx===1 && document.querySelector('#manga-page-1')?.naturalWidth")
    verify(page, 'garden', 2, 'en', 'fr', ['Green tree', 'Yellow moon'], ['arbre', 'lune'])
    page, _ = open_comic('paged', 920, [files['vertical']])
    assert page.url != first_book
    verify(page, 'vertical', 1, 'zh-vert', 'en', ['月亮升起', '打开窗户'], ['moon', 'window'])



def test_cancel_pending_language_change(open_comic, installed):
    page, _ = open_comic('paged', 800, [(ART / 'harbour.png').read_bytes()])
    dlg = open_dialog(page)
    dlg.get_by_role('button', name='画内翻译').click()
    frame = page.frame_locator('#manga-dialogue iframe')
    held = []
    page.route('**/translation-models/enzh/model', lambda route: held.append(route))
    with page.expect_request('**/translation-models/enzh/model'):
        frame.locator('#toggle').click()
    frame.locator('#target').select_option('fr')
    expect(frame.locator('#toggle')).to_have_attribute('aria-pressed', 'false')
    frame.locator('#toggle').click()
    expect(frame.get_by_role('status')).to_have_text('本页已显示 2 处译文', timeout=60000)
    held[0].abort()
    assert 'rivière' in frame.locator('ol li').first.text_content().lower()
    assert frame.locator('#target').input_value() == 'fr'


def test_missing_model_stays_on_original(open_comic, tmp_path, monkeypatch):
    from server import state
    monkeypatch.setattr(state, 'DATA_DIR', str(tmp_path))
    page, requests = open_comic('paged', 800, [(ART / 'harbour.png').read_bytes()])
    dlg = open_dialog(page)
    dlg.get_by_role('button', name='画内翻译').click()
    frame = page.frame_locator('#manga-dialogue iframe')
    toggle = frame.locator('#toggle')
    expect(toggle).to_contain_text('下载语言包')
    original = frame.locator('canvas').evaluate('c=>c.toDataURL()')
    assert not any(r.url.endswith('/install') for r in requests)
    page.route('**/translation-models/enzh/install',
               lambda r: r.fulfill(status=503, json={'error':'语言包下载失败'}))
    toggle.click()
    expect(frame.get_by_role('status')).to_have_text('语言包下载失败')
    expect(toggle).to_have_attribute('aria-pressed', 'false')
    assert frame.locator('canvas').evaluate('c=>c.toDataURL()') == original
    assert not (tmp_path / 'translation-models').exists()



@pytest.mark.skipif(not os.environ.get('WR_MANGA_TRANSLATION_DEVICE_SHOTS'),
                    reason='requires the screenshots from MangaTranslationDeviceTest')
def test_read_device_screenshot_balloons():
    directory = Path(os.environ['WR_MANGA_TRANSLATION_DEVICE_SHOTS'])
    for art in ('harbour', 'garden', 'vertical'):
        shot = pixels((directory / f'031-{art}-on.png').read_bytes())
        print('Android screenshot', art, check_painted_words(shot, art))
