"""Chrome against an isolated, locally imported survey manual."""

from novel_reader_controls import open_chapter_steps, reveal_reader_tools
from time import monotonic

import pytest
from test_epub_import import illustrated_epub

from engine.reading_time import count_lines, estimate_seconds

expect = pytest.importorskip("playwright.sync_api").expect
BOOK = "岸线复测技术记录"
LONG = "潮位" * 680 + " survey log" * 430 + " かなー측량" * 190
SHORT = "海岸 surveyor’s log 2026"
KEY = "novel_reading_pace_v1"


@pytest.fixture
def survey(reader_browser):
    base, page = reader_browser
    page.set_default_timeout(4500)
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    text = "\n".join(["第一章 沿岸测线", LONG, "归档复测图。", "第二章 仪器记录", SHORT,
                      "第三章 观测基准", "准" * 294 + " east west north south"])
    res = page.request.post(base + "/api/books/import", params={"filename": BOOK + ".txt"},
                            data=text.encode(), headers={"Content-Type": "text/plain"})
    assert res.ok, res.text()
    url = base + "/reader/" + res.json()["key"]
    yield page, url
    assert not errors


def open_chapter(page, url, idx):
    page.goto(f"{url}?ch={idx}")
    expect(page).to_have_title(["第一章 沿岸测线", "第二章 仪器记录", "第三章 观测基准"][idx - 1] + " · " + BOOK)
    expect(page.locator("#paper .body p").first).to_be_visible()


def eta(page):
    page.locator("body[data-novel-reading]").wait_for()
    reveal_reader_tools(page)
    return page.locator(".novel-eta:visible")


def assert_units(page, counts, speeds=(300, 200)):
    seconds = estimate_seconds(counts, *speeds)
    expect(eta(page)).to_have_attribute("title", f"剩余 {counts[0]} 字、{counts[1]} 词，预计 {seconds} 秒")
    expect(eta(page)).to_contain_text(f"{(seconds + 59) // 60} 分钟")


def open_pace(page):
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置", exact=True).click()
    page.get_by_role("button", name="阅读速度与校准").click()
    expect(page.locator("#pace-dialog")).to_be_visible()


def close_pace(page):
    page.get_by_role("button", name="关闭", exact=True).click()
    page.keyboard.press("Escape")
    expect(page.locator("#m-sheet")).to_be_hidden()


def stored(page):
    return page.evaluate("key => JSON.parse(localStorage.getItem(key))", KEY)


def test_units_defaults_and_shared_speed_edits(survey, tmp_path):
    page, url = survey
    open_chapter(page, url, 3)
    api = url.replace("/reader/", "/api/books/")
    identity = page.request.get(api).json()["chapters"][2]["url"]
    chapter = page.request.get(api + "/chapter/3", params={"chapter_url": identity}).json()
    assert chapter["url"] == identity and chapter["index"] == 3
    assert chapter["reading_units"] == {"cjk_chars": 294, "words": 4}
    assert_units(page, (294, 4))  # exactly 60 seconds
    expect(eta(page)).to_contain_text("估算")
    vectors = [
        ("海岸 surveyor’s log 2026", (2, 3)), ("𠮷野 港", (3, 0)),
        ("スーパー・コーヒー", (8, 0)), ("해류・潮流", (4, 0)),
        ("\u0301 re\u0301vision co\u0302te か\u3099き", (2, 2)), ("pilot's log 2026", (0, 3)),
        ("コース ﾒｰﾄﾙ かなゝ 측량 〇", (13, 0)), ("cafe\u0301 d'eau 水abc9", (1, 3)),
        ("。！？—’  / _", (0, 0)), ("a''b north_west 123", (0, 5)),
    ]
    for line, counts in vectors:
        assert count_lines([line]) == counts
        assert page.evaluate("""text => {
          const {cjk, words} = novelUnitEnds(text); return [cjk.length, words.length];
        }""", line) == list(counts)
    open_pace(page)
    cjk, words = page.get_by_role("spinbutton").all()
    expect(cjk).to_have_value("300")
    expect(words).to_have_value("200")
    for control, value in [(cjk, "49"), (words, "1501"), (cjk, "99.5")]:
        control.fill(value)
        page.get_by_role("button", name="保存速度").click()
        assert not control.evaluate("el => el.checkValidity()")
        control.fill("300" if control == cjk else "200")
    cjk.fill("50")
    words.fill("1500")
    page.get_by_role("button", name="保存速度").click()
    assert stored(page) == {"cjk_cpm": 50, "wpm": 1500}
    close_pace(page)
    assert_units(page, (294, 4), (50, 1500))
    page.reload()
    assert_units(page, (294, 4), (50, 1500))
    # A sibling tab (the duration filter uses the same key) changes one speed.
    with page.expect_popup() as popup:
        page.evaluate("window.open('/library?view=short-chapters', '_blank')")
    sibling = popup.value
    sibling.locator("summary").click()
    other_cjk, other_words = sibling.locator("#pace-form input").all()
    expect(other_cjk).to_have_value("50")
    expect(other_words).to_have_value("1500")
    other_cjk.fill("1500")
    other_words.fill("50")
    sibling.get_by_role("button", name="保存速度").click()
    assert_units(page, (294, 4), (1500, 50))
    sibling.close()
    page.screenshot(path=tmp_path / "desktop.png")


