"""Exercise #051 from the reader. Only the opt-in desktop case produces sound."""
from novel_reader_controls import reveal_reader_tools
import json
import os
import time

import pytest

from test_short_chapters_web import write_book
from engine.app_utils import cache_key_of

expect = pytest.importorskip("playwright.sync_api").expect
KEY = "coastal-speech"
ROWS = [("雾航", "\n".join(f"观测记录第{i}段，航标依次亮起。" for i in range(40))),
        ("潮声", "潮落之后，石阶露出水面。\n灯塔记录了这一夜的潮声。"),
        ("未下载", None), ("隔岸", "这一章不能越过缺章自动朗读。")]
SAVED = 'novel-speech-position:1:' + KEY

ENGINE = """(() => {
  const synth = new EventTarget();
  synth.voices = [{voiceURI:'remote',name:'网络中文',lang:'zh-CN',localService:false},
                  {voiceURI:'local',name:'本地中文',lang:'zh-CN',localService:true}];
  synth.queue = []; synth.cancels = 0; synth.getVoices = () => synth.voices;
  synth.speak = u => synth.queue.push(u);
  synth.cancel = () => ++synth.cancels;
  window.voiceReads = 0;
  Object.defineProperty(window,'speechSynthesis',{get() { ++window.voiceReads; return synth; }});
  window.SpeechSynthesisUtterance = class { constructor(text) { this.text=text; } };
})();"""


@pytest.fixture
def library(tmp_path, monkeypatch, reader_browser):
    from server import novel_api, state
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    base, page = reader_browser
    state_file = write_book(tmp_path / "books", KEY, "沿岸观测", ROWS)
    write_book(tmp_path / "books", KEY + "-other", "沿岸观测", ROWS)
    return base, page, state_file


def enter(page, base, key=KEY, index=1):
    page.goto(f"{base}/reader/{key}?ch={index}")
    expect(page.locator("#paper h1")).to_have_text(ROWS[index - 1][0])


def controls(page):
    reveal_reader_tools(page)
    page.get_by_role("button", name="朗读", exact=True).click()
    panel = page.get_by_role("dialog", name="朗读")
    expect(panel).to_be_visible()
    return panel


@pytest.fixture
def reader(library):
    base, page, path = library
    page.set_default_timeout(6500)
    page.add_init_script(ENGINE)
    page.set_viewport_size(dict(width=320, height=725))
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    enter(page, base)
    yield base, page, path
    assert not errors


def event(page, name, index=-1, **data):
    page.evaluate("([name,i,data]) => speechSynthesis.queue.at(i)['on'+name](data)", [name,index,data])


def last_text(page):
    return page.evaluate("speechSynthesis.queue.at(-1).text")


def stored(page):
    return page.evaluate("key=>JSON.parse(localStorage.getItem(key))", SAVED)


def count(page):
    return page.evaluate("speechSynthesis.queue.length")


def test_visible_paragraph_controls_timer_and_races(reader, tmp_path):
    _, page, _ = reader
    assert page.evaluate("window.voiceReads") == 0
    page.locator("#paper .body p").nth(18).evaluate("p=>p.scrollIntoView({block:'start',behavior:'instant'})")
    page.wait_for_function('readerLayout.capture().paragraph > 10')
    reveal_reader_tools(page)
    expected = page.locator("#paper .body p").evaluate_all("""ps => {
        const top = Math.max(0, document.querySelector('.topbar').getBoundingClientRect().bottom);
        const bottom = document.querySelector('#chapter-dock').getBoundingClientRect().top;
        return ps.findIndex(p => {
            const r = p.getBoundingClientRect();
            return r.bottom > top && r.top < bottom;
        });
    }""")
    assert expected > 10
    panel = controls(page)
    assert count(page) == 0
    expect(panel.locator("[data-voice] option:checked")).to_have_text("本机 · 本地中文 · zh-CN")
    assert panel.evaluate("p => p.scrollWidth <= p.clientWidth && p.getBoundingClientRect().right <= innerWidth")
    page.clock.install()
    play = panel.locator("[data-play]")
    play.press("Enter")
    assert last_text(page) == ROWS[0][1].splitlines()[expected]
    expect(panel.locator("[data-status]")).to_contain_text("等待")
    assert stored(page) is None
    event(page, "start")
    expect(play).to_have_text("暂停")
    assert stored(page)["raw"] == last_text(page)
    panel.get_by_label("语速").select_option("1.5")
    assert page.evaluate("speechSynthesis.queue.at(-1).rate") == 1.5
    event(page, "end", index=0)
    event(page, "start")
    event(page, "boundary", charIndex=2)
    play.press("Enter")
    expect(play).to_have_text("继续朗读")
    play.press("Enter")
    assert last_text(page) == ROWS[0][1].splitlines()[expected][2:]
    event(page, "start")
    panel.get_by_role("button", name="下一段").press("Enter")
    event(page, "start")
    assert stored(page)["paragraph"] == expected + 1
    panel.get_by_role("button", name="上一段").press("Enter")
    event(page, "start")
    assert stored(page)["paragraph"] == expected
    panel.get_by_label("停止时间").select_option("1")
    panel.get_by_role("button", name="设定定时").click()
    panel.get_by_role("button", name="取消定时").click()
    page.clock.fast_forward(60001)
    expect(play).to_have_text("暂停")
    panel.get_by_role("button", name="设定定时").click()
    page.screenshot(path=tmp_path/"speech-320.png")
    old_count = count(page)
    page.clock.fast_forward(60001)
    expect(panel.locator("[data-status]")).to_contain_text("定时已到")
    event(page, "end")
    assert count(page) == old_count
    play.click()
    page.clock.fast_forward(8100)
    expect(panel.locator("[data-status]")).to_contain_text("未响应")
    event(page, "start")
    expect(play).to_have_text("开始朗读")
    play.click()
    event(page, "error", error="synthesis-failed")
    expect(panel.locator("[data-status]")).to_contain_text("synthesis-failed")
    play.click()
    event(page, "start")
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)
    expect(page.locator("#speech-open")).to_be_focused()
    old_count = count(page)
    event(page, "end")
    assert count(page) == old_count


