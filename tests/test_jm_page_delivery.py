"""Read self-authored pages through the same endpoints as the mobile reader."""

import io
import json
from pathlib import Path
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
        assert page.headers["X-Reader-Image-Error"] == "stale-image-cache"
        from server.diag import _last_page_failure
        assert "HTTP 409，本地图片来自旧版" in _last_page_failure()
    rebuilt = client.post(base + "/rebuild-images")
    assert rebuilt.status_code == 200
    assert rebuilt.json["chapters"] == ([] if valid else [album + "/" + chapter])
    assert rebuilt.json["pending_pages"] == (0 if valid else 1)
    assert (directory / "0000.png").read_bytes() == data.getvalue()


def test_cold_single_album_download_and_budget_reuse_original(isolated_comic_library, monkeypatch):
    from engine.manga import reserve_budget
    from server import manga_api

    client, root = isolated_comic_library
    album = "21101"
    work = root / "downloads" / "jm" / album
    folder = work / album
    folder.mkdir(parents=True)
    image = io.BytesIO()
    Image.effect_noise((256, 256), 45).convert("RGB").save(image, "PNG")
    original = image.getvalue()
    page = folder / "0000.png"
    page.write_bytes(original)
    (folder / downloader.PROCESS_MARKER).write_text(json.dumps({"jm": {"version": 3}}))
    (work / "_info.json").write_text(json.dumps({"chapters": [{"id": album, "download_page_count": 1}]}))
    adapter = jm.Jm(state_dir=str(root / "new-process"))
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _: adapter)
    def offline(*args, **kwargs):
        pytest.fail("断网重读已下载单话时尝试重新取图")
    monkeypatch.setattr(downloader.ImageDownloader, "_download", offline)
    transfer = downloader.ImageDownloader(adapter, str(work), min_interval=0)
    data, cached_path = transfer.get("https://page.example.invalid/0.png", album, album, 0)
    assert data == original and Path(cached_path) == page
    assert reserve_budget.inspect(work, [album], adapter, comic_id=album)["complete"] == [album]
    actual = client.get(f"/api/manga/jm/{album}/chapter/{album}/img/0?catalog=local")
    assert actual.status_code == 200 and actual.data == original

@pytest.mark.parametrize("budget", [False, True], ids=["ordinary", "budget"])
@pytest.mark.parametrize("chapter,version", [("21101", 3), ("21102", 2)])
def test_fresh_download_sets_the_marker_the_offline_reader_expects(
        isolated_comic_library, monkeypatch, budget, chapter, version):
    from engine.manga import reserve_budget
    from server import manga_api

    client, root = isolated_comic_library
    album = "21101"
    work = root / "downloads" / "jm" / album
    folder = work / chapter
    adapter = jm.Jm(state_dir=str(root / "downloading"))
    monkeypatch.setattr(adapter, "image_url", lambda url: url)
    frame = Image.effect_noise((256,256), 45).convert("RGB")
    image = io.BytesIO()
    frame.save(image, "PNG")
    content = image.getvalue()
    url = "https://page.example.invalid/0.png"
    if budget:
        transfer = reserve_budget.MeteredPages(adapter, work, len(content) * 2, 0, 0)
    else:
        transfer = downloader.ImageDownloader(adapter, str(work), min_interval=0)
    monkeypatch.setattr(transfer, "_fetch_page", lambda *args: SimpleNamespace(
        content=content, status_code=200, headers={"Content-Type": "image/png"}))
    if budget:
        transfer.fetch_missing(url, chapter, folder, 0, lambda: False, comic_id=album)
    else:
        transfer.get(url, album, chapter, 0)
    marker = folder / downloader.PROCESS_MARKER
    assert json.loads(marker.read_text())["jm"]["version"] == version
    # Recreate the adapter as on application restart, without visiting the source's detail page.
    reopened = jm.Jm(state_dir=str(root / "reopened"))
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _: reopened)
    page = client.get(f"/api/manga/jm/{album}/chapter/{chapter}/img/0?catalog=local")
    assert page.status_code == 200 and page.data == content
    marker.unlink()
    downloader.mark_processed_for_dir(folder, reopened, chapter, album)
    assert json.loads(marker.read_text())["jm"]["version"] == version


