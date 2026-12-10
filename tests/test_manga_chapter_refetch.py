from collections import OrderedDict
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from time import monotonic, sleep

import pytest

from server import manga_api, manga_chapter_refetch, state

ROOT = Path(__file__).resolve().parents[1]
spec = spec_from_file_location("refetch_sample", ROOT / "android/app/src/androidTest/assets/chapter_refetch/survey.py")
sample = module_from_spec(spec)
spec.loader.exec_module(sample)
PATH = "/api/manga/jm/12175/chapter/12175/refetch"


@pytest.fixture
def client():
    from app import app
    return app.test_client()


@pytest.fixture
def book(tmp_path, monkeypatch):
    for module in (state, manga_api):
        for name in ("MANGA_DOWNLOADS_DIR", "MANGA_STATE_DIR", "MANGA_CACHE_DIR"):
            path = tmp_path / name
            path.mkdir(exist_ok=True)
            monkeypatch.setattr(module, name, str(path))
    monkeypatch.setattr(manga_chapter_refetch, "_jobs", OrderedDict())
    fixture = sample.Sample("fail")
    fixture.seed()
    try:
        yield fixture
    finally:
        fixture.close()


def result(client, job):
    end = monotonic() + 25
    while monotonic() < end:
        row = client.get(PATH, query_string={"job": job}).get_json()
        if row["state"] != "running":
            return row
        sleep(.05)
    pytest.fail("chapter replacement did not finish")


def start(client):
    r = client.post(PATH, json={"confirmed": True})
    assert r.status_code == 202, r.data
    return r.get_json()["job"]


def test_reject_before_source_and_require_confirmation(client, book):
    assert client.get(PATH).status_code == 409
    for body in ({}, {"confirmed": False}, {"confirmed": 1}):
        assert client.post(PATH, json=body).status_code == 400
    assert client.post(PATH.replace("/jm/", "/local_cbz/"), json={"confirmed": True}).status_code == 404
    assert client.post(PATH, json={"confirmed": True}, headers={"X-Device-Net": "offline_confirmed"}).status_code == 503
    assert book.original() and book.hits == []


def test_network_failure_then_atomic_retry_and_offline_urls(client, book):
    job = start(client)
    assert result(client, job)["state"] == "failed"
    assert book.original()
    assert "/0.png" in book.hits and "/1.png" in book.hits and "/2.png" not in book.hits
    book.mode = "hold"
    retry = start(client)
    try:
        assert book.holding.wait(15)
        assert start(client) == retry
        assert book.original()
    finally:
        book.release.set()
    assert result(client, retry)["pages"] == 3
    book.mode = "offline"
    upstream = book.hits[:]
    pages = client.get(PATH.replace("/refetch", "/urls?catalog=local")).get_json()
    assert len(pages["images"]) == 3 and not pages.get("stale_processing")
    for i, item in enumerate(pages["images"]):
        assert "catalog=local" in item["url"] and "repair=" in item["url"]
        resp = client.get(item["url"])
        assert resp.status_code == 200 and resp.data == book.cards[i]
    assert book.hits == upstream


def test_incomplete_manifest_keeps_every_old_page(client, book, monkeypatch):
    monkeypatch.setattr(state._manga_adapter("jm"), "images", lambda *_: ["https://cards.example/0.png"])
    assert result(client, start(client))["state"] == "failed"
    assert book.original() and book.hits == []


def test_cache_manifest_promotes_complete_copy_and_preserves_legacy_files(client, book):
    import shutil

    permanent = book.chapter
    cached = Path(state.MANGA_CACHE_DIR) / "jm" / sample.CID
    cached.parent.mkdir(parents=True)
    shutil.move(str(permanent.parent), cached)
    book.chapter = cached / sample.CID
    book.mode = "ready"
    assert result(client, start(client))["state"] == "ready"
    assert book.original()
    assert {p.name for p in permanent.glob("*.png")} == {"0000.png", "0001.png", "0002.png"}
    manifest = client.get(PATH.replace("/refetch", "/urls?catalog=local")).get_json()
    assert not manifest.get("stale_processing")
    assert client.get(manifest["images"][-1]["url"]).data == book.cards[2]


