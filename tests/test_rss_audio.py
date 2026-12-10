import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from runpy import run_path
from threading import Barrier, Event

import pytest

from engine import rss
from server import state

ROOT = Path(__file__).resolve().parents[1]
sample = run_path(str(ROOT / "android/app/src/androidTest/assets/rss_audio/publisher.py"))
SOUNDS = ROOT / "tests/fixtures/audiobooks"


@pytest.fixture
def publisher(tmp_path, monkeypatch):
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    origin = sample["Publisher"](*(SOUNDS.joinpath("harbour." + ext).read_bytes() for ext in ("mp3", "m4b")))
    try:
        yield origin
    finally:
        origin.close()


def paths(client, feed=sample["FEED"]):
    r = client.post("/api/rss", json={"url": feed})
    root = "/api/rss/" + r.json["feed"]["id"]
    return root, root + "/entries/" + sha256(b"tone").hexdigest() + "/audio"


def save(client, path, budget, revision=None):
    if revision is None:
        revision = client.get(path).json["current"]["revision"]
    return client.post(path, json={"budget_bytes": budget, "revision": revision})


def test_budget_editions_and_independent_playheads(publisher, tmp_path):
    from app import app
    client = app.test_client()
    feed, path = paths(client)
    rows = client.get(feed + "/entries").json["items"]
    assert {r["title"]: r["has_audio"] for r in rows} == {"仪器记录": False, "港口声样": True, "失效录音": True}
    current = client.get(path).json["current"]
    assert current["size"] == len(publisher.mp3)
    assert save(client, path, current["size"] - 1).status_code == 413
    assert publisher.hits == ["/field.rss"]
    book = save(client, path, current["size"]).json["id"]
    audio = "/api/audiobooks/" + book
    assert client.get(audio + "/audio", headers={"Range": "bytes=10-29"}).data == publisher.mp3[10:30]
    client.post(audio + "/progress", json={"position_ms": 3120, "speed": 1, "revision": 0})
    assert client.post(feed + "/refresh").status_code == 200
    assert publisher.hits == ["/field.rss", "/take1.mp3", "/field.rss"]
    assert save(client, path, current["size"]).json == {"created": False, "ok": True, "id": book}
    other_feed, other = paths(client, sample["BASE"] + "/other.rss")
    other_book = save(client, other, current["size"]).json["id"]
    assert other_book != book and client.get(other).json["editions"][0]["position_ms"] == 0
    publisher.replaced = True
    client.post(feed + "/refresh")
    changed = client.get(path).json
    assert changed["changed"] and changed["current"]["size"] is None
    assert save(client, path, 100000, current["revision"]).status_code == 409
    assert save(client, path, 1024).status_code == 413
    assert not list((tmp_path / "audiobooks/media").glob("*.part"))
    new = save(client, path, len(publisher.m4b)).json["id"]
    assert new != book
    versions = client.get(path).json["editions"]
    assert [(v["id"],v["position_ms"]) for v in versions] == [(new,0),(book,3120)]
    assert client.get("/api/audiobooks/" + new + "/audio").data == publisher.m4b
    assert client.get(audio + "/audio").data == publisher.mp3
    bad = feed + "/entries/" + sha256(b"missing").hexdigest()
    assert save(client, bad + "/audio", 60000).status_code == 502
    assert client.get(bad).json["entry"]["text"] == "原始测量摘要。"
    assert client.get(other_feed + "/entries").json["feed"]["count"] == 3


def test_refresh_during_download_leaves_no_version(publisher, tmp_path):
    from app import app
    client = app.test_client()
    feed, path = paths(client)
    publisher.hold = True
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(save, app.test_client(), path, 100000)
        try:
            assert publisher.waiting.wait(5)
            publisher.replaced = True
            assert client.post(feed + "/refresh").status_code == 200
        finally:
            publisher.release.set()
        assert pending.result().status_code == 409
    assert client.get(path).json["editions"] == []
    assert list(tmp_path.joinpath("audiobooks/media").iterdir()) == []


