"""Exercise the rendered reader and its real per-edition recap service on loopback."""
from urllib.parse import quote

import pytest

from novel_reader_controls import open_chapter_steps, reveal_reader_tools
from test_book_transfer import libraries as libraries  # noqa: PLC0414 - shared pytest fixture

expect = pytest.importorskip("playwright.sync_api").expect
FIRST = "🧭清晨在码头领取测量表。"
SKIPPED = "密封的信封里装着次日的答案。"
LAST = "黄昏把蓝色测尺送回站房。"
LONG = "".join(f"🧭测点{i:04d}。" for i in range(720)) + "最终的站名是云台。"


@pytest.fixture
def shelf(libraries, reader_browser):
    client, use = libraries
    use("recap")
    base, page = reader_browser

    def add(lines):
        text = "\n".join(f"第{i}章 站点{i}\n{line}" for i, line in enumerate(lines, 1))
        imported = client.post("/api/books/import?filename=沿岸记录.txt", data=text.encode())
        assert imported.status_code == 201, imported.data
        return quote(imported.json["key"], safe="")

    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    yield base, page, add
    assert errors == []


def recorded(page, action):
    with page.expect_response(lambda r: r.url.endswith("/recap/passages"), timeout=10000) as result:
        action()
    response = result.value
    assert response.status == 200, response.text()
    assert response.json()["ok"] is True
    return response.request.post_data_json


def recap(page, base, key):
    page.goto(f"{base}/novel_detail?key={key}&catalog=local")
    panel = page.locator("#novel-recap")
    summary = panel.locator("summary")
    with page.expect_response(lambda r: r.url.endswith("/recap")) as result:
        summary.focus()
        summary.press("Enter")
    data = result.value.json()
    assert result.value.ok and data["ok"]
    expect(panel.locator("li p")).to_have_text([e["quote"] for e in data["entries"]])
    return data


def test_only_explicit_recap_and_actual_edition_reads(shelf):
    base, page, add = shelf
    a = add([FIRST, SKIPPED, LAST])
    b = add(["同名新版独有的显微观察记录。"])
    assert a != b
    requests = []
    page.on("request", lambda r: requests.append(r.url))
    detail = f"{base}/novel_detail?key={a}&catalog=local"
    page.goto(detail)
    expect(page.locator("#read-btn")).to_be_enabled()
    assert not any(url.endswith("/recap") for url in requests)
    with page.expect_response(lambda r: r.url.endswith("/recap")):
        page.locator("#novel-recap summary").press("Space")
    expect(page.locator("#novel-recap [role=status]")).to_contain_text("还没有")
    recorded(page, lambda: page.locator("#read-btn").click())
    assert any("/chapter/2" in url for url in requests)  # prefetched second chapter
    recorded(page, lambda: page.locator('#chapter-list [data-ch-idx="3"]').click())
    data = recap(page, base, a)
    assert [(e["index"], e["quote"]) for e in data["entries"]] == [(1, FIRST), (3, LAST)]
    assert SKIPPED not in str(data)

    recorded(page, lambda: page.goto(f"{base}/reader/{a}?ch=1"))
    assert [e["quote"] for e in recap(page, base, a)["entries"]] == [FIRST]
    assert recap(page, base, b)["entries"] == []
    recorded(page, lambda: page.goto(f"{base}/reader/{b}?ch=1"))
    assert [e["quote"] for e in recap(page, base, b)["entries"]] == ["同名新版独有的显微观察记录。"]
    assert [e["quote"] for e in recap(page, base, a)["entries"]] == [FIRST]