def test_corrupt_bytes_with_image_header_rejected(client, book):
    book.mode = "ready"
    book.cards[1] = book.cards[1][:-50]
    assert result(client, start(client))["state"] == "failed"
    assert book.original()


def test_verify_the_bytes_written_to_staging(client, book, monkeypatch):
    from engine.manga.downloader import ImageDownloader

    get = ImageDownloader.get

    def damaged_write(self, url, cid, chapter, idx, **kwargs):
        data, path = get(self, url, cid, chapter, idx, **kwargs)
        if idx == 1:
            Path(path).write_bytes(data[:-50])
        return data, path

    book.mode = "ready"
    monkeypatch.setattr(ImageDownloader, "get", damaged_write)
    assert result(client, start(client))["state"] == "failed"
    assert book.original()


@pytest.mark.parametrize("mode", ["paged", "scroll"])
@pytest.mark.parametrize("fault", ["truncated", "stale-after-opening", "sparse-truncated"])
def test_browser_repairs_unreadable_local_page(reader_browser, isolated_comic_library, book, monkeypatch, mode, fault):
    import json
    from playwright.sync_api import expect

    for name in ("_manga_adapter", "_manga_read_adapter"):
        monkeypatch.setattr(manga_api, name, lambda source: book.adapter if source == "jm" else None)
    slot = 1 if mode == "paged" or fault == "sparse-truncated" else 0
    book.seed_truncated(slot)
    if fault == "sparse-truncated":
        (book.chapter / "0000.png").unlink()
    base, page = reader_browser
    if fault == "stale-after-opening":
        (book.chapter / f"{slot:04d}.png").write_bytes(book.old[slot])
        def change_version(route):
            (book.chapter / "_processed.json").write_bytes(book.marker)
            route.continue_()
        page.route("**/chapter/12175/img/**", change_version)
    prefs = json.dumps({"mode": mode, "prefetchPages": 0})
    page.add_init_script("localStorage.manga_reader_settings = " + json.dumps(prefs))
    page.goto(base + f"/manga_reader?source=jm&cid=12175&chapter_id=12175&ch=0&pg={slot + 1}&catalog=local")
    repair = page.get_by_role("button", name="重新获取本章")
    expect(repair.first).to_be_visible(timeout=15000)
    reason = "本地图片损坏" if fault != "stale-after-opening" else "本地图片来自旧版"
    expect(page.get_by_text(f"第 {slot + 1} 页{reason}。", exact=True)).to_be_visible()
    repair = page.get_by_text(f"第 {slot + 1} 页{reason}。", exact=True).locator("..").get_by_role("button", name="重新获取本章")
    if fault == "stale-after-opening":
        page.unroute("**/chapter/12175/img/**")
    page.once("dialog", lambda dialog: dialog.dismiss())
    repair.click()
    expect(repair).to_be_enabled()
    assert book.hits == []
    book.mode = "ready"
    page.once("dialog", lambda dialog: dialog.accept())
    repair.click()
    page.wait_for_function("""slot => {
        const image = document.querySelector('#manga-page-' + slot);
        const visibleSlot = settings.mode === 'scroll' ? currentPage() - 1 : _pageIdx;
        if (!image || image.naturalWidth !== 192 || visibleSlot !== slot) return false;
        const ctx = document.createElement('canvas').getContext('2d');
        ctx.drawImage(image, 96, 120, 1, 1, 0, 0, 1, 1);
        const pixel = Array.from(ctx.getImageData(0, 0, 1, 1).data);
        return pixel.join(',') === ['31,123,113,255', '168,98,56,255'][slot];
    }""", arg=slot, timeout=25000)
    expect(repair).to_have_count(0)
    assert book.hits == ["/manifest", "/0.png", "/1.png", "/2.png"]
