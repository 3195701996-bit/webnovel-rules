import json
import sqlite3
from contextlib import closing
from urllib.parse import urlsplit

import pytest
from test_audiobooks import API, SAMPLES
from test_audiobooks import shelf as isolated_shelf
from test_book_transfer import libraries as isolated_libraries

shelf = isolated_shelf
libraries = isolated_libraries
expect = pytest.importorskip("playwright.sync_api").expect


def open_shelf(base, page):
    page.goto(base + "/library?tab=recent")
    page.get_by_role("link", name="导入有声书").click()
    expect(page.get_by_role("heading", name="本地有声书")).to_be_visible()


def pick(page, filename, content):
    with page.expect_file_chooser() as chooser:
        page.get_by_label("选择 MP3 或 M4B").press("Enter")
    chooser.value.set_files(
        {"name": filename, "mimeType": "application/octet-stream", "buffer": content}
    )


def decoded_audio(page):
    return page.evaluate("""async () => {
      const el = document.querySelector('audio');
      const response = await fetch(el.currentSrc, {cache:'no-store'});
      if (!response.ok || !response.headers.get('Content-Type')?.startsWith('audio/')) {
        throw Error('Expected audio bytes from ' + el.currentSrc);
      }
      const ctx = new OfflineAudioContext(1, 44100, 44100);
      const buffer = await ctx.decodeAudioData(await response.arrayBuffer());
      const samples = buffer.getChannelData(0).subarray(44100, 88200);
      let power = 0, crossings = 0;
      for (let i=1; i<samples.length; ++i) {
        power += samples[i] ** 2;
        if (samples[i-1] < 0 && samples[i] >= 0) crossings++;
      }
      return {duration:buffer.duration,rms:Math.sqrt(power/samples.length),hz:crossings,
              browserDuration:el.duration,mime:response.headers.get('Content-Type')};
    }""")