def assert_visible_slice(page, body):
    # Independent oracle: index the complete original string by code points,
    # check every submitted glyph against this actual viewport and column.
    assert set(body) == {"chapter_url", "revision", "passages"}
    assert len(body["revision"]) == 64
    assert len(body["passages"]) == 1
    span = body["passages"][0]
    assert span["paragraph"] == 0 and 0 <= span["start"] < span["end"] <= len(LONG)
    p = page.locator("#paper .body > p")
    assert p.text_content() == LONG
    problem = p.evaluate("""(p, span) => {
      const chars = Array.from(p.textContent);
      const clip = p.closest('.reader-flow').getBoundingClientRect();
      const range = document.createRange();
      let offset = chars.slice(0,span.start).join('').length;
      for (let i = span.start; i < span.end; ++i) {
        range.setStart(p.firstChild,offset);
        offset += chars[i].length;
        range.setEnd(p.firstChild,offset);
        const r = range.getBoundingClientRect();
        if (r.left < Math.max(0,clip.left) || r.right > Math.min(innerWidth,clip.right) ||
            r.top < Math.max(0,clip.top) || r.bottom > Math.min(innerHeight,clip.bottom) ||
            !p.contains(document.elementFromPoint((r.left+r.right)/2,(r.top+r.bottom)/2))) return i;
      }
      return null;
    }""", span)
    assert problem is None, (problem, span)
    return span


@pytest.mark.parametrize("mode", ["scroll", "paged"])
def test_disjoint_long_paragraph_and_rewind_at_360px(shelf, mode):
    base, page, add = shelf
    key = add([LONG])
    page.set_viewport_size({"width":360, "height":720})
    page.add_init_script(f"localStorage.setItem('reader_settings', JSON.stringify({{mode:'{mode}'}}));")
    api = f"{base}/api/books/{key}/recap"
    first = assert_visible_slice(page, recorded(page, lambda: page.goto(f"{base}/reader/{key}?ch=1")))
    assert first["start"] < 40 and first["end"] < 200
    reveal_reader_tools(page)
    seek = page.locator("#chapter-seek")
    def jump_ahead():
        seek.focus()
        seek.press("End")
    last = assert_visible_slice(page, recorded(page, jump_ahead))
    assert last["start"] > first["end"] + 200
    data = page.request.get(api).json()
    entry, = data["entries"]
    assert last["start"] <= entry["start"] < last["end"]
    assert LONG[entry["start"]:entry["start"]+len(entry["quote"])] == entry["quote"]
    assert entry["start"] + len(entry["quote"]) <= last["end"]
    reveal_reader_tools(page)
    again = assert_visible_slice(page, recorded(page, lambda: seek.press("Home")))
    assert again["end"] < last["start"]
    data = recap(page, base, key)
    entry, = data["entries"]
    assert entry["start"] + len(entry["quote"]) <= again["end"]
    assert "最终的站名" not in str(data)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.locator("#novel-recap summary").bounding_box()["height"] >= 44


def test_background_and_pending_bookmark_do_not_become_reads(shelf):
    base, page, add = shelf
    key = add([FIRST, SKIPPED, LAST])
    sent = []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/recap/passages") else None)
    # Playwright normally emulates focus on every tab. Turn that off so
    # switching to another tab produces Chrome's actual blur/focus events.
    with page.expect_popup() as popup:
        page.evaluate("window.open('about:blank'); undefined")
    other = popup.value
    page.bring_to_front()
    page.goto(f"{base}/reader/{key}?ch=1")
    expect(page.locator("#paper h1")).to_contain_text("站点1")
    for tab in (page, other):
        tab.context.new_cdp_session(tab).send("Emulation.setFocusEmulationEnabled", {"enabled": False})
    page.evaluate("""window.recapFocus = [];
      for (const type of ['blur','focus']) window.addEventListener(type, e => {
        if (e.isTrusted && e.target === window) recapFocus.push([e.type,document.hasFocus()]);
      });""")
    other.bring_to_front()
    page.wait_for_function("!document.hasFocus()", polling=50, timeout=2000)
    other.wait_for_timeout(1650)
    assert page.evaluate("recapFocus") == [["blur", False]]
    assert sent == []
    assert page.request.get(f"{base}/api/books/{key}/recap").json()["entries"] == []
    page.bring_to_front()
    page.wait_for_function("document.hasFocus()", polling=50)
    assert page.evaluate("recapFocus") == [["blur", False], ["focus", True]]
    open_chapter_steps(page)
    page.locator("#locations-open").click()
    dialog = page.locator("#novel-locations")
    dialog.get_by_label("查找已下载正文").fill("蓝色测尺")
    dialog.get_by_role("button", name="查找", exact=True).click()
    dialog.get_by_text("保存书签").click()
    expect(dialog.locator("[role=status]")).to_contain_text("1 枚书签")
    held = []
    page.route("**/locations/resolve", lambda route: held.append(route))
    with page.expect_request(lambda r: r.url.endswith("/locations/resolve")):
        dialog.get_by_text("从这里阅读").click()
    page.wait_for_timeout(1650)
    assert len(held) == 1 and sent == []
    target = recorded(page, lambda: held[0].continue_())
    expect(page.locator("#paper mark")).to_have_text("蓝色测尺")
    data = recap(page, base, key)
    assert [e["index"] for e in data["entries"]] == [3]
    assert sent == [target]
    assert FIRST not in str(data) and SKIPPED not in str(data)


