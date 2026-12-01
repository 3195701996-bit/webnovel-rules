"""Account-bound page identities survive reading, permanent download and local import."""
import json
import time
import uuid
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from PIL import Image
from test_book_transfer import libraries as libraries  # noqa: PLC0414

from engine.komga_client import KomgaClient, KomgaError
from engine.manga import downloader, verify
from engine.manga.base import MangaError
from engine.manga.manager import get_adapter, list_adapters

ACCOUNT_A = "a" * 32
ACCOUNT_B = "b" * 32
PRIVATE_URL = "https://private.invalid/file?access=synthetic-secret"


class Catalog:
    def __init__(self, series, owner):
        self.series = series
        self.owner = owner
        self.calls = []

    def book(self, index):
        return {"seriesId": self.series, "id": f"book-{index}", "url": PRIVATE_URL,
                "metadata": {"title": ("Z", "A")[index], "number": str(index + 1)},
                "media": {"status": "READY", "pagesCount": 2}}

    def get_json(self, path, params=None):
        self.calls.append(path)
        if path == f"series/{self.series}":
            return {"id": self.series, "metadata": {"title": "同名系列"}, "url": PRIVATE_URL}
        if path == f"series/{self.series}/books":
            page = params["page"]
            return {"content": [self.book(page)], "number": page, "last": page == 1}
        if path.endswith("/pages"):
            return [{"number": 1, "fileName": PRIVATE_URL}, {"number": 2, "fileName": PRIVATE_URL}]
        if path.startswith("books/"):
            return self.book(int(path.removeprefix("books/book-")))
        raise AssertionError(path)

    def get_image(self, path):
        self.calls.append(path)
        number = int(path.rsplit("/", 1)[1]) if "/pages/" in path else 0
        image = Image.new("RGB", (16, 12), (number * 50, self.owner, 0))
        out = BytesIO()
        image.save(out, format="PNG")
        return out.getvalue(), "image/png"


@pytest.fixture
def readers(monkeypatch, libraries):
    from server import manga_api, state
    http, use = libraries
    root = use("komga")
    state_dir = str(root / "manga" / "_state")
    monkeypatch.setattr(state, "MANGA_STATE_DIR", state_dir)
    manager = manga_api._manga_dl.configure(cache_root=state.MANGA_CACHE_DIR,
        state_dir=state_dir, library_file=state.MANGA_LIBRARY_FILE, downloads_root=state.MANGA_DOWNLOADS_DIR)
    monkeypatch.setattr(state, "_manga_dl", manager)
    series = uuid.uuid4().hex
    clients = {ACCOUNT_A: Catalog(series, 22), ACCOUNT_B: Catalog(series, 44)}
    monkeypatch.setattr(KomgaClient, "from_store", staticmethod(lambda _, connection: clients[connection]))
    monkeypatch.setattr(manga_api, "_warm_reader_manifest", lambda *a, **kw: None)

    def public_fetch(*args, **kwargs):
        pytest.fail("private media reached the public image transport")

    monkeypatch.setattr(downloader, "fetch_image_checked", public_fetch)
    return http, series, clients


def test_private_discovery_and_book_identity(readers, tmp_path):
    http, series, catalogs = readers
    adapter = get_adapter("komga", tmp_path)
    assert adapter and "komga" not in {row["key"] for row in list_adapters()}
    assert "komga" not in verify.registered_keys()
    assert http.get("/api/manga/sources/komga/sample-check").status_code == 404
    assert http.post("/api/manga/sources/verify", json={"keys": ["komga"]}).status_code == 404
    assert http.get("/api/manga/cover", query_string={"source": "komga", "url": PRIVATE_URL}).status_code == 404
    path = f"/api/manga/komga/{ACCOUNT_A}~{series}"
    assert http.get(path + "/chapter/book-0/proxy", query_string={"u": PRIVATE_URL}).status_code == 404
    assert http.get("/api/manga/komga/bad-id").status_code == 404
    assert http.get(path + "/chapter/bad~id/urls").status_code == 404
    with pytest.raises(KomgaError):
        adapter.images("bad~" + series, "book-0")
    with pytest.raises(MangaError, match="不属于"):
        adapter.fetch_page(ACCOUNT_A + "~another-series", "book-0", 0)
    assert http.get(f"/api/manga/komga/{ACCOUNT_A}~other/chapter/book-0/img/0").status_code == 404
    assert http.get(f"/api/manga/komga/{ACCOUNT_A}~other/chapter/book-0/urls").status_code == 404
    assert all("/pages/" not in call for call in catalogs[ACCOUNT_A].calls)