def test_legacy_chapter_and_invalid_stored_pace(survey):
    page, url = survey
    page.add_init_script("""localStorage.setItem('novel_reading_pace_v1',
      JSON.stringify({cjk_cpm:0,wpm:150,sampled:{cjk_cpm:0,wpm:200}}))""")
    # Simulate a chapter in the previous format. A registered image marker
    # stays excluded even when its file metadata is too old to render an image.
    def legacy(route):
        chapter = route.fetch().json()
        chapter.pop("reading_units", None)
        chapter.pop("skip_title", None)
        chapter.update(name="潮位", content="潮位\n〔测站图〕\n海岸 surveyor’s log 2026\n潮位",
                       images={"〔测站图〕": {}})
        route.fulfill(json=chapter)

    page.route("**/chapter/2", legacy)
    page.goto(url + "?ch=2")
    expect(page.locator("#paper h1")).to_have_text("潮位")
    assert_units(page, (4, 3), (300, 150))
    expect(eta(page)).to_contain_text("估算")
    expect(page.locator("#paper .body p")).to_have_count(3)


@pytest.mark.parametrize("return_from", [1, 3], ids=["cached-bookmark", "distant-bookmark"])
def test_two_minute_epub_keeps_heading_and_plate_bookmark_indices(reader_browser, return_from):
    base, page = reader_browser
    title = "沿岸水准复测"
    numbered = "01、沿岸 水准复测"
    marker = "〔外部插图未收录：测站断面 A2〕"
    first = "测距" * 150
    last = "核验图注〔插图〕。" + "基线封闭复核" * 48
    assert count_lines([first, title, last]) == (600, 0)
    raw = illustrated_epub(extra={
        "Book/toc": '<html xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc">'
                    f'<a href="t.xhtml">{title}</a><a href="end.xhtml#log">测站日志</a>'
                    '<a href="end.xhtml#archive">仪器归档</a></nav></body></html>',
        "Book/t.xhtml": f'<html><body><h1>{title}</h1><p>{numbered}</p><p>{title}</p><p>{first}</p>'
                        '<img src="https://survey.invalid/plate.png" alt="测站断面 A2"/>'
                        f'<p>{title}</p><p>{last}</p></body></html>',
        "Book/end.xhtml": '<html><body><h1 id="log">测站日志</h1><p>复核测站坐标。</p>'
                          '<h2 id="archive">仪器归档</h2><p>归档仪器检定记录。</p></body></html>',
    })
    res = page.request.post(base + "/api/books/import", params={"filename": title + ".epub"}, data=raw)
    assert res.ok, res.text()
    key = res.json()["key"]
    api = base + "/api/books/" + key
    chapter = page.request.get(api + "/chapter/1").json()
    assert chapter["unavailable_images"] == [marker]
    assert chapter["reading_units"] == {"cjk_chars": 600, "words": 0}

    page.set_viewport_size({"width": 900, "height": 430})
    page.goto(base + "/reader/" + key + "?ch=1")
    paragraphs = page.locator("#paper .body > p")
    expect(paragraphs).to_have_text([numbered, title, first, marker, title, last])
    expect(eta(page)).to_have_attribute("title", "剩余 600 字、0 词，预计 120 秒")
    expect(eta(page)).to_have_text("估算剩余 2 分钟")
    for index, cjk in [(1, 600), (2, 600), (3, 300), (4, 300), (5, 294)]:
        paragraphs.nth(index).evaluate("""p => {
          const edge = document.querySelector('.topbar').getBoundingClientRect().bottom;
          window.scrollBy({top:p.getBoundingClientRect().top - edge - 1, behavior:'instant'});
        }""")
        assert_units(page, (cjk, 0))

    page.get_by_role("button", name="书签与正文查找").click()
    dialog = page.get_by_role("dialog", name="书签与正文查找")
    dialog.get_by_role("button", name="为当前段落加书签").click()
    expect(dialog.locator("li strong")).to_have_text(title + " · 第 6 段")
    bookmark, = page.request.get(api + "/bookmarks").json()["items"]
    assert bookmark["paragraph"] == 5 and bookmark["quote"].startswith("核验图注")
    page.goto(f"{base}/reader/{key}?ch={return_from}")
    expect(page.locator("#paper h1")).to_have_text(title if return_from == 1 else "仪器归档")
    if return_from == 1:
        # The bookmark still opens with its cached plate list if metadata revalidation fails.
        page.route(f"**/api/books/{key}/chapter/1?chapter_url=*", lambda route: route.abort())
    page.get_by_role("button", name="书签与正文查找").click()
    dialog.get_by_role("button", name="从这里阅读").click()
    expect(paragraphs.nth(5).locator("mark")).to_have_text(bookmark["quote"])
    page.evaluate("window.scrollTo({top:0, behavior:'instant'})")
    assert_units(page, (600, 0))