@pytest.mark.parametrize("width,fmt", [(320, "m4b"), (1280, "mp3")])
def test_import_play_seek_reopen_and_read_disk(
    reader_browser, shelf, tmp_path, width, fmt
):
    base, page = reader_browser
    _, store = shelf
    if width == 320:
        page = page.context.browser.new_page(
            viewport={"width": width, "height": 800}, is_mobile=True, has_touch=True
        )
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(base + "/")
                else route.abort()
            ),
        )
    else:
        page.set_viewport_size({"width": width, "height": 800})
    page.set_default_timeout(8000)
    external = []
    page.on(
        "request",
        lambda req: (
            external.append(req.url)
            if req.url.startswith(("http:", "https:"))
            and not req.url.startswith(base + "/")
            else None
        ),
    )
    open_shelf(base, page)
    raw = (SAMPLES / ("harbour." + fmt)).read_bytes()
    pick(page, "海港手记." + fmt, raw)
    expect(page.locator("#audio-import-status")).to_contain_text("等待确认")
    assert page.request.get(base + API).json()["books"] == []
    if fmt == "m4b":
        page.get_by_role("button", name="取消导入").press("Enter")
        expect(page.locator("#audio-import-status")).to_have_text("已取消导入")
        assert page.request.get(base + API).json()["books"] == []
        pick(page, "损坏.m4b", raw[:-128])
        expect(page.locator("#audio-import-status")).to_contain_text("预览失败")
        assert not list((store / "audiobooks/media").iterdir())
        pick(page, "海港手记.m4b", raw)
    page.get_by_role("button", name="确认加入书架").click()
    card = page.get_by_role("region", name="本地有声书").get_by_role(
        "link", name="海港手记", exact=True
    )
    expect(card).to_be_visible()
    if fmt == "m4b":
        # Same title, filename, duration and audio stream, distinct publication bytes.
        pick(page, "海港手记.m4b", raw.replace(b"chpl", b"free", 1))
        page.get_by_role("button", name="确认加入书架").click()
        expect(card).to_have_count(2)
        assert len(set(card.evaluate_all("links => links.map(a => a.href)"))) == 2
        page.locator("#audiobooks").screenshot(path=tmp_path / "shelf-versions-320.png")
    card.last.press("Enter")
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    book_url = base + API + "/" + urlsplit(page.url).path.rsplit("/", 1)[1]

    def saved():
        return page.request.get(book_url).json()["book"]

    assert saved()["revision"] == 0 and page.locator("audio").evaluate(
        "a=>a.paused && a.currentTime === 0"
    )
    evidence = decoded_audio(page)
    assert (
        evidence["rms"] > 0.03
        and abs(evidence["hz"] - (460 if fmt == "m4b" else 310)) < 4
    )
    assert abs(evidence["duration"] - saved()["duration_ms"] / 1000) < 0.12
    assert abs(evidence["browserDuration"] - evidence["duration"]) < 0.12
    page.get_by_label("播放速度").select_option("1.5")
    if fmt == "m4b":
        page.get_by_role("button", name="灯塔 · 00:03.250").tap()
        page.wait_for_function(
            "!document.querySelector('audio').seeking && Math.abs(document.querySelector('audio').currentTime - 3.25) < .002"
        )
        expect(page.get_by_role("button", name="灯塔 · 00:03.250")).to_have_attribute(
            "aria-current", "true"
        )
        expect(
            page.get_by_role("status").filter(has_text="已保存续听位置 00:03.250")
        ).to_be_visible()
        assert saved()["position_ms"] == 3250
    else:
        expect(page.get_by_text("此音频没有内嵌章标。")).to_be_visible()
        page.get_by_role("slider").press("ArrowRight")
        page.wait_for_function("document.querySelector('audio').currentTime >= 4.99")
    start = page.locator("audio").evaluate("a => a.currentTime")
    page.get_by_role("button", name="播放", exact=True).press("Enter")
    page.wait_for_function(
        "(s) => !audio.paused && audio.currentTime > s + .45", arg=start
    )
    assert page.locator("audio").evaluate("a=>a.playbackRate") == 1.5
    with page.expect_response(lambda r: r.url == book_url + "/progress" and r.ok):
        page.get_by_role("button", name="暂停").press("Enter")
    at = page.locator("audio").evaluate("a => Math.round(a.currentTime * 1000)")
    page.wait_for_function("!audio.seeking && audio.paused")
    book = saved()
    assert abs(book["position_ms"] - at) <= 3
    with closing(sqlite3.connect(store / "audiobooks/shelf.sqlite3")) as db:
        row = db.execute(
            "SELECT position_ms,speed,blob FROM books WHERE id=?", (book["id"],)
        ).fetchone()
        assert list(row[:2]) == [book["position_ms"], 1.5]
        assert (store / "audiobooks/media" / row[2]).read_bytes() == raw
    assert not (store / "books").exists()
    page.reload()
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    assert page.locator("audio").evaluate("a => a.paused && a.playbackRate === 1.5")
    assert abs(page.locator("audio").evaluate("a=>a.currentTime") * 1000 - at) <= 4
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path / f"player-{width}.png")
    page.goto(base + "/library?tab=recent&kind=audiobook")
    page.get_by_role("link", name="继续收听").click()
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    assert page.url.endswith("/audiobooks/" + book["id"])
    assert abs(page.locator("audio").evaluate("a=>a.currentTime") * 1000 - at) <= 4
    assert saved()["revision"] == book["revision"]
    assert not external
    evidence.update(
        saved=book, resumed_ms=page.locator("audio").evaluate("a=>a.currentTime*1000")
    )
    (tmp_path / "browser.json").write_text(
        json.dumps(evidence, indent=2, ensure_ascii=False)
    )


