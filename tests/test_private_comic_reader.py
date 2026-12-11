"""Personal CBZ pages use the existing reader cache, manifest and history APIs."""
from io import BytesIO

from PIL import Image
import pytest

from engine.manga.manager import get_adapter, list_adapters
from test_book_transfer import libraries as libraries
from test_private_smb import server as server
from test_private_smb_integration import connect
from test_private_comic import sample


@pytest.fixture
def reader(libraries, monkeypatch, server):
    from server import state, manga_api
    from engine.manga import downloader
    client, use = libraries
    data = use("private-reader")
    directory = str(data / "manga/_state")
    monkeypatch.setattr(state, "MANGA_STATE_DIR", directory)
    monkeypatch.setattr(manga_api, "MANGA_STATE_DIR", directory)
    manager = manga_api._manga_dl.configure(cache_root=state.MANGA_CACHE_DIR, state_dir=directory,
        library_file=state.MANGA_LIBRARY_FILE, downloads_root=state.MANGA_DOWNLOADS_DIR)
    monkeypatch.setattr(state, "_manga_dl", manager)
    monkeypatch.setattr(manga_api, "_img_dl_cache", {})
    monkeypatch.setattr(manga_api, "_warm_reader_manifest", lambda *a, **kw: None)
    def public(*args, **kwargs):
        pytest.fail("personal CBZ reached the public HTTP image transport")
    monkeypatch.setattr(downloader, "fetch_image_checked", public)
    target, selected = sample(server)
    base = connect(client, server)
    file, = client.post(base + "/browse", json={"path": []}).json["items"]
    reply = client.post(base + "/read", json={"path": [target.name], "etag": file["etag"], "size": file["size"]})
    assert reply.status_code == 200, reply.json
    return client, data, base, reply.json, target, selected


def chapter_path(book):
    chapter = next(r for r in book["chapters"] if r["name"] == "第02卷")
    return f'/api/manga/private_cbz/{book["id"]}/chapter/{chapter["id"]}'


def test_index_only_and_cached_page_survives_origin_stop_and_connection_removal(reader, server):
    from engine import private_file_store
    client, data, base, book, target, original = reader
    assert "private_cbz" not in {r["key"] for r in list_adapters()}
    assert not list(data.rglob("*.cbz")) and not list(data.rglob("*.part"))
    assert not list((data / "manga/_cache").rglob("*.webp"))
    endpoint = "/api/manga/private_cbz/" + book["id"]
    detail = client.get(endpoint)
    assert detail.status_code == 200, detail.json
    assert detail.cache_control.private and detail.cache_control.no_store
    assert [r["name"] for r in detail.json["volumes"]] == ["第02卷"]
    assert [r["name"] for r in detail.json["chapters"]] == ["第01话"]
    chapter = chapter_path(book)
    urls = client.get(chapter + "/urls")
    assert urls.status_code == 200 and urls.json["count"] == 2, urls.json
    assert all(r["url"].startswith(chapter + "/img/") for r in urls.json["images"])
    response = client.get(chapter + "/img/1")
    assert response.status_code == 200, response.get_data(as_text=True) if response.mimetype == "application/json" else response.status_code
    assert response.data == original
    assert Image.open(BytesIO(response.data)).size == (128, 128)
    server.close()
    assert client.delete(base).json["ok"]
    # A new adapter reads the on-device catalog without needing credentials.
    adapter = get_adapter("private_cbz", str(data / "manga/_state"))
    assert len(adapter.images(book["id"], book["chapters"][0]["id"])) == 2
    assert client.get(chapter + "/urls").status_code == 200
    assert client.get(chapter + "/img/1").data == original
    missing = client.get(chapter + "/img/0")
    assert missing.status_code == 404, missing.json
    assert "位置已移除" in missing.json["error"]
    assert client.get(chapter + "/img/1").data == original
    assert private_file_store.comic(data, book["id"])["catalog"]["title"] == book["title"]


def test_source_version_changes_do_not_replace_a_cached_page(reader, server):
    client, data, base, book, target, original = reader
    chapter = chapter_path(book)
    assert client.get(chapter + "/img/1").data == original
    with target.open("ab") as output:
        output.write(b"revised")
    missing = client.get(chapter + "/img/0")
    assert missing.status_code == 409, missing.json
    assert client.get(chapter + "/img/1").data == original
    file, = client.post(base + "/browse", json={"path": []}).json["items"]
    changed = client.post(base + "/read", json={"path": [target.name], "etag": file["etag"], "size": file["size"]})
    assert changed.status_code == 200 and changed.json["id"] != book["id"]


def test_private_book_routes_require_owner_and_never_expose_connection_credentials(reader):
    client, data, base, book, target, original = reader
    for route in ("/api/manga/private_cbz/" + book["id"], chapter_path(book) + "/urls", chapter_path(book) + "/img/0"):
        assert client.get(route, environ_base={"REMOTE_ADDR": "203.0.113.28"}).status_code == 403
    assert client.post("/api/manga/history", json={"source": "private_cbz", "comic_id": book["id"]},
                       environ_base={"REMOTE_ADDR": "203.0.113.28"}).status_code == 403
    assert b"password" not in client.get("/api/manga/private_cbz/" + book["id"]).data
    assert not list(data.rglob("original.cbz"))


