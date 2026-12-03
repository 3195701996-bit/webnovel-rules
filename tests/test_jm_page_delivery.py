"""Read self-authored pages through the same endpoints as the mobile reader."""

import io
import json
import time
from types import SimpleNamespace
from urllib.parse import urlsplit

from unittest.mock import Mock

import pytest
from PIL import Image

from engine.manga import downloader, jm


@pytest.mark.parametrize("all_offline", [False, True], ids=["third-node-available", "first-node-recovers"])
def test_page_recovers_through_reader_and_survives_restart(isolated_comic_library, monkeypatch, all_offline):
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
    now = [time.time()]
    clock = Mock(wraps=time)
    clock.time.side_effect = lambda: now[0]
    monkeypatch.setattr(jm, 'time', clock)
    monkeypatch.setattr(manga_api, 'time', clock)
    monkeypatch.setattr(manga_api, '_img_fail_ts', {})
    available = None if all_offline else third

    def transport(url, headers, **kwargs):
        attempts.append(urlsplit(url).hostname)
        if available is None or not url.startswith(available + '/'):
            raise TimeoutError('fixture image server timed out')
        return SimpleNamespace(status_code=200, headers={'Content-Type': 'image/png'}, content=data.getvalue())

    monkeypatch.setattr(downloader, 'fetch_image_checked', transport)
    base = '/api/manga/jm/' + album
    detail = client.get(base)
    assert detail.status_code == 200 and chapter in detail.get_data(as_text=True)
    path = base + '/chapter/' + chapter
    pages = client.get(path + '/urls?prefetch=0')
    assert pages.status_code == 200 and pages.json['count'] == 2, pages.json
    expected = [urlsplit(url).hostname for url in (first, second, third)]
    if all_offline:
        failed = client.get(path + '/img/0')
        assert failed.status_code >= 500 and int(failed.headers['Retry-After']) > 0
        assert attempts == expected
        available = first
        early = client.get(path + '/img/0')
        assert early.status_code == 503 and attempts == expected
        now[0] += int(failed.headers['Retry-After']) + 1
        expected += [urlsplit(third).hostname, urlsplit(first).hostname]
    image = client.get(path + '/img/0')
    assert image.status_code == 200, (image.json, attempts)
    assert image.data == data.getvalue()
    assert attempts == expected
    assert client.get(path + '/img/0').data == image.data
    assert attempts == expected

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
    assert attempts == [*expected, urlsplit(available).hostname]

    # A stale client page number is not a failed image transfer.
    for _ in range(2):
        missing = client.get(path + '/img/2')
        assert missing.status_code == 404 and 'Retry-After' not in missing.headers
    assert len(attempts) == len(expected) + 1


@pytest.mark.parametrize("chapter,version,valid", [
    ("21101", 3, True), ("21101", 2, False), ("21102", 2, True),
])
def test_jm_local_page_and_rebuild_agree_with_download_version(isolated_comic_library, monkeypatch, chapter, version, valid):
    from server import manga_api

    client, root = isolated_comic_library
    album = "21101"
    source = jm.Jm(state_dir=str(root / "adapter"))
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _: source)
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda _: source)
    monkeypatch.setattr(source, "_get", lambda *a, **kw: pytest.fail("local reading contacted the source"))
    directory = root / "downloads" / "jm" / album / chapter
    directory.mkdir(parents=True)
    data = io.BytesIO()
    Image.linear_gradient("L").resize((640, 800)).save(data, "PNG")
    (directory / "0000.png").write_bytes(data.getvalue())
    (directory / downloader.PROCESS_MARKER).write_text(json.dumps({"jm": {"version": version}}))
    base = "/api/manga/jm/" + album
    path = base + "/chapter/" + chapter
    page = client.get(path + "/img/0?catalog=local")
    if valid:
        assert page.status_code == 200 and page.data == data.getvalue()
        pages = client.get(path + "/urls?prefetch=0")
        assert pages.status_code == 200 and pages.json["count"] == 1
        assert not pages.json.get("stale_processing") and pages.json["images"][0]["local"]
    else:
        assert page.status_code == 409 and page.json["code"] == "STALE_IMAGE_CACHE"
    rebuilt = client.post(base + "/rebuild-images")
    assert rebuilt.status_code == 200
    assert rebuilt.json["chapters"] == ([] if valid else [album + "/" + chapter])
    assert (directory / "0000.png").exists() == valid