def test_browser_proxy_retries_non_image_and_keeps_legacy_pages_separate(isolated_comic_library, monkeypatch):
    import hashlib
    from server import manga_api

    client, root = isolated_comic_library
    album = "21101"
    url = "https://page.example.invalid/0.png"
    adapter = jm.Jm(state_dir=str(root / "fresh"))
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda _: adapter)
    monkeypatch.setattr(manga_api, "_safe_target_url", lambda value, label: value)
    directory = root / "cache" / "jm" / album / album
    directory.mkdir(parents=True)
    old = b"old" * 1000
    tag = hashlib.md5(url.encode()).hexdigest()[:16]
    (directory / f"proxy_{tag}.webp").write_bytes(old)
    (directory / downloader.PROCESS_MARKER).write_text(json.dumps({"jm": {"version": 2}}))
    png = io.BytesIO()
    Image.effect_noise((256, 256), 45).save(png, "PNG")
    replies = iter([b"<html>unavailable</html>" * 40, png.getvalue()])
    monkeypatch.setattr(downloader, "fetch_image_checked", lambda *a, **kw: SimpleNamespace(
        status_code=200, content=next(replies)))
    path = f"/api/manga/jm/{album}/chapter/{album}/proxy"
    assert client.get(path, query_string={"u": url}).status_code == 502
    for _ in range(2):
        res = client.get(path, query_string={"u": url})
        assert res.status_code == 200 and res.mimetype == "image/png" and res.data == png.getvalue()
    assert (directory / f"proxy_{tag}.webp").read_bytes() == old
    assert json.loads((directory / downloader.PROCESS_MARKER).read_text())["jm"]["version"] == 2


def test_current_marker_does_not_make_a_truncated_page_readable(isolated_comic_library, monkeypatch):
    from server import manga_api
    client, root = isolated_comic_library
    album = "21101"
    work = root / "downloads" / "jm" / album
    chapter = work / album
    chapter.mkdir(parents=True)
    image = io.BytesIO()
    Image.effect_noise((256, 256), 30).convert("RGB").save(image, "JPEG")
    full = image.getvalue()
    truncated = full[:len(full) // 2]
    assert len(truncated) > 4096
    path = chapter / "0000.jpg"
    path.write_bytes(truncated)
    (chapter / downloader.PROCESS_MARKER).write_text('{"jm":{"version":3}}')
    adapter = jm.Jm(state_dir=str(root / "new-adapter"))
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _: adapter)
    local = f"/api/manga/jm/{album}/chapter/{album}/img/0?catalog=local"
    response = client.get(local)
    assert response.status_code == 422 and response.json["code"] == "UNREADABLE_LOCAL_PAGE"
    assert response.headers["X-Reader-Image-Error"] == "unreadable-local-page"
    from server.diag import _last_page_failure
    assert "HTTP 422，本地图片不完整或无法解码" in _last_page_failure()
    missing = client.get(f"/api/manga/jm/{album}/chapter/{album}/img/3?catalog=cached")
    assert missing.status_code == 404 and "第 4 页，HTTP 404，本地页面读取失败" in _last_page_failure()
    transfer = downloader.ImageDownloader(adapter, str(work), min_interval=0)
    monkeypatch.setattr(adapter, "image_url", lambda url: url)
    monkeypatch.setattr(transfer, "_fetch_page", lambda *args: SimpleNamespace(
        content=truncated, status_code=200, headers={"Content-Type": "image/jpeg"}))
    url = "https://page.example.invalid/0000.jpg"
    with pytest.raises(downloader.BadImageError):
        transfer.get(url, album, album, 0)
    assert path.read_bytes() == truncated
    monkeypatch.setattr(transfer, "_fetch_page", lambda *args: SimpleNamespace(
        content=full, status_code=200, headers={"Content-Type": "image/jpeg"}))
    assert transfer.get(url, album, album, 0)[0] == full
    assert client.get(local).data == full


