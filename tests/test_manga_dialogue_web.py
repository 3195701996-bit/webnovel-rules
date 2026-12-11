"""Read an imported page through the real reader. Local audible verification is opt-in."""

import hashlib
import os
from pathlib import Path
import shutil
from urllib.parse import parse_qs, urlsplit

import pytest
import test_manga_guided_web as guide
from test_manga_dialogue import balloon_page

open_comic = guide.open_comic
expect = pytest.importorskip("playwright.sync_api").expect


def open_dialog(page):
    guide.settings(page)
    page.get_by_role("button", name="对白气泡").click()
    return page.get_by_role("dialog", name="对白气泡")


def test_real_ocr_navigate_close_and_retry(open_comic):
    if not shutil.which("tesseract"):
        pytest.skip("requires host Tesseract")
    raw = balloon_page()
    page, reqs = open_comic("paged", 320, [raw, raw])
    url = page.locator("#manga-page-0").evaluate("img=>img.currentSrc")
    dlg = open_dialog(page)
    expect(dlg.locator("[data-text]")).to_have_text("Harbor lights", timeout=20000)
    dlg.get_by_role("button", name="下一处").click()
    expect(dlg.locator("[data-text]")).to_have_text("Silver moon")
    dlg.get_by_role("button", name="上一处").click()
    expect(dlg.locator("[data-text]")).to_have_text("Harbor lights")
    page.keyboard.press("Escape")
    expect(dlg).to_be_hidden()
    assert (
        page.evaluate("_pageIdx") == 0
        and page.locator("#manga-page-0").evaluate("img=>img.currentSrc") == url
    )
    assert len([r for r in reqs if r.url == url]) == 1
    page.route(
        "**/api/manga/dialogue?*",
        lambda route: route.fulfill(
            status=503, json=dict(ok=False, error="识别器暂时不可用")
        ),
    )
    with page.expect_response(lambda r: "/api/manga/dialogue?" in r.url and r.status == 503,
                              timeout=20000) as unavailable:
        dlg = open_dialog(page)
    assert unavailable.value.status == 503
    expect(dlg.get_by_role("status")).to_contain_text("暂时不可用")
    page.unroute("**/api/manga/dialogue?*")
    # A retry performs the same real encoding and OCR as the initial request.
    # Observe that response before checking rendering; retain the initial OCR
    # budget and the unchanged five-second assertion for the rendered text.
    with page.expect_response(lambda r: "/api/manga/dialogue?" in r.url and r.status == 200,
                              timeout=20000) as recognized:
        dlg.get_by_role("button", name="重新识别").click()
    assert recognized.value.json()["items"][0]["text"] == "Harbor lights"
    expect(dlg.locator("[data-text]")).to_have_text("Harbor lights")