def test_full_screen_illustration_does_not_speak_offscreen_text(reader):
    from io import BytesIO
    from PIL import Image
    from engine.epub_assets import raster_info

    base, page, path = reader
    file = write_book(path.parent.parent, "shore-plate", "岸线图", [("测绘图", "〔插图 12〕\n图后的测量记录。")])
    data = json.loads(file.read_text(encoding="utf-8"))
    buffer = BytesIO()
    Image.new("RGB", (240, 1600), "navy").save(buffer, "PNG")
    png = buffer.getvalue()
    filename, w, h = raster_info(png, "岸线.png")
    (file.parent / "assets" / filename).write_bytes(png)
    data["chapters"][0]["images"]["〔插图 12〕"].update(file=filename, width=w, height=h)
    file.write_text(json.dumps(data), encoding="utf-8")
    page.goto(base + "/reader/shore-plate?ch=1")
    picture = page.locator("#paper .body img")
    picture.evaluate("img=>img.scrollIntoView({block:'center',behavior:'instant'})")
    expect(page.get_by_text("图后的测量记录。", exact=True)).not_to_be_in_viewport()
    panel = controls(page)
    expect(panel.locator("[data-play]")).to_be_disabled()
    expect(panel.locator("[data-position]")).to_contain_text("没有可朗读的本地段落")
    assert count(page) == 0


def test_paged_visible_text_and_original_anchor(reader):
    _, page, _ = reader
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置", exact=True).click()
    page.locator("#novel-alias-summary").click()
    page.get_by_label("原文名称").fill("航标")
    page.get_by_label("显示名称").fill("海岸信号灯")
    page.get_by_role("button", name="添加规则").click()
    expect(page.locator("#paper .body p").first).to_contain_text("海岸信号灯")
    page.get_by_label("阅读方式").select_option("paged")
    page.keyboard.press("Escape")
    page.get_by_role("button", name="下一屏", exact=True).click()
    expected = page.locator("#paper .body p").evaluate_all("""ps => {
        const f = ps[0].closest('.reader-flow').getBoundingClientRect();
        return ps.findIndex(p => [...p.getClientRects()].some(r =>
          r.right > f.left + 1 && r.left < f.right - 1 && r.bottom > f.top));
    }""")
    assert expected > 0
    panel = controls(page)
    panel.locator("[data-play]").click()
    event(page, "start")
    raw = ROWS[0][1].splitlines()[expected]
    assert stored(page)["raw"] == raw and last_text(page) == raw.replace("航标", "海岸信号灯")
    page.set_viewport_size(dict(width=844, height=390))
    expect(panel.locator("[data-play]")).to_have_text("暂停")
    expect(panel.get_by_role("button", name="停止", exact=True)).to_be_in_viewport()
    panel.get_by_role("button", name="停止", exact=True).press("Enter")


