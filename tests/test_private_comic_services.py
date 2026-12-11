"""Selected CBZ bytes through actual WsgiDAV and SeaweedFS, plus reader UI."""
from io import BytesIO
import json
import os
from types import SimpleNamespace

from PIL import Image
import pytest

from private_range_services import Services, Recorder
from test_book_transfer import libraries as libraries
from test_private_comic import sample


@pytest.fixture(scope="module")
def storage_services(tmp_path_factory):
    python, weed = (os.environ.get(n) for n in ("WR_PRIVATE_RANGE_PYTHON", "WR_PRIVATE_RANGE_WEED"))
    if not python or not weed:
        pytest.skip("Need isolated WsgiDAV/boto3 Python and actual SeaweedFS executable")
    service = Services(tmp_path_factory.mktemp("private-range-services"), python, weed)
    try:
        yield service.start()
    finally:
        service.close()


@pytest.fixture(params=["webdav", "s3"])
def private_reader(request, storage_services, libraries, monkeypatch, tmp_path):
    service, kind = storage_services, request.param
    client, use = libraries
    data = use("private-range")
    from server import state, manga_api
    directory = str(data / "manga/_state")
    monkeypatch.setattr(state, "MANGA_STATE_DIR", directory)
    monkeypatch.setattr(manga_api, "MANGA_STATE_DIR", directory)
    manager = manga_api._manga_dl.configure(cache_root=state.MANGA_CACHE_DIR, state_dir=directory,
        library_file=state.MANGA_LIBRARY_FILE, downloads_root=state.MANGA_DOWNLOADS_DIR)
    monkeypatch.setattr(state, "_manga_dl", manager)
    monkeypatch.setattr(manga_api, "_img_dl_cache", {})
    monkeypatch.setattr(manga_api, "_warm_reader_manifest", lambda *args, **kwargs: None)
    target, original = sample(SimpleNamespace(share=service.dav_root if kind == "webdav" else tmp_path))
    if kind == "s3":
        service.sdk("put", "本人书库/" + target.name, target)
    proxy = Recorder(service.dav if kind == "webdav" else service.s3)
    try:
        settings = dict(kind=kind, name="海岸文件库", url=f"http://127.0.0.1:{proxy.server_port}",
                        username="fixture", password="local-only")
        if kind == "s3":
            settings.update(bucket="reader-books", prefix="本人书库/", region="us-east-1",
                            username="QA065READER", password="sample-only-read-065")
        saved = client.post("/api/private-files", json=settings)
        assert saved.status_code == 201, saved.json
        base = "/api/private-files/" + saved.json["id"]
        rows = client.post(base + "/browse", json={"path": []}).json["items"]
        file = next(r for r in rows if r["name"] == target.name)
        proxy.calls.clear()
        reply = client.post(base + "/read", json=dict(path=[target.name], size=file["size"], etag=file["etag"]))
        assert reply.status_code == 200, reply.json
        yield client, data, base, reply.json, target, original, proxy, kind, service
    finally:
        (tmp_path / f"{kind}-requests.json").write_text(json.dumps(proxy.calls, indent=2))
        proxy.close()


def test_real_service_index_page_version_and_existing_offline_cache(private_reader):
    client, data, base, book, target, original, proxy, kind, service = private_reader
    assert proxy.calls and all(r["status"] == 206 for r in proxy.calls)
    assert sum(r["bytes"] for r in proxy.calls) < 4096
    assert all(r["range"] and r["etag"] for r in proxy.calls)
    if kind == "s3":
        assert all(r["signed_range"] for r in proxy.calls)
    chapter = book["chapters"][0]["id"]
    image = f'/api/manga/private_cbz/{book["id"]}/chapter/{chapter}/img/'
    proxy.calls.clear()
    result = client.get(image + "1")
    assert result.status_code == 200 and result.data == original, result.status_code
    assert Image.open(BytesIO(result.data)).size == (128, 128)
    assert sum(r["bytes"] for r in proxy.calls) < len(original) + 8192
    assert all(r["status"] == 206 for r in proxy.calls)
    assert not list(data.rglob("*.cbz"))
    with target.open("ab") as file:
        file.write(b"changed revision")
    if kind == "s3":
        service.sdk("put", "本人书库/" + target.name, target)
    missing = client.get(image + "0")
    assert missing.status_code == 409, missing.json
    assert client.get(image + "1").data == original
    assert client.delete(base).status_code == 200
    assert client.get(image + "1").data == original
    assert client.get(image + "0").status_code == 404


@pytest.mark.parametrize("width", [360, 1180])
def test_real_service_chrome_normal_reader_and_origin_off_resume(private_reader, reader_browser, width, tmp_path):
    from playwright.sync_api import expect
    client, data, location, book, target, original, proxy, kind, service = private_reader
    base, page = reader_browser
    page.set_viewport_size(dict(width=width, height=820))
    page.add_init_script('localStorage.manga_reader_settings = \'{"mode":"paged","prefetchPages":0}\'')
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
    page.goto(base + "/private-files?kind=" + kind)
    page.get_by_role("button", name="海岸文件库", exact=True).click()
    page.get_by_role("button", name="逐页阅读 · " + target.name).click()
    page.locator('[data-chapter-id="' + book["chapters"][0]["id"] + '"]').click()
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth===128")
    page.keyboard.press("ArrowRight")
    page.wait_for_function("document.querySelector('#manga-page-1')?.naturalWidth===128 && !document.querySelector('#manga-page-0')")
    page.wait_for_function("async url => (await (await fetch(url)).json()).history.some(r=>r.page===2)",
                           arg="/api/manga/history?source=private_cbz&comic_id=" + book["id"])
    proxy.shutdown(); proxy.server_close()  # no path to the origin; keep the private book record
    page.goto(base + "/manga_detail?source=private_cbz&id=" + book["id"])
    page.locator("#continue-btn").click()
    page.wait_for_function("document.querySelector('#manga-page-1')?.naturalWidth===128 && !document.querySelector('#manga-page-0')")
    assert not errors and page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not list(data.rglob("*.cbz"))
    page.screenshot(path=tmp_path / f"private-{kind}-offline-{width}.png")