def test_older_player_conflicts_and_reloads(reader_browser, shelf):
    base, page = reader_browser
    from test_audiobooks import commit, stage

    client, _ = shelf
    raw = (SAMPLES / "harbour.m4b").read_bytes()
    key = commit(client, stage(client, "旧页.m4b", raw).json["token"]).json["book"][
        "id"
    ]
    page.goto(base + "/audiobooks/" + key)
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    r = page.request.post(
        base + API + "/" + key + "/progress",
        data={"revision": 0, "position_ms": 2100, "speed": 1.75},
    )
    assert r.ok
    page.get_by_role("button", name="灯塔 · 00:03.250").click()
    expect(page.get_by_role("status").filter(has_text="已在别处更新")).to_be_visible()
    assert (
        page.request.get(base + API + "/" + key).json()["book"]["position_ms"] == 2100
    )
    page.get_by_role("button", name="重新载入续听位置").press("Enter")
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    assert page.locator("audio").evaluate(
        "a=>a.paused && a.currentTime === 2.1 && a.playbackRate === 1.75"
    )


def test_leave_during_play_and_failed_confirmation(reader_browser, shelf):
    from test_audiobooks import commit, stage

    base, page = reader_browser
    client, root = shelf
    name = "扬帆.mp3"
    raw = (SAMPLES / "harbour.mp3").read_bytes()
    book = commit(client, stage(client, name, raw).json["token"]).json["book"]
    open_shelf(base, page)
    page.get_by_role("link", name="扬帆", exact=True).click()
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    page.get_by_role("button", name="播放", exact=True).click()
    page.wait_for_function("!audio.paused && audio.currentTime > 0.5")
    before = page.locator("audio").evaluate("a=>a.currentTime*1000")
    page.get_by_role("link", name="返回已下载").click()
    expect(page.get_by_role("heading", name="本地有声书")).to_be_visible()
    page.wait_for_function(
        """async api => {
        const r = await fetch(api); return (await r.json()).book.position_ms >= 500;
    }""",
        arg=API + "/" + book["id"],
    )
    saved = client.get(API + "/" + book["id"]).json["book"]
    assert before - 2 <= saved["position_ms"] < before + 1500
    with page.expect_response("**/api/audiobooks/preview") as preview:
        pick(page, "新文件.m4b", (SAMPLES / "harbour.m4b").read_bytes())
    (root / "audiobooks/media" / preview.value.json()["token"]).unlink()
    with page.expect_response("**/api/audiobooks/import") as result:
        page.get_by_role("button", name="确认加入书架").click()
    assert result.value.status == 409
    expect(page.locator("#audio-import-status")).to_contain_text("暂存音频不完整")
    page.get_by_role("button", name="取消导入").click()
    expect(page.locator("#audio-import-status")).to_have_text("已取消导入")
    assert client.get(API).json["books"] == [saved]


def test_same_title_audio_novel_and_comic_on_recent_shelf(reader_browser, libraries):
    from test_audiobooks import commit, stage
    from test_cbz_import import archive, png

    base, page = reader_browser
    client, use_library = libraries
    use_library("mixed")
    title = "同名书"
    novel = client.post(
        "/api/books/import?filename=同名书.txt", data="第一章 入港\n海港。".encode()
    ).json["key"]
    assert (
        client.post(
            f"/api/books/{novel}/progress", json={"idx": 1, "pct": 25}
        ).status_code
        == 200
    )
    manga = client.post(
        "/api/manga/import?filename=同名书.cbz", data=archive([("1.png", png("white"))])
    ).json["key"]
    chapter = client.get(f"/api/manga/local_cbz/{manga}").json["chapters"][0]
    assert (
        client.post(
            "/api/manga/history",
            json={
                "source": "local_cbz",
                "comic_id": manga,
                "title": title,
                "idx": 0,
                "chapter_id": chapter["id"],
                "pos": "P1",
            },
        ).status_code
        == 200
    )
    token = stage(client, title + ".mp3", (SAMPLES / "harbour.mp3").read_bytes()).json[
        "token"
    ]
    audio = commit(client, token).json["book"]["id"]
    assert (
        client.post(
            API + "/" + audio + "/progress",
            json={"revision": 0, "position_ms": 2500, "speed": 1},
        ).status_code
        == 200
    )
    page.goto(base + "/library?tab=recent")
    page.get_by_label("查找最近阅读").fill(title)
    rows = page.locator("#recent-list article")
    expect(rows).to_have_count(3)
    expect(rows.get_by_role("link", name="继续阅读")).to_have_count(2)
    for kind, path in (
        ("novel", "/reader/" + novel),
        ("manga", "/manga_reader?source=local_cbz&cid=" + manga),
        ("audiobook", "/audiobooks/" + audio),
    ):
        page.get_by_label("作品类型").select_option(kind)
        expect(rows).to_have_count(1)
        action = "继续收听" if kind == "audiobook" else "继续阅读"
        expect(rows.get_by_role("link", name=action)).to_have_attribute("href", path)
    rows.get_by_role("link", name="继续收听").press("Enter")
    expect(
        page.get_by_role("status").filter(has_text="可从 00:02.500 开始收听")
    ).to_be_visible()


