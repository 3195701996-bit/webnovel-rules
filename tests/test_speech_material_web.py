import os
from io import BytesIO

import pytest
from test_novel_speech_segments import speech_epub
from test_novel_speech_web import ENGINE, controls, event, last_text

from engine.local_books import import_local_novel
from server import novel_api

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.mark.parametrize("width", [360, 1280])
def test_listen_to_same_original_paragraph_with_and_without_notes(reader_browser, tmp_path, monkeypatch, width):
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path))
    raw = speech_epub()
    key = import_local_novel(tmp_path, "潮位校勘.epub", BytesIO(raw))["key"]
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 780})
    page.add_init_script(ENGINE)
    page.goto(f"{base}/reader/{key}?ch=2")
    expect(page.locator("#paper h1")).to_have_text("潮汐")
    panel = controls(page)
    play = panel.locator("[data-play]")
    play.click()
    assert last_text(page) == "岸线在此。"
    event(page, "start")
    panel.locator("[data-material] summary").click()
    panel.get_by_label("页码", exact=True).check()
    play.click()
    assert last_text(page) == "岸线第 32 页在此。"
    event(page, "start")
    event(page, "end")
    assert last_text(page) == "落潮后测量。"
    event(page, "start")
    panel.get_by_label("脚注与尾注").check()
    play.click()
    assert last_text(page) == "落潮潮差即水位差。后测量。"
    event(page, "start")
    keyname = "novel-speech-position:1:" + key
    record = page.evaluate("k => JSON.parse(localStorage.getItem(k))", keyname)
    assert record["paragraph"] == 1 and record["raw"] == "落潮①后测量。"
    panel.get_by_role("button", name="关闭并停止").click()
    page.reload()
    panel = controls(page)
    panel.get_by_role("button", name="回到上次停读段").click()
    expect(panel.locator("[data-position]")).to_contain_text("第 2 段")
    panel.locator("[data-material] summary").click()
    expect(panel.get_by_label("脚注与尾注")).to_be_checked()
    panel.get_by_label("插图说明").check()
    play.click()
    assert last_text(page) == "落潮潮差即水位差。后测量。"
    event(page, "start")
    event(page, "end")
    assert last_text(page) == "标尺上的水线"
    event(page, "start")
    event(page, "end")
    assert last_text(page) == "编者原注"
    assert (tmp_path / key / "original.epub").read_bytes() == raw


def test_unavailable_semantics_can_retry_without_speaking_the_wrong_text(reader_browser, tmp_path, monkeypatch):
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path))
    key = import_local_novel(tmp_path, "潮位校勘.epub", BytesIO(speech_epub()))["key"]
    base, page = reader_browser
    page.add_init_script(ENGINE)
    mask = "**/speech-segments?*"
    page.route(mask, lambda r: r.fulfill(status=409, json={"error": "章节版本已变化"}))
    page.goto(f"{base}/reader/{key}?ch=2")
    expect(page.locator("#paper h1")).to_have_text("潮汐")
    panel = controls(page)
    expect(panel.get_by_role("alert")).to_contain_text("章节版本已变化")
    expect(panel.locator("[data-play]")).to_be_disabled()
    assert page.evaluate("speechSynthesis.queue.length") == 0
    page.unroute(mask)
    panel.get_by_role("button", name="重新读取本章标记").click()
    panel.locator("[data-play]").click()
    assert last_text(page) == "岸线在此。"


@pytest.mark.skipif(os.getenv("WR_TEST_NATIVE_SPEECH") != "1", reason="requires desktop Chrome with local speech")
def test_local_chrome_voice_completes_filtered_epub_utterances(reader_browser, tmp_path, monkeypatch):
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path))
    key = import_local_novel(tmp_path, "潮位校勘.epub", BytesIO(speech_epub()))["key"]
    base, runner = reader_browser
    with runner.context.browser.browser_type.launch(channel="chrome", headless=False) as browser:
        page = browser.new_page()
        page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
        page.add_init_script("""(() => {
          window.renderedLines = [];
          const speak = speechSynthesis.speak.bind(speechSynthesis);
          speechSynthesis.speak = u => {
            u.volume = 0;
            u.addEventListener('end', e => renderedLines.push([u.text, u.voice.localService, e.elapsedTime]));
            speak(u);
          };
        })()""")
        page.goto(f"{base}/reader/{key}?ch=2")
        expect(page.locator("#paper h1")).to_have_text("潮汐")
        panel = controls(page)
        panel.locator("[data-material] summary").click()
        panel.get_by_label("脚注与尾注").check()
        panel.get_by_label("插图说明").check()
        panel.locator("[data-play]").click()
        page.wait_for_function("renderedLines.length >= 3", timeout=45000)
        assert page.evaluate("renderedLines.slice(0,3).map(r=>r[0])") == [
            "岸线在此。", "落潮潮差即水位差。后测量。", "标尺上的水线"]
        assert page.evaluate("renderedLines.slice(0,3).every(r=>r[1])")
        panel.get_by_role("button", name="关闭并停止").click()
        page.wait_for_function("!speechSynthesis.speaking && !speechSynthesis.pending")