def unread_from_visible_line(page):
    # Independent oracle: walk character rectangles in document order. No
    # layout percentage, app anchor or JS tokenizer is used for the expectation.
    offset = page.locator("#paper .body p").first.evaluate("""p => {
      const flow = p.closest('.reader-flow').getBoundingClientRect();
      const bar = document.querySelector('.topbar');
      const top = getComputedStyle(bar).position === 'sticky' ? bar.getBoundingClientRect().bottom : 0;
      const paged = p.closest('#paper').classList.contains('paged');
      const node = p.firstChild, range = new Range();
      for (let i=0; i<node.length; i++) {
        range.setStart(node,i); range.setEnd(node,i+1);
        const r = range.getBoundingClientRect();
        if (paged ? r.right > flow.left + .5 : r.bottom > top) return i;
      }
      return node.length;
    }""")
    return offset, count_lines([LONG[offset:], "归档复测图。"])


def move_into_long_paragraph(page):
    page.locator("#paper .body p").first.evaluate("""p => {
      const r = new Range(); r.setStart(p.firstChild, 2800); r.setEnd(p.firstChild, 2801);
      const bar = document.querySelector('.topbar');
      window.scrollBy({top:r.getBoundingClientRect().top-bar.getBoundingClientRect().bottom-1,behavior:'instant'});
    }""")