def test_two_accounts_with_identical_remote_ids_return_distinct_pages(readers):
    http, series, catalogs = readers
    for connection, catalog in catalogs.items():
        path = f"/api/manga/komga/{connection}~{series}"
        detail = http.get(path)
        assert PRIVATE_URL.encode() not in detail.data
        assert [(r["id"], r["number"], r["page_count"]) for r in detail.json["volumes"]] == [
            ("book-0", "1", 2), ("book-1", "2", 2)]
        assert http.get(detail.json["cover"]).mimetype == "image/png"
        chapter = path + "/chapter/book-0"
        manifest = http.get(chapter + "/urls").json
        urls = [f"{chapter}/img/{i}" for i in range(2)]
        assert [r["url"] for r in manifest["images"]] == urls
        assert http.get(chapter).json["images"] == urls
        for index, url in enumerate(urls, 1):
            page = http.get(url)
            assert page.status_code == 200 and page.mimetype == "image/png"
            assert page.cache_control.private
            assert Image.open(BytesIO(page.data)).getpixel((0, 0)) == (index * 50, catalog.owner, 0)
        eligibility = http.get(path + "/import-local")
        assert eligibility.json == {"ok": True, "comic_id": detail.json["comic_id"], "complete_books": 0, "busy": False}
        assert eligibility.cache_control.no_store and eligibility.cache_control.private
        assert http.post(path + "/import-local").status_code == 409


def test_selected_download_and_independent_offline_import(readers, monkeypatch):
    from server import state
    http, series, _ = readers
    cid = ACCOUNT_A + "~" + series
    path = "/api/manga/komga/" + cid
    task = "komga:" + cid
    assert http.post(path + "/download", json={"chapters": ["book-1"]}).json["ok"]
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        status = state._manga_dl.status(task)
        if status.get("status") in ("done", "error"):
            break
        time.sleep(.05)
    assert status["status"] == "done", status.get("error")
    assert http.get(f"/api/manga/komga/{ACCOUNT_B}~{series}?catalog=local").json["downloaded"] == []

    def offline(*args):
        pytest.fail("offline operation contacted Komga")

    monkeypatch.setattr(KomgaClient, "from_store", offline)
    local = http.get(path + "?catalog=local").json
    assert [v["id"] for v in local["volumes"]] == ["book-1"]
    assert local["downloaded"] == ["book-1"]
    pages = http.get(path + "/chapter/book-1/urls?catalog=local").json["images"]
    data = [http.get(p["url"]).data for p in pages]
    assert [Image.open(BytesIO(p)).getpixel((0, 0)) for p in data] == [(50, 22, 0), (100, 22, 0)]
    assert http.get(path + "/import-local").json["complete_books"] == 1
    with state._manga_dl.reserve_work_media_delete(task):
        assert http.get(path + "/import-local").json["busy"] is True
        assert http.post(path + "/import-local").status_code == 409
    imported = http.post(path + "/import-local")
    assert imported.status_code == 201 and imported.json["source"] == "local_cbz"
    assert http.post(path + "/import-local").json == dict(imported.json, created=False)
    independent = "/api/manga/local_cbz/" + imported.json["comic_id"]
    source_dir = Path(state.MANGA_DOWNLOADS_DIR, "komga", cid)
    (source_dir / "book-1" / "0001.webp").unlink()
    assert http.get(path + "/import-local").json["complete_books"] == 0
    assert http.post(path + "/import-local").status_code == 409
    detail = http.get(independent).json
    assert detail["title"] == "同名系列"
    chapter = (detail["chapters"] + detail["volumes"])[0]["id"]
    local_urls = http.get(f"{independent}/chapter/{chapter}/urls").json["images"]
    assert [http.get(p["url"]).data for p in local_urls] == data
    with ZipFile(BytesIO(http.get(independent + "/original").data)) as archive:
        assert [archive.read(n) for n in archive.namelist() if n.endswith(".png")] == data
        assert b"komga" not in archive.read("ComicInfo.xml").lower()
    scanner = [*source_dir.rglob("*.json"), *Path(state.MANGA_CACHE_DIR, "komga", cid).rglob("*.json")]
    for file in scanner:
        assert PRIVATE_URL not in json.dumps(json.loads(file.read_bytes()))