@pytest.mark.parametrize("next_pages", [[], ["002.jpg"]])
def test_empty_chapter_manifest_is_rechecked_once_without_switching_chapters(monkeypatch, tmp_path, next_pages):
    from engine.manga import jm
    from engine.manga.base import MangaError
    adapter = jm.Jm(state_dir=str(tmp_path))
    adapter._servers = ["first.invalid", "second.invalid"]
    monkeypatch.setattr(adapter, "_schedule_domain_probe", lambda *_: None)
    calls = []
    def chapter(url):
        calls.append(url)
        return json.dumps({"id": 12, "images": [] if len(calls) == 1 else next_pages})
    monkeypatch.setattr(adapter, "_get", chapter)
    if next_pages:
        assert adapter.images("9", "12")[0].endswith("/12/002.jpg")
    else:
        with pytest.raises(MangaError, match="图片清单为空"):
            adapter.images("9", "12")
    assert calls == ["https://first.invalid/chapter?id=12", "https://second.invalid/chapter?id=12"]

def test_manifest_opens_while_slow_image_probe_is_running(tmp_path, monkeypatch):
    import threading
    from concurrent.futures import ThreadPoolExecutor
    adapter = jm.Jm(state_dir=str(tmp_path))
    started, release, ended = threading.Event(), threading.Event(), threading.Event()
    calls = []
    def slow_probe(url):
        calls.append(url)
        started.set()
        try:
            release.wait(5)
        finally:
            ended.set()
    monkeypatch.setattr(adapter, "_probe_domains_once", slow_probe)
    monkeypatch.setattr(adapter, "_get", lambda url: '{"images":["1.jpg","2.jpg"]}')
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            first = pool.submit(adapter.images, "21", "22")
            assert started.wait(2)
            assert len(first.result(timeout=1)) == 2
            assert len(adapter.images("21", "23")) == 2
            assert len(calls) == 1
        finally:
            release.set()
            assert ended.wait(2)


@pytest.mark.parametrize("mode", ["paged", "scroll"])
def test_reader_explains_rejected_online_image_address(reader_browser, isolated_comic_library, monkeypatch, mode):
    import re
    from playwright.sync_api import expect
    from engine.manga.base import ImageAddressRejected
    from server import manga_api
    from engine import config
    import os
    import subprocess
    import sys
    base, page = reader_browser
    api = "/api/manga/jm/910042"
    chapter = api + "/chapter/910042"
    page.route(re.compile(re.escape(api) + r"(?:\?.*)?$"), lambda route: route.fulfill(json={
        "source": "jm", "title": "海图", "chapters": [{"id": "910042", "name": "第1话"}]}))
    page.route("**/chapter/910042/urls*", lambda route: route.fulfill(json={
        "count": 1, "images": [{"url": chapter + "/img/0", "local": False}]}))
    monkeypatch.setattr(manga_api, "_work_read_adapter", lambda *_: object())
    monkeypatch.setattr(manga_api, "_IMG_FAIL_COOLDOWN", 1)
    def blocked(*args):
        raise ImageAddressRejected("private detail")
    monkeypatch.setattr(manga_api, "_serve_remote_image", blocked)
    prefs = json.dumps({"mode": mode, "prefetchPages": 0})
    page.add_init_script("localStorage.manga_reader_settings = " + json.dumps(prefs))
    page.goto(base + "/manga_reader?source=jm&cid=910042&chapter_id=910042&ch=0")
    expect(page.get_by_text("图片地址未通过公网校验", exact=False).first).to_be_visible(timeout=20000)
    expect(page.get_by_role("button", name="重试这一页").first).to_be_visible()
    # A fresh engine has an empty request ring, but can still export the page failure.
    report = subprocess.check_output(
        [sys.executable, "-c", "from server.diag import _last_page_failure; print(_last_page_failure())"],
        env={**os.environ, "WR_DATA_DIR": str(config.DATA_DIR)}, text=True,
    )
    assert "章节 910042，第 1 页，HTTP 502，图片地址未通过公网校验" in report
    assert "private detail" not in report
