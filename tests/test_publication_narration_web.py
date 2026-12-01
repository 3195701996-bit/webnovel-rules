"""Real Chrome media playback in the publisher document. No media methods or clocks are mocked."""
import io
import json
import os
from pathlib import Path
from zipfile import ZipFile

import pytest
from playwright.sync_api import expect

from novel_reader_controls import reveal_reader_tools
from test_epub_narration import narrated_epub, narration as narration
from test_epub_import import illustrated_epub

PANEL = "#publication-narration"
MEDIA = PANEL + " audio"


def enter(page):
    reveal_reader_tools(page)
    page.get_by_role("button", name="朗读", exact=True).click()
    page.get_by_role("button", name="同步旁白", exact=True).click()
    expect(page.get_by_role("dialog", name="同步旁白")).to_be_visible()


def target(page):
    return page.frame_locator("#publisher-layout iframe:not([aria-hidden])").locator("[data-reader-speaking]")


def screenshot(page, name):
    if folder := os.getenv("WR_NARRATION_SCREENSHOTS"):
        page.screenshot(path=Path(folder) / (name + ".png"))


def record_media(page):
    page.add_init_script("""window.mediaLog = [];
      for(const name of ['loadedmetadata','playing','pause','seeked','ended','error'])
        document.addEventListener(name, e => {
          if(e.target.tagName === 'AUDIO') mediaLog.push({
            name, time:e.target.currentTime, path:new URL(e.target.currentSrc || location.href).pathname});
        },true);""")


@pytest.mark.parametrize("width", [360, 1280])
def test_native_audio_clock_and_publisher_sentences(reader_browser, narration, width):
    base, page = reader_browser
    _, folder, view, _, _ = narration
    first, final = view(0), view(2)
    cues = first["cues"]
    errors, audio_responses = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: audio_responses.append((r.status,r.url))
            if "/narration/audio/" in r.url else None)
    page.set_viewport_size({"width": width, "height": 740})
    record_media(page)
    # Open an already imported EPUB through its normal detail and reader controls.
    page.goto(f"{base}/novel_detail?key={folder.name}&catalog=local")
    page.locator("#read-btn").click()
    expect(page.locator("#paper .body")).to_be_visible()
    enter(page)
    choice = page.get_by_role("combobox", name="旁白句段", exact=True)
    expect(choice).to_have_value(cues[0]["id"])
    expect(target(page)).to_have_text("潮水上涨。")
    expect(page.locator(PANEL + " [data-report]")).to_contain_text("已略过 4")
    original = page.locator(MEDIA)
    original.evaluate("""async media => {
      const ctx = new AudioContext();
      const analyzer = ctx.createAnalyser(), source = ctx.createMediaElementSource(media);
      source.connect(analyzer); analyzer.connect(ctx.destination);
      window.signalRms = () => {
        const wave = new Float32Array(analyzer.fftSize);
        analyzer.getFloatTimeDomainData(wave);
        return Math.sqrt(wave.reduce((sum, x) => sum + x*x, 0) / wave.length);
      };
      await ctx.resume();
    }""")
    page.get_by_role("button", name="播放旁白").click()
    page.wait_for_function("document.querySelector('#publication-narration audio').currentTime > 0.10 && signalRms() > 0.02")
    page.get_by_role("button", name="暂停旁白").click()
    t = original.evaluate("a => a.currentTime")
    assert 0 < t < .7
    page.wait_for_timeout(240)
    assert original.evaluate("a => a.paused && a.currentTime") == t
    expect(target(page)).to_have_text("潮水上涨。")
    page.get_by_role("button", name="继续旁白").click()
    expect(target(page)).to_have_text("浮标摇动。")
    expect(choice).to_have_value(cues[1]["id"])
    # Click a different original span, then the second one. Observe the seek on
    # the browser's actual loaded track, including its nonzero SMIL clip start.
    frame = page.frame_locator("#publisher-layout iframe:not([aria-hidden])")
    frame.get_by_text("潮水上涨。", exact=True).click()
    expect(target(page)).to_have_text("潮水上涨。")
    frame.get_by_text("浮标摇动。", exact=True).click()
    expect(target(page)).to_have_text("浮标摇动。")
    page.wait_for_function("mediaLog.some(e => e.name === 'seeked' && Math.abs(e.time - .7) < .12)")
    screenshot(page, f"原书句段-{width}")
    expect(target(page)).to_have_text("潮水退去。")
    assert page.locator(MEDIA).evaluate("a => new URL(a.currentSrc).pathname") == cues[2]["src"]
    expect(choice).to_have_value(cues[2]["id"])
    expect(target(page)).to_have_text("最后一声潮音。")
    expect(choice).to_have_value(final["cues"][0]["id"])
    expect(page.locator(PANEL + " [data-report]")).to_contain_text("播放完毕")
    events = page.evaluate("mediaLog")
    assert any(e["name"] == "ended" and 1.96 <= e["time"] <= 2.05 for e in events)
    assert {path for _, path in audio_responses} == {base + c["src"] for c in cues}
    assert any(status == 206 for status, _ in audio_responses)
    if dest := os.getenv("WR_NARRATION_SCREENSHOTS"):
        log = {"width": width, "native_events": events, "paused_seconds": t, "audio_http": audio_responses}
        (Path(dest) / f"媒体事件-{width}.json").write_text(json.dumps(log, indent=2))
    assert not errors
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_resume_in_split_document_and_changed_original(reader_browser, narration):
    base, page = reader_browser
    _, folder, view, _, _ = narration
    parts = view(1)
    page.goto(f"{base}/reader/{folder.name}?ch=2")
    expect(page.locator("#paper .body")).to_be_visible()
    enter(page)
    expect(target(page)).to_have_text("潮水退去。")
    page.get_by_role("button", name="播放旁白").click()
    page.wait_for_function("document.querySelector('#publication-narration audio').currentTime > .22")
    page.get_by_role("button", name="暂停旁白").click()
    paused = page.locator(MEDIA).evaluate("a => a.currentTime")
    dialog = page.get_by_role("dialog", name="同步旁白")
    dialog.get_by_role("button", name="关闭", exact=True).click()
    page.reload()
    expect(page.locator("#paper .body")).to_be_visible()
    enter(page)
    expect(target(page)).to_have_text("潮水退去。")
    expect(page.get_by_role("combobox", name="旁白句段", exact=True)).to_have_value(parts["cues"][2]["id"])
    page.wait_for_function("document.querySelector('#publication-narration audio').readyState >= 1")
    assert page.locator(MEDIA).evaluate("a => a.paused && a.currentTime") == pytest.approx(paused, abs=.035)
    dialog.get_by_role("button", name="关闭", exact=True).click()
    (folder / "original.epub").write_bytes(b"replaced test original")
    enter(page)
    expect(dialog.locator("[data-retry]")).to_be_visible()
    expect(page.locator(PANEL + " [data-play]")).to_be_disabled()
    expect(page.locator(MEDIA)).to_have_count(0)


