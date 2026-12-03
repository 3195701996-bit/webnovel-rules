"""Read self-authored pages through the same endpoints as the mobile reader."""

import io
import json
from types import SimpleNamespace
from urllib.parse import urlsplit

from PIL import Image

from engine.manga import downloader, jm


def test_detail_and_page_list_available_when_first_two_image_hosts_time_out(isolated_comic_library, monkeypatch):
    from server import manga_api, state

    client, root = isolated_comic_library
    first, second, third = [f'https://{name}.example.invalid' for name in ('first', 'second', 'third')]
    adapter = jm.Jm(state_dir=str(root / 'adapter'))
    adapter._img_domain = first
    # This adapter already finished its first-use probe on a previous work.
    adapter._domain_probed = True
    monkeypatch.setattr(jm, '_hosts_cache', {'ts': 0, 'hosts': [first, second, third]})
    monkeypatch.setattr(manga_api, '_manga_adapter', lambda source: adapter)
    monkeypatch.setattr(manga_api, '_manga_read_adapter', lambda source: adapter)
    monkeypatch.setattr(manga_api, '_img_dl_cache', {})
    monkeypatch.setattr(state, '_CHAPTER_IMAGES_CACHE', {})
    monkeypatch.setattr(downloader, '_wait_image_retry', lambda *args: None)
    album, chapter = '11037', '11038'

    def metadata(url, **kwargs):
        if url.endswith('/album?id=' + album):
            return json.dumps({'name': '港口信号', 'series': [{'id': chapter, 'name': '灯光', 'sort': 1}]})
        assert url.endswith('/chapter?id=' + chapter), url
        return json.dumps({'images': ['001.png', '002.png']})

    monkeypatch.setattr(adapter, '_get', metadata)
    data = io.BytesIO()
    Image.linear_gradient('L').resize((640, 800)).save(data, 'PNG')
    attempts = []

    def transport(url, headers, **kwargs):
        attempts.append(urlsplit(url).hostname)
        if not url.startswith(third + '/'):
            raise TimeoutError('fixture image server timed out')
        return SimpleNamespace(status_code=200, headers={'Content-Type': 'image/png'}, content=data.getvalue())

    monkeypatch.setattr(downloader, 'fetch_image_checked', transport)
    base = '/api/manga/jm/' + album
    detail = client.get(base)
    assert detail.status_code == 200 and chapter in detail.get_data(as_text=True)
    path = base + '/chapter/' + chapter
    pages = client.get(path + '/urls?prefetch=0')
    assert pages.status_code == 200 and pages.json['count'] == 2, pages.json
    image = client.get(path + '/img/0')
    assert image.status_code == 200, (image.json, attempts)
    assert image.data == data.getvalue()
    assert attempts == [urlsplit(url).hostname for url in (first, second, third)]
    assert client.get(path + '/img/0').data == image.data
    assert len(attempts) == 3

    # Simulate a cold reader using the persisted manifest, which still names the first host.
    adapter = jm.Jm(state_dir=str(root / 'adapter'))
    monkeypatch.setattr(jm, '_hosts_cache', {'ts': 0, 'hosts': []})
    monkeypatch.setattr(manga_api, '_img_dl_cache', {})
    monkeypatch.setattr(state, '_CHAPTER_IMAGES_CACHE', {})
    def unexpected_request(url, **kwargs):
        raise AssertionError(f'cold reader refetched its cached manifest: {url}')
    monkeypatch.setattr(adapter, '_get', unexpected_request)
    second_page = client.get(path + '/img/1')
    assert second_page.status_code == 200 and second_page.data == image.data
    assert len(attempts) == 4 and attempts[-1] == urlsplit(third).hostname

    # A stale client page number is not a failed image transfer.
    for _ in range(2):
        missing = client.get(path + '/img/2')
        assert missing.status_code == 404 and 'Retry-After' not in missing.headers
    assert len(attempts) == 4
