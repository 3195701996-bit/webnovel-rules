"""Exercise the online reader's two-chapter window against the normal persistent download worker."""
from collections import Counter
from functools import lru_cache
from io import BytesIO
import json
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from PIL import Image

import test_favorite_auto_download_web as samples
from engine.manga.base import Chapter
from engine.manga import downloader
from manga_detail_web_actions import open_manga_tools
from server import manga_api, state
from server.manga_offline_reserve import successors

survey = samples.survey
WORK = "tide-bulletin-offline"
SOURCE = samples.SOURCE
PATH = f"/api/manga/{SOURCE}/{WORK}"
SETTING = PATH + "/offline-reserve"
ADVANCE = SETTING + "/advance"


def cid(n):
    return f"chart-{n * 97}"


@pytest.fixture
def book(survey, monkeypatch):
    adapter = survey.manager._adapter_pool[SOURCE]
    adapter.catalogs[WORK] = [Chapter(cid(i), f"第{i}话 潮汐图") for i in range(1, 25)]
    origin = {"available": True}
    fetched = Counter()

    def images(work, chapter):
        if not origin["available"]:
            raise OSError("fixture origin offline")
        return [f"https://survey.invalid/{work}/{chapter}/{i}.jpg" for i in range(2)]

    @lru_cache(maxsize=16)
    def photo_for(url):
        path = urlsplit(url).path.split("/")
        if not path[-2].startswith("chart-"):
            return survey.photo
        number = int(path[-2].split("-")[1]) // 97
        page_no = int(path[-1].split(".")[0])
        with Image.open(BytesIO(survey.photo)) as img:
            img.paste((number * 6, page_no * 140, 60), (0, 0, 40, 40))
            buf = BytesIO()
            img.save(buf, format="JPEG", quality=95)
            return buf.getvalue()

    def fetch(url, headers, timeout=20, **kw):
        if not origin["available"]:
            raise OSError("fixture origin offline")
        fetched[url] += 1
        return SimpleNamespace(status_code=200, headers={"Content-Type": "image/jpeg"}, content=photo_for(url))

    monkeypatch.setattr(adapter, "images", images)
    monkeypatch.setattr(downloader, "fetch_image_checked", fetch)
    monkeypatch.setattr(state, "_manga_read_adapter", lambda source: adapter)
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda source: adapter)
    monkeypatch.setattr(manga_api, "manga_cache_dir", lambda _: str(survey.root / "cache"))
    monkeypatch.setattr(manga_api, "MANGA_STATE_DIR", str(survey.root / "state"))
    monkeypatch.setenv("WR_MANGA_DL_INTERVAL", "0")
    return SimpleNamespace(**vars(survey), origin=origin, traffic=fetched, photo_for=photo_for)


def window(n):
    return dict(chapter_id=cid(n), next_ids=[cid(i) for i in range(n + 1, min(24, n + 2) + 1)])


def movie_url(n, local=False):
    return f"/manga_reader?source={SOURCE}&cid={WORK}&chapter_id={cid(n)}&ch={n-1}" + ("&catalog=local" if local else "")


def wait_ready(read, expected):
    until = monotonic() + 15
    while True:
        result = read()
        if result["requested"] == result["complete"] == expected:
            assert result["state"] == "ready"
            return
        assert monotonic() < until, result
        sleep(.05)


def test_saved_window_and_incomplete_disk_evidence(book, isolated_comic_library):
    client, _ = isolated_comic_library
    assert client.get(PATH).status_code == 200
    assert client.get(SETTING).json["enabled"] is False
    assert client.post(ADVANCE, json=window(20)).json["state"] == "disabled"
    assert book.manager.running_keys() == []
    assert client.post(SETTING, json={"enabled": 1}).status_code == 400
    assert client.post(SETTING, json={"enabled": True}).json["state"] == "idle"
    assert client.post(ADVANCE, json=dict(chapter_id=cid(20), next_ids=[cid(24)])).status_code == 409
    assert not book.traffic
    assert client.post(ADVANCE, json=window(20), headers={"X-Device-Net": "offline"}).json["state"] == "offline"
    assert not book.traffic
    assert client.post(ADVANCE, json=window(20)).json["state"] == "queued"
    wait_ready(lambda: client.get(SETTING).json, [cid(21), cid(22)])
    original = book.traffic.copy()
    assert sum(original.values()) == 4
    assert client.post(ADVANCE, json=window(20)).json["state"] == "ready"
    assert original == book.traffic
    folder = book.root / "downloads" / SOURCE / WORK / cid(22)
    tail, = folder.glob("0001.*")
    tail.unlink()
    assert client.get(SETTING).json["complete"] == [cid(21)]
    assert client.post(ADVANCE, json=window(20)).json["state"] == "queued"
    wait_ready(lambda: client.get(SETTING).json, [cid(21), cid(22)])
    assert book.traffic-original == Counter({f"https://survey.invalid/{WORK}/{cid(22)}/1.jpg": 1})
    assert client.post(ADVANCE, json=window(24)).json["state"] == "end"
    assert client.post(SETTING, json={"enabled": False}).json["state"] == "disabled"
    assert tail.read_bytes() == book.photo_for(f"https://survey.invalid/{WORK}/{cid(22)}/1.jpg")


