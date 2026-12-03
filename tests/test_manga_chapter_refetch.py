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