def test_scroll_long_mixed_paragraph_resume_backtrack_and_end(survey):
    page, url = survey
    open_chapter(page, url, 1)
    assert_units(page, count_lines([LONG, "归档复测图。"]))
    move_into_long_paragraph(page)
    offset, counts = unread_from_visible_line(page)
    assert 2400 < offset <= 2800
    assert_units(page, counts)
    # Use the reader's normal progress write and reopen without an explicit chapter.
    page.wait_for_function("() => JSON.parse(localStorage.getItem(STORE_KEY))?.pct > 0")
    page.goto("about:blank")
    page.goto(url)
    expect(page.locator("#paper h1")).to_have_text("第一章 沿岸测线")
    reveal_reader_tools(page)
    restored, counts = unread_from_visible_line(page)
    assert abs(restored - offset) < 220
    assert_units(page, counts)
    page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
    assert_units(page, count_lines([LONG, "归档复测图。"]))
    page.evaluate("window.scrollTo({top:document.documentElement.scrollHeight,behavior:'instant'})")
    assert_units(page, (0, 0))
    page.wait_for_function("() => JSON.parse(localStorage.getItem(STORE_KEY))?.pct === 100")
    page.goto("about:blank")
    page.goto(url)
    assert_units(page, (0, 0))
    page.evaluate("window.scrollTo({top:0,behavior:'instant'})")
    assert_units(page, count_lines([LONG, "归档复测图。"]))


def test_paged_offsets_mobile_last_screen_and_short_chapter(survey, tmp_path):
    page, url = survey
    page.set_viewport_size({"width": 360, "height": 720})
    open_chapter(page, url, 1)
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置", exact=True).click()
    page.get_by_label("阅读方式").select_option("paged")
    page.keyboard.press("Escape")
    turns = page.get_by_role("navigation", name="屏幕翻页")
    nxt = turns.get_by_role("button", name="下一屏")
    nxt.click()
    offset, counts = unread_from_visible_line(page)
    assert 0 < offset < 1360
    assert_units(page, counts)
    nxt.click()
    turns.get_by_role("button", name="上一屏").click()
    assert_units(page, counts)
    page.screenshot(path=tmp_path / "mobile.png")
    viewport = {"width": 390, "height": 730}
    page.set_viewport_size(viewport)
    # Chrome rewraps the text before ResizeObserver moves the saved character
    # into its new column. Measure the unread suffix only after that placement.
    page.wait_for_function("""({width, height, offset}) => {
      if (innerWidth !== width || innerHeight !== height) return false;
      const flow = document.querySelector('#paper.paged .reader-flow');
      const box = flow.getBoundingClientRect();
      const stride = box.width + parseFloat(getComputedStyle(flow).columnGap);
      const nearest = Math.round(flow.scrollLeft / stride) * stride;
      const node = flow.querySelector('.body p').firstChild;
      const range = new Range();
      range.setStart(node, offset);
      range.setEnd(node, offset + 1);
      const character = range.getBoundingClientRect();
      return Math.abs(flow.scrollLeft - nearest) <= 1 &&
        character.left >= box.left - 1 && character.right <= box.right + 1;
    }""", arg={**viewport, "offset": offset}, timeout=4500)
    assert_units(page, unread_from_visible_line(page)[1])
    # The wider layout can place our old anchor back on the first screen.
    # Turn to a known interior page at this width and wait for its saved position.
    nxt.click()
    nxt.click()
    with page.expect_response(lambda r: r.url.endswith("/progress") and r.request.method == "POST"):
        nxt.click()
    screen = turns.locator("output").inner_text()
    before, counts = unread_from_visible_line(page)
    assert before > 0
    page.goto("about:blank")
    page.goto(url)
    page.locator("body[data-novel-reading]").wait_for()
    reveal_reader_tools(page)
    expect(turns.locator("output")).to_have_text(screen)
    assert unread_from_visible_line(page)[0] == before
    assert_units(page, counts)
    # Navigate to the final screen via the reader's regular page controls.
    while nxt.is_enabled():
        nxt.click()
    expect(page.get_by_role("button", name="读完本章")).to_be_visible()
    if unread_from_visible_line(page)[0] < len(LONG):
        assert_units(page, unread_from_visible_line(page)[1])
    page.get_by_role("button", name="读完本章").click()
    assert_units(page, (0, 0))
    open_chapter_steps(page)
    page.locator("#m-next").click()
    assert_units(page, (2, 3))
    page.get_by_role("button", name="读完本章").click()
    assert_units(page, (0, 0))
    assert stored(page) is None


