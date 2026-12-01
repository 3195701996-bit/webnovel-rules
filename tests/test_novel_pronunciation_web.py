"""Pronunciation affects synthesis only, including previews and long utterances."""
import os

import pytest
from test_novel_speech_web import ENGINE, controls, count, event, last_text

expect = pytest.importorskip("playwright.sync_api").expect
LINE = "单雄信来到单县。"
TEXT = ("第一章 来访\n" + LINE + "\n第二章 返程\n雨停了。").encode()


@pytest.fixture
def editions(tmp_path, reader_browser, monkeypatch):
    from server import novel_api, state

    base, page = reader_browser
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    keys = []
    for content in [TEXT, TEXT + "增订版校记。".encode()]:
        result = page.request.post(base + "/api/books/import", params={"filename": "地方行记.txt"},
                                   data=content, headers={"Content-Type": "text/plain"})
        assert result.status == 201, result.text()
        keys.append(result.json()["key"])
    return base, page, keys


def panel_for(base, page, key):
    page.goto(base + "/reader/" + key + "?ch=1")
    expect(page.locator("#paper .body")).to_contain_text(LINE)
    panel = controls(page)
    panel.locator("summary", has_text="本书发音").click()
    return panel


def add(panel, source, pronunciation):
    panel.get_by_label("正文中显示的词").fill(source)
    panel.get_by_label("读作", exact=True).fill(pronunciation)
    panel.get_by_role("button", name="添加规则").click()
    expect(panel.locator("#pronunciation-list li").filter(has_text=f"{source} → {pronunciation}")).to_have_count(1)


@pytest.mark.parametrize("width", [320, 1280])
def test_sample_real_reading_search_export_and_edition_scope(editions, width):
    base, page, (key, other) = editions
    page.add_init_script(ENGINE)
    page.set_viewport_size({"width": width, "height": 820})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    api = base + "/api/books/" + key
    initial = page.request.get(api + "/txt")
    assert initial.ok and LINE in initial.body().decode("utf-8-sig")
    panel = panel_for(base, page, key)
    add(panel, "单", "山")
    add(panel, "单雄信", "善雄信")
    add(panel, "善", "好")
    assert panel.evaluate("p => p.scrollWidth <= p.clientWidth")
    assert count(page) == 0
    panel.get_by_label("试读例句").fill("单雄信和单。")
    panel.get_by_role("button", name="试听例句").click()
    assert last_text(page) == "善雄信和山。"
    event(page, "start")
    event(page, "end")
    expect(panel.locator("[data-sample-status]")).to_have_text("试听结束。")
    assert count(page) == 1
    assert page.evaluate("key=>localStorage.getItem('novel-speech-position:1:'+key)", key) is None

    panel.locator("[data-play]").click()
    assert last_text(page) == "善雄信来到山县。"
    event(page, "start")
    saved = page.evaluate("key=>JSON.parse(localStorage.getItem('novel-speech-position:1:'+key))", key)
    assert saved["raw"] == LINE
    panel.get_by_role("button", name="停止", exact=True).click()
    expect(panel.locator("[data-excerpt]")).to_have_text(LINE)
    assert page.request.get(api + "/text-search", params={"q": "单雄信"}).json()["items"][0]["quote"] == "单雄信"
    assert page.request.get(api + "/text-search", params={"q": "善雄信"}).json()["items"] == []
    assert page.request.get(api + "/txt").body() == initial.body()

    panel = panel_for(base, page, other)
    expect(panel.locator("#pronunciation-list li")).to_have_count(0)
    panel = panel_for(base, page, key)
    one = panel.locator("#pronunciation-list li").filter(has_text="单雄信 →")
    one.get_by_role("button", name="编辑").click()
    panel.get_by_label("读作", exact=True).fill("禅雄信")
    panel.get_by_role("button", name="保存修改").click()
    expect(one).to_contain_text("禅雄信")
    one.get_by_role("checkbox").uncheck()
    panel.get_by_role("button", name="试听例句").click()
    assert last_text(page) == "山雄信来到山县。"
    event(page, "start")
    event(page, "end")
    one.get_by_role("button", name="移除").click()
    expect(one).to_have_count(0)
    panel.get_by_label("启用本书发音规则").uncheck()
    panel.get_by_role("button", name="试听例句").click()
    assert last_text(page) == LINE
    assert not errors


@pytest.mark.skipif(os.getenv("WR_TEST_NATIVE_SPEECH") != "1", reason="opt-in system speech")
def test_sample_with_real_local_voice(editions):
    base, runner, (key, _) = editions
    with runner.context.browser.browser_type.launch(channel="chrome", headless=False,
                                                    ignore_default_args=["--mute-audio"]) as browser:
        page = browser.new_page()
        page.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
        panel = panel_for(base, page, key)
        add(panel, "单雄信", "善雄信")
        expect(panel.locator("[data-voice] option:checked")).to_contain_text("本机")
        page.evaluate("""() => {
            const synth = window.speechSynthesis, speak = synth.speak.bind(synth);
            synth.speak = utterance => { window.lastSystemUtterance = utterance.text; speak(utterance); };
        }""")
        panel.get_by_role("button", name="试听例句").click()
        expect(panel.locator("[data-sample-status]")).to_have_text("正在试听例句。")
        assert page.evaluate("window.lastSystemUtterance") == "善雄信来到单县。"
        expect(panel.locator("[data-sample-status]")).to_have_text("试听结束。", timeout=20000)
        expect(panel.locator("[data-position]")).to_contain_text("第 1 段")
        assert not page.evaluate("speechSynthesis.speaking")


def test_long_sample_chunks_and_cancelled_callbacks_do_not_start_the_book(editions):
    base, page, (key, _) = editions
    page.add_init_script(ENGINE)
    panel = panel_for(base, page, key)
    expanded = "🧭" * 19 + "复核"
    add(panel, "桩", expanded)
    sample = ("甲桩" * 8) + "。"
    panel.get_by_label("试读例句").fill(sample)
    panel.get_by_role("button", name="试听例句").click()
    pieces = []
    while True:
        pieces.append(last_text(page))
        assert len(pieces) < 5
        before = count(page)
        event(page, "start")
        event(page, "end")
        if count(page) == before:
            break
    assert "".join(pieces) == sample.replace("桩", expanded)
    assert len(pieces) > 1
    expect(panel.locator("[data-sample-status]")).to_have_text("试听结束。")

    panel.get_by_role("button", name="试听例句").click()
    old = count(page) - 1
    event(page, "start")
    panel.get_by_label("启用本书发音规则").uncheck()
    panel.locator("[data-play]").click()
    assert last_text(page) == LINE
    before = count(page)
    event(page, "end", index=old)
    assert count(page) == before
    event(page, "start")
    expect(panel.locator("[data-play]")).to_have_text("暂停")