def test_detail_retry_after_error_loads_again_only_when_requested(shelf):
    base, page, add = shelf
    key = add([FIRST])
    page.goto(f"{base}/novel_detail?key={key}")
    panel = page.locator("#novel-recap")
    page.route("**/recap", lambda route: route.abort(), times=1)
    panel.locator("summary").click()
    expect(panel.locator("[role=status]")).to_contain_text("请重试")
    with page.expect_response(lambda r: r.url.endswith("/recap")):
        panel.get_by_role("button", name="重试").press("Enter")
    expect(panel.locator("[role=status]")).to_contain_text("还没有")
    panel.locator("summary").press("Enter")
    expect(panel.locator("ol")).not_to_be_visible()


def test_slow_chapter_jump_does_not_record_departure_while_waiting(shelf):
    base, page, add = shelf
    key = add([FIRST, SKIPPED, LAST])
    sent, held = [], []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/recap/passages") else None)
    page.route("**/chapter/3?chapter_url=*", lambda route: held.append(route))
    page.goto(f"{base}/reader/{key}?ch=1")
    expect(page.locator("#paper h1")).to_contain_text("站点1")
    with page.expect_request(lambda r: "/chapter/3?chapter_url=" in r.url):
        page.locator('#chapter-list [data-ch-idx="3"]').click()
    page.wait_for_timeout(1650)
    expect(page.locator("#paper h1")).to_contain_text("站点1")
    assert len(held) == 1 and sent == []
    recorded(page, lambda: held[0].continue_())
    assert [e["quote"] for e in recap(page, base, key)["entries"]] == [LAST]


def test_visible_passage_after_slow_layout_on_chapter_change(shelf):
    base, page, add = shelf
    key = add([FIRST, SKIPPED, LAST])
    recorded(page, lambda: page.goto(f"{base}/reader/{key}?ch=1"))
    # Charge real flow and glyph measurements against the JS clock. Either a
    # layout flush or a glyph hit test can use up a frame's sampling budget.
    page.evaluate("""() => {
      let cost = 0;
      const now = performance.now.bind(performance);
      performance.now = () => now() + cost;
      const flowBounds = Element.prototype.getBoundingClientRect;
      Element.prototype.getBoundingClientRect = function() {
        if (this.matches('#paper .reader-flow')) cost += 15;
        return flowBounds.call(this);
      };
      const glyphRects = Range.prototype.getClientRects;
      Range.prototype.getClientRects = function() {
        if (this.startContainer.parentElement?.closest('#paper .body')) cost += 15;
        return glyphRects.call(this);
      };
    }""")
    report = recorded(page, lambda: page.locator('#chapter-list [data-ch-idx="3"]').click())
    assert report["passages"] == [{"paragraph": 0, "start": 0, "end": len(LAST)}]
    assert [(e["index"], e["quote"]) for e in recap(page, base, key)["entries"]] == [(1, FIRST), (3, LAST)]