def test_reserve_checks_catalog_identity_and_pause(book, isolated_comic_library, monkeypatch):
    client, _ = isolated_comic_library
    assert successors([{"id": "v"}, {"id": "a"}, {"id": "a"}], "v", ["a", "a"]) is None
    assert successors([{"id": "v"}, {"id": "b"}, {"id": "a"}], "v", ["b", "a"]) == ["b", "a"]
    key = SOURCE + ":" + WORK
    assert client.get(PATH).status_code == 200
    monkeypatch.setattr(book.manager, "_kick_workers", lambda: None)
    book.manager.start(SOURCE, WORK, "手动选择", [cid(19)])
    client.post(SETTING, json={"enabled": True})
    assert client.post(ADVANCE, json=window(20)).json["state"] == "queued"
    assert client.post(ADVANCE, json=window(21)).json["state"] == "queued"
    assert book.manager.status(key)["chapters"] == [cid(i) for i in (19, 21, 22, 23)]
    book.manager.pause(key)
    assert client.post(ADVANCE, json=window(22)).json["state"] == "paused"
    assert cid(24) not in book.manager.status(key)["chapters"]
    assert json.loads((book.root / "tasks.json").read_text())[key]["chapters"] == [cid(i) for i in (19, 21, 22, 23)]


def test_queue_write_failure_keeps_manual_queue_and_retry(book, isolated_comic_library, monkeypatch):
    client, _ = isolated_comic_library
    manager = book.manager
    monkeypatch.setattr(manager, "_kick_workers", lambda: None)
    key, _ = manager.start(SOURCE, WORK, "原有任务", [cid(14)])
    assert client.get(PATH).status_code == 200
    assert client.post(SETTING, json={"enabled": True}).status_code == 200
    before = (book.root / "tasks.json").read_bytes()
    with monkeypatch.context() as fault:
        def reject(*_):
            raise OSError("storage unavailable")
        fault.setattr(manager, "_write_snapshot", reject)
        assert client.post(ADVANCE, json=window(20)).status_code == 503
    assert (book.root / "tasks.json").read_bytes() == before
    assert manager.status(key)["chapters"] == [cid(14)]
    review = client.get(SETTING).json
    assert review["requested"] == [cid(21), cid(22)] and review["state"] == "idle"
    assert client.post(ADVANCE, json=window(20)).json["state"] == "queued"
    assert manager.status(key)["chapters"] == [cid(i) for i in (14, 21, 22)]


def test_unconfirmed_legacy_tail_cannot_be_reported_ready(book, isolated_comic_library):
    client, _ = isolated_comic_library
    assert client.get(PATH).status_code == 200
    client.post(SETTING, json={"enabled": True})
    chapter = Chapter(cid(21), "第21话")
    folder = samples.seed_local_chapter(book, SOURCE, WORK, chapter)
    manifest = folder / "_info.json"
    data = json.loads(manifest.read_text())
    del data["chapters"][0]["download_page_count"]
    manifest.write_text(json.dumps(data))
    response = client.post(ADVANCE, json=window(20), headers={"X-Device-Net": "offline"})
    assert response.json["complete"] == [] and response.json["state"] == "offline"


@pytest.mark.parametrize("width", [390, 1280])
def test_chrome_online_then_local_offline_and_advance(book, reader_browser, width):
    from playwright.sync_api import expect
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 820})
    advances = []
    page.on("request", lambda r: advances.append(r.post_data_json) if r.url == base + ADVANCE else None)
    page.route("https://survey.invalid/**", lambda route: route.fulfill(body=book.photo_for(route.request.url), content_type="image/jpeg")
               if book.origin["available"] else route.abort())
    page.goto(f"{base}/manga_detail?source={SOURCE}&id={WORK}")
    open_manga_tools(page)
    toggle = page.get_by_role("switch", name="离线备读后两话")
    expect(toggle).not_to_be_checked()
    toggle.click()
    expect(toggle).to_be_checked()
    assert not book.traffic and not advances
    page.goto(base + movie_url(20))
    wait_ready(lambda: page.request.get(base + SETTING).json(), [cid(21), cid(22)])
    assert len(advances) == 1
    book.origin["available"] = False
    for n in (21, 22):
        page.goto(base + movie_url(n, local=True))
        page.wait_for_function("window._curImgs?.length === 2")
        page.evaluate("seekReaderProgress(2)")
        page.wait_for_function("""() => [...document.querySelectorAll('#stage img')].some(img =>
            img.complete && img.naturalWidth === 320 && img.src.includes('/img/1'))""")
        pixel = page.evaluate("""() => {
          const img = [...document.querySelectorAll('#stage img')].find(el => el.src.includes('/img/1'));
          const context = document.createElement('canvas').getContext('2d');
          context.drawImage(img, 0, 0);
          return [...context.getImageData(10, 10, 1, 1).data].slice(0, 3);
        }""")
        assert all(abs(actual - wanted) <= 4 for actual, wanted in zip(pixel, [n * 6, 140, 60]))
    assert len(advances) == 1
    book.origin["available"] = True
    previous = book.traffic.copy()
    # Even though chapter 21 itself is now fully local, its online catalog carries chapter 23.
    page.goto(base + movie_url(21))
    wait_ready(lambda: page.request.get(base + SETTING).json(), [cid(22), cid(23)])
    assert [row["chapter_id"] for row in advances] == [cid(20), cid(21)]
    assert book.traffic-previous == Counter({f"https://survey.invalid/{WORK}/{cid(23)}/{i}.jpg": 1 for i in range(2)})