@pytest.mark.parametrize("selected_early", [False, True], ids=["keep-keyboard-focus", "preview-first-file"])
def test_import_while_shelf_scripts_are_loading(reader_browser, shelf, selected_early):
    base, page = reader_browser
    page.set_viewport_size({"width": 320, "height": 800})
    page.goto(base + "/library?tab=recent")
    held = []
    previews = []
    page.on("request", lambda r: previews.append(r) if urlsplit(r.url).path == API + "/preview" else None)
    page.route("**/static/js/audiobooks.js", lambda route: held.append(route))
    raw = (SAMPLES / "harbour.m4b").read_bytes()
    try:
        # Arm the native chooser before navigation so interception is ready for Enter.
        with page.expect_file_chooser() as chooser:
            with page.expect_request("**/static/js/audiobooks.js"):
                page.get_by_role("link", name="导入有声书").click()
            picker = page.get_by_label("选择 MP3 或 M4B")
            picker.focus()
            if not selected_early:
                held.pop().continue_()
                page.wait_for_load_state()
                expect(picker).to_be_focused()
            page.keyboard.press("Enter")
        chooser.value.set_files({"name": "海港手记.m4b", "mimeType": "audio/mp4", "buffer": raw})
    finally:
        for route in held:
            route.continue_()
    expect(page.locator("#audio-import-status")).to_contain_text("等待确认")
    assert len(previews) == 1
    assert page.request.get(base + API).json()["books"] == []


@pytest.mark.parametrize(
    "fmt,delay,expected", [("m4b", 12, 6.0), ("m4b", 180, 3.25), ("mp3", 180, 2.2)]
)
def test_resume_uses_actual_media_clock(
    reader_browser, shelf, monkeypatch, fmt, delay, expected
):
    from types import SimpleNamespace
    from server import audiobooks
    from test_audiobooks import commit, stage

    base, page = reader_browser
    client, _ = shelf
    filename = "harbour." + fmt
    key = commit(
        client, stage(client, filename, (SAMPLES / filename).read_bytes()).json["token"]
    ).json["book"]["id"]
    url = API + "/" + key
    clock = [2_000_000_000]
    monkeypatch.setattr(audiobooks, "time", SimpleNamespace(time=lambda: clock[0]))
    saved = client.post(
        url + "/progress",
        json={"revision": 0, "position_ms": 7200, "speed": 1, "paused": True},
    ).json["book"]
    clock[0] += delay
    page.goto(base + "/audiobooks/" + key)
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    expect(page.get_by_label("续听时回听")).to_have_value("0")
    page.get_by_label("续听时回听").select_option("5000")
    page.reload()
    expect(page.get_by_label("续听时回听")).to_have_value("5000")
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    assert client.get(url).json["book"] == saved
    page.evaluate(
        "audio.addEventListener('playing', () => {window.firstSample = audio.currentTime}, {once:true})"
    )
    page.get_by_role("button", name="播放", exact=True).click()
    page.wait_for_function(
        "Number.isFinite(window.firstSample) && !audio.paused && audio.currentTime > firstSample + .2"
    )
    assert abs(page.evaluate("firstSample") - expected) < 0.15
    with page.expect_response(lambda r: r.url.endswith("/progress") and r.ok):
        page.get_by_role("button", name="暂停").click()
    clock_ms = page.locator("audio").evaluate("a=>Math.round(a.currentTime * 1000)")
    assert abs(client.get(url).json["book"]["position_ms"] - clock_ms) < 5
    assert decoded_audio(page)["rms"] > 0.03