def test_stop_position_reopen_revision_duplicates_and_edition(reader):
    base, page, path = reader
    panel = controls(page)
    panel.get_by_role("button", name="下一段").click()
    panel.get_by_role("button", name="开始朗读").click()
    event(page, "start")
    saved = stored(page)
    panel.get_by_role("button", name="停止", exact=True).click()
    enter(page, base, KEY + "-other")
    expect(controls(page).get_by_role("button", name="回到上次停读段")).to_have_count(0)
    enter(page, base, index=2)
    controls(page).get_by_role("button", name="回到上次停读段").click()
    expect(panel.locator("[data-status]")).to_contain_text("已回到")
    expect(panel.locator("blockquote")).to_have_text(saved["raw"])
    assert count(page) == 0
    file = path.parent / (cache_key_of(saved["url"]) + ".cache")
    file.write_text(saved["raw"] + "\n新插入的行\n" + saved["raw"], encoding="utf-8")
    enter(page, base, index=2)
    controls(page).get_by_role("button", name="回到上次停读段").click()
    options = panel.get_by_label("核对本章原文")
    expect(options.locator("option")).to_have_count(3)
    expect(panel.get_by_role("button", name="开始朗读")).to_be_disabled()
    assert stored(page) == saved
    expect(page.locator("#paper h1")).to_have_text("潮声")
    options.select_option("2")
    file.write_text(file.read_text(encoding="utf-8") + "\n另一次校订。", encoding="utf-8")
    panel.get_by_role("button", name="确认停读段").press("Enter")
    expect(panel.locator("[data-status]")).to_contain_text("核对期间")
    expect(page.locator("#paper h1")).to_have_text("潮声")
    assert stored(page) == saved
    panel.get_by_role("button", name="回到上次停读段").press("Enter")
    expect(options).to_have_value("")
    options.select_option("2")
    panel.get_by_role("button", name="确认停读段").press("Enter")
    expect(panel.locator("[data-status]")).to_contain_text("已确认")
    assert count(page) == 0 and stored(page)["paragraph"] == 2
    assert stored(page)["revision"] != saved["revision"]
    catalog = json.loads(path.read_text(encoding="utf-8"))
    one, two, gap, other = catalog["chapters"]
    catalog["chapters"] = [two, gap, one, other]
    path.write_text(json.dumps(catalog), encoding="utf-8")
    page.goto(f"{base}/reader/{KEY}?ch=1")
    expect(page.locator("#paper h1")).to_have_text("潮声")
    controls(page).get_by_role("button", name="回到上次停读段").click()
    expect(options.locator("option")).to_have_count(3)
    expect(page.locator("#paper h1")).to_have_text("潮声")
    options.select_option("2")
    expect(panel.locator("[data-context]")).to_contain_text("新插入的行")
    panel.get_by_role("button", name="确认停读段").click()
    expect(page.locator("#paper h1")).to_have_text("雾航")
    expect(panel.locator("[data-status]")).to_contain_text("已确认")
    assert stored(page)["url"] == one["url"] and count(page) == 0


def test_adjacent_local_chapter_offline_and_gap(reader):
    base, page, _ = reader
    enter(page, base)
    page.wait_for_function("window._chCache.peek(2)?.downloaded")
    panel = controls(page)
    # Start at the last paragraph, without changing the saved reading location by script.
    page.keyboard.press("Escape")
    page.locator("#paper .body p").last.evaluate("p=>p.scrollIntoView({block:'start',behavior:'instant'})")
    panel = controls(page)
    panel.get_by_role("button", name="开始朗读").click()
    event(page, "start")
    page.context.set_offline(True)
    start = stored(page)["paragraph"]
    for i in range(start, len(ROWS[0][1].splitlines())):
        event(page, "end")
        if i + 1 < len(ROWS[0][1].splitlines()):
            event(page, "start")
    expect(page.locator("#paper h1")).to_have_text("潮声")
    event(page, "start")
    assert last_text(page) == ROWS[1][1].splitlines()[0]
    event(page, "end")
    event(page, "start")
    event(page, "end")
    expect(panel.locator("[data-status]")).to_contain_text("下一章尚未下载")
    assert stored(page)["raw"] == ROWS[1][1].splitlines()[-1]
    page.context.set_offline(False)