def test_atom_relative_link_and_invalid_mime():
    xml = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry xml:base="tracks/"><id>abc</id><title>T</title>
      <link rel="enclosure" href="not.mp3" type="image/png"/>
      <link rel="enclosure" href="ok.m4b" length="not-known" type="audio/mp4"/></entry></feed>"""
    _, rows = rss.parse(xml, sample["FEED"])
    assert rows[0]["enclosure"] == {"url": sample["BASE"] + "/tracks/ok.m4b", "size": None, "format": "m4b"}


def test_web_actual_playhead_cold_browser_and_replacement(publisher, reader_browser):
    from playwright.sync_api import expect
    from test_audiobooks_web import decoded_audio
    from test_rss_browser import enter, subscribe
    base, page = reader_browser
    enter(base, page)
    subscribe(page, sample["FEED"], "声学校准简报").click()
    episode = page.get_by_role("link", name="港口声样")
    expect(episode).to_be_visible()
    assert publisher.hits == ["/field.rss"]
    episode.click()
    expect(page.get_by_text("预计 48384 字节", exact=False)).to_be_visible()
    assert publisher.hits == ["/field.rss"]
    page.get_by_role("button", name="保存本集音频").click()
    copy = page.get_by_role("link", name="收听副本 1", exact=False)
    expect(copy).to_be_visible()
    article_url = page.url
    copy.click()
    expect(page.get_by_role("button", name="播放", exact=True)).to_be_enabled()
    rms = decoded_audio(page)["rms"]
    assert rms > .03
    page.locator("#play").click()
    page.wait_for_function("document.querySelector('audio').currentTime > 1.15")
    with page.expect_response(lambda r: r.url.endswith("/progress") and r.request.method == "POST") as paused:
        page.locator("#play").click()
    assert paused.value.ok
    key = page.url.rsplit("/", 1)[1]
    api = base + "/api/audiobooks/" + key
    saved = page.request.get(api).json()["book"]["position_ms"]
    assert saved > 1000
    browser_type = page.context.browser.browser_type
    page.context.browser.close()
    publisher.offline = True
    hits = publisher.hits[:]
    with browser_type.launch(channel="chrome") as cold:
        tab = cold.new_page()
        tab.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
        tab.goto(article_url)
        tab.get_by_role("link", name="收听副本 1", exact=False).click()
        expect(tab.locator("#play")).to_be_enabled()
        tab.wait_for_function("ms => Math.abs(document.querySelector('audio').currentTime*1000-ms)<160", arg=saved)
        tab.locator("#play").click()
        tab.wait_for_function("ms => document.querySelector('audio').currentTime*1000 > ms + 400", arg=saved)
        with tab.expect_response(lambda r: r.url == api + "/progress" and r.request.method == "POST") as paused:
            tab.locator("#play").click()
        assert paused.value.ok
        resumed = tab.request.get(api).json()["book"]["position_ms"]
        assert resumed > saved + 300
        assert tab.url.endswith("/audiobooks/" + key)
        print(f"Chrome decoded RMS={rms:.4f} stopped={saved}ms resumed={resumed}ms offline publisher requests={len(publisher.hits)-len(hits)}")
        assert publisher.hits == hits
        publisher.offline = False
        publisher.replaced = True
        tab.goto(article_url)
        tab.locator("#back").click()
        tab.get_by_role("button", name="刷新订阅").click()
        expect(tab.locator("#status")).to_contain_text("刷新")
        tab.get_by_role("link", name="港口声样").click()
        expect(tab.get_by_text("出版方已更改附件", exact=False)).to_be_visible()
        tab.get_by_label("本集下载上限").fill("1")
        tab.get_by_role("button", name="核对并保存出版方版本").click()
        expect(tab.locator(".audio-status")).to_contain_text("超过")
        tab.get_by_label("本集下载上限").fill("64")
        tab.get_by_role("button", name="核对并保存出版方版本").click()
        expect(tab.get_by_role("link", name="收听副本 2", exact=False)).to_be_visible()
        assert tab.get_by_role("link", name="收听副本 1", exact=False).get_attribute("href").endswith(key)
        assert tab.request.get(api).json()["book"]["position_ms"] == resumed
        tab.locator("#back").click()
        tab.get_by_role("link", name="失效录音").click()
        tab.get_by_role("button", name="保存本集音频").click()
        expect(tab.locator(".audio-status")).to_contain_text("无法获取")
        expect(tab.locator("article .body")).to_have_text("原始测量摘要。")


def test_recheck_replaced_bytes_at_same_url_and_withdrawn_declaration(publisher, monkeypatch):
    from app import app
    client = app.test_client()
    feed, path = paths(client)
    first = save(client, path, len(publisher.mp3)).json["id"]
    old = publisher.mp3
    # Change a single byte without changing the container length or feed declaration.
    publisher.mp3 = old[:-1] + bytes([old[-1] ^ 1])
    second = save(client, path, len(old)).json["id"]
    assert second != first
    assert client.get(f"/api/audiobooks/{first}/audio").data == old
    origin_fetch = rss.fetch

    def withdraw(url):
        title, items = origin_fetch(url)
        for item in items:
            item.pop("enclosure", None)
        return title, items

    monkeypatch.setattr(rss, "fetch", withdraw)
    client.post(feed + "/refresh")
    item = client.get(path.removesuffix("/audio")).json["entry"]
    assert item["has_audio"] and item["text"] == "本期采样记录。"
    info = client.get(path).json
    assert info["current"] is None and len(info["editions"]) == 2
    assert client.get(f"/api/audiobooks/{second}/audio").data == publisher.mp3


def test_fulltext_skips_audio_permalink_and_invalid_bytes(publisher, monkeypatch):
    from app import app
    client = app.test_client()
    origin_fetch = rss.fetch

    def audio_permalink(url):
        title, items = origin_fetch(url)
        for item in items:
            if item.get("enclosure"):
                item["link"] = item["enclosure"]["url"]
        return title, items

    monkeypatch.setattr(rss, "fetch", audio_permalink)
    publisher.mp3 = b"non-audio payload"
    feed, path = paths(client)
    assert client.post(feed + "/full-text", json={"enabled": True}).status_code == 200
    assert publisher.hits == ["/field.rss"]
    assert save(client, path, 4096).status_code == 422
    assert client.get(path).json["editions"] == []


def test_concurrent_saves_publish_one_copy(publisher, tmp_path):
    from app import app
    client = app.test_client()
    _, path = paths(client)
    revision = client.get(path).json["current"]["revision"]
    start = Barrier(4)
    def download(_):
        start.wait(5)
        response = save(app.test_client(), path, len(publisher.mp3), revision)
        assert response.status_code == 200, response.json
        return response.json
    with ThreadPoolExecutor(4) as workers:
        results = list(workers.map(download, range(4)))
    assert sorted(r["created"] for r in results) == [False, False, False, True]
    assert len({r["id"] for r in results}) == 1
    assert len(client.get(path).json["editions"]) == 1
    media = list((tmp_path / "audiobooks/media").iterdir())
    assert len(media) == 1 and media[0].read_bytes() == publisher.mp3


def test_save_waits_for_other_audio_catalog_writer(publisher, tmp_path, monkeypatch):
    """Another player update must not turn an audio save into a spurious disk error."""
    from app import app
    from server import audiobooks, rss_audio
    client = app.test_client()
    _, path = paths(client)
    revision = client.get(path).json["current"]["revision"]
    attached, writing, release, completed = Event(), Event(), Event(), Event()
    attach = rss_audio._attach

    def attach_while_writer_waits(db):
        attach(db)
        attached.set()
        assert writing.wait(5)

    monkeypatch.setattr(rss_audio, "_attach", attach_while_writer_waits)
    def other_writer():
        assert attached.wait(5)
        with audiobooks.catalog(write=True):
            writing.set()
            assert release.wait(5)

    def download():
        try:
            return save(app.test_client(), path, len(publisher.mp3), revision)
        finally:
            completed.set()

    with ThreadPoolExecutor(2) as workers:
        writer = workers.submit(other_writer)
        pending = workers.submit(download)
        try:
            assert writing.wait(5)
            # A real SQLITE_BUSY during a read-to-write upgrade returns immediately.
            # Reserving both stores instead waits until the existing writer leaves.
            assert not completed.wait(.2), pending.result().json
        finally:
            release.set()
        writer.result(timeout=5)
        response = pending.result(timeout=5)
    assert response.status_code == 200, response.json
    editions = client.get(path).json["editions"]
    assert len(editions) == 1 and editions[0]["id"] == response.json["id"]
    assert client.get("/api/audiobooks/" + response.json["id"] + "/audio").data == publisher.mp3
    assert len(list(tmp_path.joinpath("audiobooks/media").iterdir())) == 1


def test_unwritable_store_preserves_summary(publisher, tmp_path):
    from app import app
    client = app.test_client()
    _, path = paths(client)
    (tmp_path / "audiobooks").write_text("occupied")
    assert save(client, path, len(publisher.mp3)).status_code == 503
    assert client.get(path.removesuffix("/audio")).json["entry"]["text"] == "本期采样记录。"
    assert publisher.hits == ["/field.rss"]


def test_existing_text_only_library_gains_enclosures_on_refresh(publisher, tmp_path):
    from app import app
    client = app.test_client()
    root, path = paths(client)
    item = path.removesuffix("/audio")
    assert client.post(item + "/read", json={"read": True}).status_code == 200
    with closing(sqlite3.connect(tmp_path / "rss.sqlite3")) as db, db:
        db.execute("DROP TABLE rss_audio_editions")
        db.execute("DROP TABLE rss_enclosures")
        db.execute("PRAGMA user_version=4")
    before = client.get(item).json["entry"]
    assert before["read"] and not before["has_audio"] and before["text"] == "本期采样记录。"
    assert publisher.hits == ["/field.rss"]
    assert client.post(root + "/refresh").status_code == 200
    after = client.get(item).json["entry"]
    assert after == {**before, "has_audio": True}
    assert publisher.hits == ["/field.rss", "/field.rss"]