def test_resume_rejects_stale_view_and_preserves_manual_start(reader_browser, shelf):
    from test_audiobooks import commit, stage

    base, page = reader_browser
    client, _ = shelf
    name = "harbour.m4b"
    key = commit(
        client, stage(client, name, (SAMPLES / name).read_bytes()).json["token"]
    ).json["book"]["id"]
    path = API + "/" + key
    page.goto(base + "/audiobooks/" + key)
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    page.get_by_label("续听时回听").select_option("15000")
    assert (
        client.post(
            path + "/progress",
            json={"revision": 0, "position_ms": 7200, "speed": 1, "paused": True},
        ).status_code
        == 200
    )
    page.get_by_role("button", name="播放", exact=True).click()
    expect(page.locator("#message")).to_contain_text("已在别处更新")
    assert page.locator("audio").evaluate("a=>a.paused")
    page.get_by_role("button", name="重新载入续听位置").click()
    expect(page.get_by_role("status").filter(has_text="开始收听")).to_be_visible()
    claims = []
    page.on(
        "request", lambda r: claims.append(r.url) if r.url.endswith("/resume") else None
    )
    with page.expect_response(lambda r: r.url.endswith("/progress") and r.ok):
        page.get_by_role("slider").press("ArrowLeft")
    assert client.get(path).json["book"]["position_ms"] == 2200
    page.evaluate(
        "audio.addEventListener('playing', () => {window.firstSample = audio.currentTime}, {once:true})"
    )
    page.get_by_role("button", name="播放", exact=True).click()
    page.wait_for_function(
        "Number.isFinite(window.firstSample) && !audio.paused && audio.currentTime > window.firstSample + .12"
    )
    assert abs(page.evaluate("firstSample") - 2.2) < 0.12
    assert claims == []


def test_failed_resume_keeps_stored_position_and_duplicate_clicks_claim_once(
    reader_browser, shelf, monkeypatch
):
    from types import SimpleNamespace
    from server import audiobooks
    from test_audiobooks import commit, stage

    base, page = reader_browser
    client, _ = shelf
    filename = "harbour.m4b"
    raw = (SAMPLES / filename).read_bytes()
    key = commit(client, stage(client, filename, raw).json["token"]).json["book"]["id"]
    path = API + "/" + key
    now = [2_000_000_000]
    monkeypatch.setattr(audiobooks, "time", SimpleNamespace(time=lambda: now[0]))
    assert (
        client.post(
            path + "/progress",
            json={"revision": 0, "position_ms": 7200, "speed": 1, "paused": True},
        ).status_code
        == 200
    )
    now[0] += 600
    page.goto(base + "/audiobooks/" + key)
    expect(page.locator("#message")).to_contain_text("开始收听")
    page.get_by_label("续听时回听").select_option("5000")
    page.evaluate("""() => {
      const audio = document.querySelector('audio');
      audio.play = async () => { throw new Error('测试解码器暂不可用') };
    }""")
    claims = []
    page.on(
        "request", lambda r: claims.append(r.url) if r.url.endswith("/resume") else None
    )
    page.locator("#play").evaluate("btn => { btn.click(); btn.click(); }")
    expect(page.locator("#message")).to_contain_text("无法播放")
    page.wait_for_function(
        "audio.paused && !audio.seeking && Math.abs(audio.currentTime - 7.2) < .001"
    )
    assert len(claims) == 1 and client.get(path).json["book"]["position_ms"] == 7200
    page.evaluate("delete audio.play")
    page.get_by_role("button", name="播放", exact=True).click()
    page.wait_for_function("!audio.paused && audio.currentTime > 7.3")