def test_no_voices_remote_opt_in_and_blur(reader):
    _, page, _ = reader
    page.evaluate("window.available = speechSynthesis.voices; speechSynthesis.voices=[]")
    panel = controls(page)
    expect(panel.get_by_text("未找到可用声音", exact=False)).to_be_visible()
    expect(panel.locator("[data-play]")).to_be_disabled()
    page.evaluate("speechSynthesis.voices=available.slice(0,1);speechSynthesis.dispatchEvent(new Event('voiceschanged'))")
    expect(panel.locator("[data-play]")).to_be_disabled()
    panel.get_by_label("声音", exact=True).select_option(label="联网 · 网络中文 · zh-CN")
    expect(panel.locator("[data-voice-help]")).to_contain_text("发送")
    panel.locator("[data-play]").click()
    event(page, "start")
    page.context.set_offline(True)
    expect(panel.locator("[data-status]")).to_contain_text("联网声音已停止")
    page.context.set_offline(False)
    page.evaluate("speechSynthesis.voices=available;speechSynthesis.dispatchEvent(new Event('voiceschanged'))")
    panel.get_by_label("声音", exact=True).select_option(label="本机 · 本地中文 · zh-CN")
    panel.locator("[data-play]").click()
    event(page, "start")
    page.evaluate("window.dispatchEvent(new Event('blur'))")
    expect(panel.locator("[data-status]")).to_contain_text("离开前台")
    before = count(page)
    event(page, "end")
    assert count(page) == before


def test_cancel_pending_restore_and_manual_chapter_choice(reader):
    base, page, _ = reader
    panel = controls(page)
    panel.locator("[data-play]").click()
    event(page, "start")
    first = stored(page)
    enter(page, base, index=2)
    panel = controls(page)
    held = []
    def delay(route):
        held.append((route, route.fetch()))
    page.route("**/chapter/1?chapter_url=*", delay)
    with page.expect_request("**/chapter/1?chapter_url=*"):
        panel.get_by_role("button", name="回到上次停读段").click()
    panel.get_by_role("button", name="关闭并停止").press("Enter")
    reveal_reader_tools(page)
    page.get_by_role("button", name="目录", exact=True).click()
    page.locator('#chapter-list [data-ch-idx="4"]').click()
    expect(page.locator("#paper h1")).to_have_text("隔岸")
    route, response = held.pop()
    with page.expect_event("requestfinished", predicate=lambda r: r == route.request):
        route.fulfill(response=response)
    expect(page.locator("#paper h1")).to_have_text("隔岸")
    assert stored(page) == first and count(page) == 0


def test_absent_api_keeps_reader_usable(reader):
    _, page, _ = reader
    page.evaluate("window.SpeechSynthesisUtterance = undefined")
    panel = controls(page)
    expect(panel.locator("[data-voice-help]")).to_contain_text("不支持")
    expect(panel.locator("[data-play]")).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.locator("#paper h1")).to_have_text("雾航")


@pytest.mark.skipif(os.getenv("WR_TEST_NATIVE_SPEECH") != "1", reason="opt-in audible desktop Chrome")
def test_audible_local_chrome(library):
    base, runner, state_file = library
    write_book(state_file.parent.parent, "speech-native", "本机声音核验", [("播报", "本机朗读测试，潮水已经退去。")])
    browser = runner.context.browser.browser_type.launch(channel="chrome", headless=False,
                                                          ignore_default_args=["--mute-audio"])
    with browser:
        page = browser.new_page()
        page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
        page.goto(base + "/reader/speech-native?ch=1")
        expect(page.locator("#paper h1")).to_have_text("播报")
        panel = controls(page)
        play = panel.locator("[data-play]")
        expect(play).to_be_enabled()
        label = panel.locator("[data-voice] option:checked").inner_text()
        assert label.startswith("本机")
        assert not page.evaluate("speechSynthesis.speaking")
        start = time.monotonic()
        play.click()
        expect(panel.locator("[data-status]")).to_have_text("正在朗读", timeout=10000)
        assert page.evaluate("speechSynthesis.speaking")
        expect(panel.locator("[data-status]")).to_have_text("已读到最后一章。", timeout=25000)
        elapsed = time.monotonic() - start
        assert elapsed > .5
        assert not page.evaluate("speechSynthesis.speaking")
        print(f"Native Chrome {browser.version}, {label}, start → end {elapsed:.2f}s")
        play.click()
        expect(play).to_have_text("暂停")
        play.click()
        expect(play).to_have_text("继续朗读")
        page.wait_for_function("speechSynthesis.paused || !speechSynthesis.speaking")
        print("Native paused flag:", page.evaluate("speechSynthesis.paused"))
        play.click()
        expect(play).to_have_text("暂停")
        expect(panel.locator("[data-status]")).to_have_text("已读到最后一章。", timeout=25000)
        panel.get_by_label("停止时间").select_option("1")
        panel.get_by_role("button", name="设定定时").click()
        armed = time.monotonic()
        # Use the real one-minute deadline, starting audible output just before expiry.
        page.wait_for_timeout(58000)
        play.click()
        expect(play).to_have_text("暂停")
        expect(panel.locator("[data-status]")).to_contain_text("定时已到")
        page.wait_for_function("!speechSynthesis.speaking && !speechSynthesis.pending")
        print(f"Native sleep timer stopped playback after {time.monotonic() - armed:.2f}s")