def test_calibration_requires_a_whole_foreground_sample(survey, tmp_path):
    page, url = survey
    page.clock.install()
    open_chapter(page, url, 2)
    open_pace(page)
    start = page.get_by_role("button", name="开始阅读样本")
    done = page.get_by_role("button", name="读完并应用")
    status = page.locator("#pace-status")
    start.click()
    done.click()
    expect(status).to_contain_text("时间不足")
    assert stored(page) is None
    start.click()
    page.clock.fast_forward(120_000)
    expect(status).to_contain_text("中断")
    assert stored(page) is None
    start.click()
    # Turn off Playwright's forced foreground focus, then switch actual Chrome tabs.
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": False})
    with page.expect_popup() as popup:
        page.evaluate("window.open('about:blank', '_blank')")
    popup.value.bring_to_front()
    page.wait_for_function("!document.hasFocus()")
    page.clock.run_for(2000)
    expect(status).to_contain_text("中断")
    popup.value.close()
    page.bring_to_front()
    cdp.send("Emulation.setFocusEmulationEnabled", {"enabled": True})
    start.click()
    # Clip the sample inside its scrollable ancestor, as on a small/resized viewport.
    page.locator("#pace-dialog").evaluate("""d => {
      d.style.maxHeight='6rem'; d.scrollTop=d.scrollHeight;
    }""")
    expect(status).to_contain_text("中断")
    page.locator("#pace-dialog").evaluate("d => d.style.maxHeight=''")
    assert stored(page) is None
    start.click()
    page.clock.run_for(14_000)
    done.click()
    expect(status).to_contain_text("已校准")
    first = stored(page)
    assert 300 < first["cjk_cpm"] < 500 and first["wpm"] == 200
    assert first["sampled"] == {"cjk_cpm": first["cjk_cpm"]}
    expect(eta(page)).to_contain_text("估算")  # English sample still missing
    page.get_by_label("校准样本").select_option("wpm")
    start.click()
    page.screenshot(path=tmp_path / "calibration.png")
    page.clock.run_for(18_000)
    done.click()
    second = stored(page)
    assert 160 < second["wpm"] < 240
    assert second["sampled"] == {"cjk_cpm": first["cjk_cpm"], "wpm": second["wpm"]}
    close_pace(page)
    expect(eta(page)).to_contain_text("约剩")
    assert_units(page, (2, 3), (second["cjk_cpm"], second["wpm"]))
    page.keyboard.press("ArrowLeft")
    expect(page.locator("#paper h1")).to_have_text("第一章 沿岸测线")
    page.clock.fast_forward(60_000)
    assert stored(page) == second


def test_mobile_calibration_real_elapsed_time(survey, tmp_path):
    page, url = survey
    page.set_viewport_size({"width": 320, "height": 640})
    open_chapter(page, url, 1)
    page.evaluate("window.scrollTo({top:700,behavior:'instant'})")
    before = page.evaluate("scrollY")
    open_pace(page)
    page.get_by_label("校准样本").select_option("wpm")
    start = monotonic()
    page.get_by_role("button", name="开始阅读样本").click()
    passage = page.locator("#pace-passage")
    expect(passage).to_be_in_viewport(ratio=1)
    text = passage.inner_text()
    page.screenshot(path=tmp_path / "mobile-calibration.png")
    # Use an actual foreground interval in addition to the controlled-clock cases.
    page.wait_for_timeout(10_000)
    page.get_by_role("button", name="读完并应用").click()
    elapsed = monotonic() - start
    expect(page.locator("#pace-status")).to_contain_text("已校准")
    expected = 60 * count_lines([text])[1] / elapsed
    pace = stored(page)
    assert pace["wpm"] == pytest.approx(expected, rel=.06)
    assert pace["cjk_cpm"] == 300
    close_pace(page)
    assert abs(page.evaluate("scrollY") - before) <= 1