@pytest.mark.skipif(
    not os.getenv("WR_DIALOGUE_QA_PAGE"),
    reason="opt-in published page and audible local Chrome",
)
def test_published_pixels_and_native_speech_callbacks(open_comic):
    art = Path(os.environ["WR_DIALOGUE_QA_PAGE"])
    raw = art.read_bytes()
    assert (
        hashlib.sha256(raw).hexdigest()
        == "7696832a48b3cd75a2c8faef7827e0abe69cce987b28aea6a60865955f0ed803"
    )
    runner, _ = open_comic("paged", 1000, [raw, raw])
    browser = runner.context.browser.browser_type.launch(
        channel="chrome", headless=False, ignore_default_args=["--mute-audio"]
    )
    with browser:
        page = browser.new_page()
        origin = runner.url.split("/manga_reader?")[0] + "/"
        page.route(
            "**/*",
            lambda r: r.continue_() if r.request.url.startswith(origin) else r.abort(),
        )
        page.add_init_script("""window.events=[];
          const speak=SpeechSynthesis.prototype.speak;
          SpeechSynthesis.prototype.speak=function(utterance){
            for(const type of ['start','end','error']) utterance.addEventListener(type,() => events.push([type,utterance.text,utterance.voice.localService]));
            return speak.call(this,utterance);
          };""")
        page.goto(runner.url)
        page.wait_for_function(
            "document.querySelector('#manga-page-0')?.naturalWidth>0 && !loading"
        )
        dlg = open_dialog(page)
        expect(dlg.locator("[data-position]")).to_contain_text("1 / 2", timeout=20000)
        first = dlg.locator("[data-text]").inner_text()
        assert "perfect" in first.lower()
        small = dlg.locator("canvas").evaluate("c=>[c.width,c.height]")
        dlg.get_by_role("button", name="查看整页").click()
        full = dlg.locator("canvas").evaluate("c=>[c.width,c.height]")
        assert all(a < b for a, b in zip(small, full))
        dlg.get_by_role("button", name="放大对白").click()
        dlg.get_by_role("button", name="下一处").click()
        second = dlg.locator("[data-text]").inner_text()
        assert "think" in second.lower()
        page.screenshot(path=str(art.parent / "web-dialogue.png"))
        dlg.get_by_role("button", name="上一处").click()
        dlg.get_by_role("button", name="从此朗读").click()
        expect(dlg.get_by_role("status")).to_have_text("本页朗读完毕", timeout=25000)
        assert page.evaluate("events") == [
            [kind, text, True] for text in (first, second) for kind in ("start", "end")
        ]
        print("Native Chrome", browser.version, page.evaluate("events"))
        dlg.get_by_role("button", name="返回原页").click()
        assert page.evaluate("readerProgressState().current") == 1
        history = page.request.get(
            origin + "api/manga/history",
            params={
                "source": "local_cbz",
                "comic_id": parse_qs(urlsplit(page.url).query)["cid"][0],
            },
        ).json()["history"]
        assert len(history) == 1 and history[0]["pos"].endswith(" P1")
        original_url = page.locator("#manga-page-0").evaluate("img=>img.currentSrc")
        assert page.request.get(original_url).body() == raw


def test_cancel_pending_detection_then_open_next_original(open_comic):
    raw = balloon_page()
    page, _ = open_comic("paged", 900, [raw, raw])
    waiting = []

    def respond(route):
        waiting.append(route)
        if len(waiting) == 2:
            route.fulfill(json={"ok": True, "items": []})

    page.route("**/api/manga/dialogue?*", respond)
    with page.expect_request("**/api/manga/dialogue?*"):
        dlg = open_dialog(page)
    expect(dlg.get_by_role("status")).to_contain_text("正在识别")
    dlg.get_by_role("button", name="返回原页").click()
    expect(dlg).to_be_hidden()
    guide.edge(page, "right")
    page.wait_for_function(
        "_pageIdx===1 && document.querySelector('#manga-page-1')?.naturalWidth"
    )
    dlg = open_dialog(page)
    expect(dlg.get_by_role("status")).to_have_text("未识别到可读对白。")
    assert dlg.locator("[data-position]").inner_text() == "原第 2 页"
    # The first browser fetch was aborted when its dialog closed.
    waiting[0].fulfill(
        json={
            "ok": True,
            "items": [{"x": 0, "y": 0, "w": 0.1, "h": 0.1, "text": "过期"}],
        }
    )
    expect(dlg.locator("[data-text]")).to_be_empty()
    expect(dlg.get_by_role("button", name="从此朗读")).to_be_disabled()


@pytest.mark.skipif(
    not os.getenv("WR_DIALOGUE_QA_CJK_FONT"),
    reason="opt-in CJK font and host chi_sim data",
)
def test_simplified_chinese_in_reader(open_comic):
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont

    page_image = Image.new("RGB", (940, 680), "#405366")
    pen = ImageDraw.Draw(page_image)
    font = ImageFont.truetype(os.environ["WR_DIALOGUE_QA_CJK_FONT"], 54)
    labels = ["海港灯光", "月亮升起"]
    for i, label in enumerate(labels):
        x, y = 30 + i * 280, 70 + i * 275
        pen.ellipse((x, y, x + 480, y + 170), fill="white")
        pen.text((x + 110, y + 48), label, font=font, fill="black")
    buf = BytesIO()
    page_image.save(buf, "PNG")
    page, _ = open_comic("paged", 320, [buf.getvalue()])
    dlg = open_dialog(page)
    dlg.get_by_label("识别语言").select_option("zh")
    for i, label in enumerate(labels):
        if i:
            dlg.get_by_role("button", name="下一处").click()
        expect(dlg.locator("[data-text]")).to_have_text(label, timeout=20000)