def test_without_smil_and_media_decode_error(reader_browser, narration):
    base, page = reader_browser
    client, folder, _, _, _ = narration
    plain = client.post("/api/books/import?filename=静默版.epub", data=illustrated_epub()).json["key"]
    page.goto(f"{base}/reader/{plain}?ch=1")
    expect(page.locator("#paper .body")).to_be_visible()
    enter(page)
    expect(page.locator(PANEL + " [data-report]")).to_have_text("这部分没有可播放的同步旁白。")
    expect(page.locator(MEDIA)).to_have_count(0)
    page.goto(f"{base}/reader/{folder.name}?ch=1")
    expect(page.locator("#paper .body")).to_be_visible()
    page.route("**/narration/audio/*", lambda route: route.fulfill(content_type="audio/wav", body=b"bad track"))
    enter(page)
    expect(page.locator(PANEL + " [data-report]")).to_contain_text("解码失败")
    expect(page.locator(MEDIA)).to_have_count(0)


def test_silent_opening_can_choose_narrated_chapter_and_return_to_it(reader_browser, narration):
    base, page = reader_browser
    client, _, _, _, _ = narration
    raw, _ = narrated_epub()
    rewritten = io.BytesIO()
    with ZipFile(io.BytesIO(raw)) as source, ZipFile(rewritten, "w") as result:
        for name in source.namelist():
            data = source.read(name)
            if name == "Book/book.opf":
                data = data.replace(b' media-overlay="sm"', b'')
            result.writestr(name, data)
    key = client.post("/api/books/import?filename=前言.epub", data=rewritten.getvalue()).json["key"]
    end = client.get(f"/api/books/{key}").json["chapters"][-1]
    page.set_viewport_size({"width": 320, "height": 580})
    page.goto(f"{base}/reader/{key}?ch=1")
    expect(page.locator("#paper .body")).to_be_visible()
    enter(page)
    expect(page.locator(PANEL + " [data-report]")).to_contain_text("没有可播放")
    assert page.locator(PANEL).evaluate("p => p.scrollWidth <= p.clientWidth")
    page.get_by_label("其他章节").select_option(end["url"])
    page.get_by_role("button", name="查看旁白").click()
    expect(target(page)).to_have_text("最后一声潮音。")
    page.get_by_role("button", name="播放旁白").click()
    page.wait_for_function("document.querySelector('#publication-narration audio').currentTime > .65")
    page.get_by_role("button", name="暂停旁白").click()
    paused = page.locator(MEDIA).evaluate("a => a.currentTime")
    page.get_by_role("dialog", name="同步旁白").get_by_role("button", name="关闭", exact=True).click()
    page.reload()
    expect(page.locator("#paper .body")).to_be_visible()
    enter(page)
    page.get_by_role("button", name="回到停听处").click()
    expect(target(page)).to_have_text("最后一声潮音。")
    page.wait_for_function("document.querySelector('#publication-narration audio').readyState >= 2")
    assert page.locator(MEDIA).evaluate("a => a.paused && a.currentTime") == pytest.approx(paused, abs=.035)