def test_explicit_selected_volume_download_remains_strictly_local(reader, server):
    import time
    from server import state
    client, data, base, book, target, original = reader
    chapter = next(r for r in book["chapters"] if r["name"] == "第02卷")
    endpoint = "/api/manga/private_cbz/" + book["id"]
    reply = client.post(endpoint + "/download", json={"chapters": [chapter["id"]]})
    assert reply.status_code == 200 and reply.json["ok"], reply.json
    deadline = time.monotonic() + 15
    status = {}
    while time.monotonic() < deadline:
        status = state._manga_dl.status("private_cbz:" + book["id"])
        if status.get("status") in ("done", "error"):
            break
        time.sleep(.05)
    assert status.get("status") == "done", status
    server.close()
    detail = client.get(endpoint + "?catalog=local")
    assert detail.status_code == 200 and not detail.json["chapters"], detail.json
    assert [r["id"] for r in detail.json["volumes"]] == [chapter["id"]]
    assert client.get(chapter_path(book) + "/img/1?catalog=local").data == original
    assert not list(data.rglob("original.cbz"))


def test_stalled_private_page_cancel_releases_socket_and_can_retry(server, libraries, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import os
    import random
    import signal
    from threading import Event
    from zipfile import ZipFile
    from smbprotocol.open import Open
    from engine.manga.downloader import ImageDownloader, ImageRequestCancelled
    client, use = libraries
    data = use("private-cancel")
    image = Image.frombytes("RGB", (1024, 1024), random.Random(42).randbytes(1024 * 1024 * 3))
    buffer = BytesIO(); image.save(buffer, "PNG"); original = buffer.getvalue()
    with ZipFile(server.share / "large.cbz", "w") as archive:
        archive.writestr("01.png", original)
    base = connect(client, server)
    file, = client.post(base + "/browse", json={"path": []}).json["items"]
    reply = client.post(base + "/read", json={"path": ["large.cbz"], "etag": file["etag"], "size": file["size"]})
    assert reply.status_code == 200
    book = reply.json
    adapter = get_adapter("private_cbz", str(data / "manga/_state"))
    directory = data / "read-cache"
    downloader = ImageDownloader(adapter, str(directory), min_interval=0)
    prefix, cancelled = Event(), Event()
    native_read = Open.read
    def stall(self, offset, length, *args, **kwargs):
        received = native_read(self, offset, length, *args, **kwargs)
        if length == 64 << 10 and not prefix.is_set():
            os.killpg(server.process.pid, signal.SIGSTOP)
            prefix.set()
        return received
    monkeypatch.setattr(Open, "read", stall)
    chapter = book["chapters"][0]["id"]
    pool = ThreadPoolExecutor(1)
    try:
        future = pool.submit(downloader.get, adapter.images(book["id"], chapter)[0], book["id"], chapter, 0,
                             cancel_check=cancelled.is_set)
        assert prefix.wait(5)
        cancelled.set()
        with pytest.raises(ImageRequestCancelled):
            future.result(timeout=3)
        assert not list(directory.rglob("0000.*"))
    finally:
        os.killpg(server.process.pid, signal.SIGCONT)
        pool.shutdown(wait=True)
    assert downloader.get(adapter.images(book["id"], chapter)[0], book["id"], chapter, 0)[0] == original


@pytest.mark.parametrize("width", [360, 1180])
def test_chrome_directory_to_existing_reader_then_cached_resume(reader, server, reader_browser, width, tmp_path):
    # Browser plugin not available; use the repository's real Chrome fixture.
    from playwright.sync_api import expect
    client, data, location, book, target, original = reader
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 820})
    page.add_init_script('localStorage.manga_reader_settings = \'{"mode":"paged","prefetchPages":0}\'')
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.goto(base + "/private-files?kind=smb")
    expect(page).to_have_title("局域网书库 · SMB")
    page.get_by_role("button", name="海岸共享", exact=True).click()
    expect(page.get_by_role("button", name="逐页阅读 · " + target.name)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path / f"private-directory-{width}.png")
    page.get_by_role("button", name="逐页阅读 · " + target.name).click()
    selected = page.locator('[data-chapter-id="' + book["chapters"][0]["id"] + '"]')
    expect(selected).to_contain_text("第02卷")
    assert not list((data / "manga/_cache").rglob("*.webp"))
    selected.click()
    expect(page).to_have_title(book["title"] + " · 漫画阅读")
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth===128")
    # Keep the user's existing reader controls and its exact saved page position.
    page.keyboard.press("ArrowRight")
    page.wait_for_function("document.querySelector('#manga-page-1')?.naturalWidth===128 && !document.querySelector('#manga-page-0')")
    page.wait_for_function("async path => (await (await fetch(path)).json()).history.some(r=>r.page===2)",
                           arg="/api/manga/history?source=private_cbz&comic_id=" + book["id"])
    cached = list((data / "manga/_cache/private_cbz" / book["id"]).rglob("0001.*"))
    assert any(p.read_bytes() == original for p in cached)
    server.close()
    page.screenshot(path=tmp_path / f"private-page-{width}.png")
    # The chapter click intentionally includes pg=1. Reopening that exact URL
    # must honor it; resume via the real continue action instead.
    page.goto(base + "/manga_detail?source=private_cbz&id=" + book["id"])
    page.locator("#continue-btn").click()
    page.wait_for_function("document.querySelector('#manga-page-1')?.naturalWidth===128 && !document.querySelector('#manga-page-0')")
    assert not errors
    page.screenshot(path=tmp_path / f"private-reopen-{width}.png")
