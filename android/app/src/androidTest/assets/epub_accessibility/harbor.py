"""Self-authored chart and ornament used by both clients and the external EPUB checker."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path

from PIL import Image, ImageDraw
from engine.app_utils import cache_key_of


def seed(directory):
    directory = Path(directory)
    assets = directory / 'assets'
    assets.mkdir(parents=True, exist_ok=False)
    chapters = []
    cases = [
        ('港口水位', '', False, '须核对潮位图的文字说明。'),
        ('岸线记录', '水位从二米升至五米', False, '水尺读数沿岸线逐段升高。'),
        ('附记', '', True, '以下分隔纹样仅作装饰。'),
    ]
    for index, (title, alt, decorative, text) in enumerate(cases, 1):
        image = Image.new('RGB', (200, 80), 'white')
        draw = ImageDraw.Draw(image)
        if decorative:
            draw.line((20, 40, 180, 40), fill='gray', width=2)
        else:
            draw.line([(14, 65), (70, 50), (120, 45), (180, 8)], fill='blue', width=3)
        with BytesIO() as buffer:
            image.save(buffer, format='PNG')
            raw = buffer.getvalue()
        name = sha256(raw).hexdigest() + '.png'
        (assets / name).write_bytes(raw)
        url = f'urn:harbor:inspection:{index}'
        (directory / (cache_key_of(url) + '.cache')).write_text(f'{title}\n\n{text}\n〔插图〕', encoding='utf-8')
        chapters.append({'name': title, 'url': url, 'images': {'〔插图〕': {
            'file': name, 'alt': alt, 'decorative': decorative}}})
    state = {'book': {'name': '港口测绘手记', 'author': '测绘组', 'language': 'zh'},
             'chapters': chapters, 'completed': [entry['url'] for entry in chapters]}
    (directory / '_state.json').write_text(json.dumps(state, ensure_ascii=False), encoding='utf-8')
    return state
