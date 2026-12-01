"""Short chapters from the shelf through the real local reader in Chrome."""

from novel_reader_controls import reveal_reader_tools
import json
from io import BytesIO
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from PIL import Image, ImageDraw

from engine.app_utils import cache_key_of
from engine.epub_assets import raster_info

BOOK_KEY = "海岸-测绘"
BOOK_TITLE = "海岸控制网技术手册"
TARGET = "基线闭合差复核"
# At 300 / 200 this is 120 seconds. Punctuation, the repeated heading and the
# image marker contribute nothing, and accents and apostrophes stay inside words.
MIXED = (
    TARGET
    + "\n〔插图 12〕\n"
    + "测カ한" * 100
    + "\n"
    + "cafe\u0301s rod's grid’s A12! " * 50
)
ROWS = [
    (TARGET, MIXED),
    ("测站定向", "测" * 601),
    ("平差校验", "测" * 1500),
    ("投影变形", "测" * 1501),
    ("点云配准", "测" * 6000),
    ("航带拼接", "测" * 6001),
    ("未缓存的测线", None),
]


def write_book(books, key, title, rows):
    folder = books / key
    folder.mkdir(parents=True)
    chapters = []
    for index, (name, content) in enumerate(rows, 1):
        url = f"local:survey/{key}?station={index}&grid=E+N#测点"
        chapters.append({"name": name, "url": url})
        if content and "〔插图 12〕" in content:
            diagram = Image.new("RGB", (48, 24), "white")
            ImageDraw.Draw(diagram).line([(2, 18), (26, 5), (45, 20)], fill="navy")
            png = BytesIO()
            diagram.save(png, format="PNG")
            filename, width, height = raster_info(png.getvalue(), "测线.png")
            (folder / "assets").mkdir(exist_ok=True)
            (folder / "assets" / filename).write_bytes(png.getvalue())
            chapters[-1]["images"] = {
                "〔插图 12〕": {
                    "file": filename,
                    "width": width,
                    "height": height,
                    "alt": "测线示意图",
                }
            }
        if content is not None:
            (folder / (cache_key_of(url) + ".cache")).write_text(
                content, encoding="utf-8"
            )
    data = {
        "book": {"name": title},
        "chapters": chapters,
        "completed": [row["url"] for row in chapters],
    }
    state_file = folder / "_state.json"
    state_file.write_text(json.dumps(data), encoding="utf-8")
    return state_file


@pytest.fixture
def survey(tmp_path, monkeypatch, reader_browser):
    from server import novel_api, state

    base, page = reader_browser
    books = tmp_path / "books"
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(
            module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json")
        )
    page.route(
        "**/api/manga/favorites/check-updates",
        lambda route: route.fulfill(json={"ok": True, "running": False}),
    )
    forbidden = []

    def observe(req):
        path = urlsplit(req.url).path
        if ("/chapter/" in path and req.method != "GET") or path.endswith(
            ("/download-missing", "/check-update")
        ):
            forbidden.append((req.method, path))

    page.on("request", observe)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.set_default_timeout(5000)
    yield base, page, books
    assert not errors
    assert not forbidden


def open_from_shelf(base, page):
    page.goto(base + "/library")
    page.get_by_role("link", name="短章筛选").click()
    assert page.title() == "短章筛选 · 我的书架"


def count(page, amount):
    page.get_by_role("heading", name=f"符合条件的章节（{amount}）").wait_for()


@pytest.mark.parametrize("width", [320, 1180])
def test_limits_paging_exact_local_chapter_and_return(survey, tmp_path, width):
    base, page, books = survey
    errors = []
    page.on(
        "console", lambda msg: errors.append(msg.text) if msg.type == "error" else None
    )
    write_book(books, BOOK_KEY, BOOK_TITLE, ROWS)
    write_book(
        books,
        "benchmarks",
        "水准测站记录",
        [(f"参考点 {i:02}", "水准点归算") for i in range(1, 31)],
    )
    page.set_viewport_size({"width": width, "height": 780})
    open_from_shelf(base, page)
    count(page, 33)
    for minutes, found in [(2, 31), (20, 35), (5, 33)]:
        link = page.get_by_role("link", name=f"{minutes} 分钟", exact=True)
        link.click()
        count(page, found)
        assert link.get_attribute("aria-current") == "true"
        assert page.locator("#chapters > li").count() == 30
        assert page.get_by_role("button", name="上一页").is_disabled()

    page.get_by_label("自定上限").fill("6")
    page.get_by_role("button", name="筛选", exact=True).click()
    count(page, 34)
    page.get_by_role("button", name="下一页").click()
    page.get_by_text("2 / 2", exact=True).wait_for()
    assert page.get_by_role("button", name="下一页").is_disabled()
    assert page.locator(".duration").all_text_contents() == [
        "约 2 分钟",
        "约 3 分钟",
        "约 5 分钟",
        "约 6 分钟",
    ]
    assert page.locator(".chapter strong").all_text_contents() == [
        row[0] for row in ROWS[:4]
    ]
    assert page.evaluate("""() => [...document.querySelectorAll('main *')]
        .filter(e => e.getClientRects().length)
        .every(e => e.getBoundingClientRect().right <= innerWidth + 1 && e.getBoundingClientRect().left >= -1)""")
    page.screenshot(path=tmp_path / f"short-chapters-{width}.png")
    results_url = page.url
    expect_url = "local:survey/" + BOOK_KEY + "?station=1&grid=E+N#测点"
    with page.expect_request(
        lambda req: "/chapter/" in req.url and "chapter_url=" in req.url
    ) as verified:
        page.locator(".chapter").filter(has_text=TARGET).click()
    assert parse_qs(urlsplit(verified.value.url).query) == {
        "chapter_url": [expect_url],
        "time_budget": ["6"],
        "cjk_cpm": ["300"],
        "wpm": ["200"],
    }
    page.locator("#paper h1", has_text=TARGET).wait_for()
    assert page.title() == TARGET + " · " + BOOK_TITLE
    assert unquote(urlsplit(page.url).path) == "/reader/" + BOOK_KEY
    assert parse_qs(urlsplit(page.url).query) == {
        **parse_qs(urlsplit(verified.value.url).query),
        "ch": ["1"],
    }
    assert "rod's" in page.locator("#paper .body").inner_text()
    page.go_back()
    count(page, 34)
    assert page.url == results_url
    assert page.get_by_label("自定上限").input_value() == "6"
    assert page.locator("#page").inner_text() == "2 / 2"
    page.get_by_role("button", name="上一页").click()
    page.get_by_text("1 / 2", exact=True).wait_for()
    assert not errors


def test_settings_shared_with_reader_and_boundaries(survey):
    base, page, books = survey
    write_book(books, BOOK_KEY, BOOK_TITLE, ROWS)
    page.goto(base + "/library?view=short-chapters&minutes=2")
    count(page, 1)
    page.locator("summary").click()
    cjk = page.get_by_label("中日韩文字")
    words = page.get_by_label("其他文字")
    assert [cjk.input_value(), words.input_value()] == ["300", "200"]
    key = "novel_reading_pace_v1"
    page.evaluate(
        "key => localStorage.setItem(key, JSON.stringify({cjk_cpm:300,wpm:200,sampled:{wpm:200}}))",
        key,
    )
    for field, value in [(cjk, "49"), (words, "1501"), (cjk, "50.5")]:
        field.fill(value)
        page.get_by_role("button", name="保存速度").click()
        assert not field.evaluate("e => e.validity.valid")
        field.fill("300" if field == cjk else "200")

    cjk.fill("50")
    with page.expect_request("**/api/reading/short-chapters?*") as saved:
        page.get_by_role("button", name="保存速度").click()
    assert parse_qs(urlsplit(saved.value.url).query) == {
        "minutes": ["2"],
        "cjk_cpm": ["50"],
        "wpm": ["200"],
        "page": ["1"],
        "limit": ["30"],
    }
    count(page, 0)
    page.get_by_text("当前上限内没有已下载的章节", exact=False).wait_for()
    assert page.evaluate("k => JSON.parse(localStorage.getItem(k)).sampled", key) == {
        "wpm": 200
    }
    cjk.fill("1500")
    words.fill("50")
    page.get_by_role("button", name="保存速度").click()
    count(page, 3)
    page.reload()
    count(page, 3)
    assert page.locator("#pace-summary").inner_text() == "1500 字/分钟 · 50 词/分钟"
    minutes = page.get_by_label("自定上限")
    for invalid in ["0", "1441", "2.5"]:
        minutes.fill(invalid)
        page.get_by_role("button", name="筛选", exact=True).click()
        assert not minutes.evaluate("e => e.validity.valid")
    for cap, found in [(1, 2), (1440, 6)]:
        minutes.fill(str(cap))
        page.get_by_role("button", name="筛选", exact=True).click()
        count(page, found)
    page.evaluate("k => localStorage.setItem(k, '{bad')", key)
    page.reload()
    count(page, 6)
    assert page.locator("#pace-summary").inner_text() == "300 字/分钟 · 200 词/分钟"


@pytest.mark.parametrize(
    "change",
    [
        "reorder",
        "remove",
        "duplicate",
        "cache-key-collision",
        "lost-cache",
        "over-limit",
    ],
)
def test_recheck_changed_results_before_open(survey, change):
    base, page, books = survey
    # The same display name and another volume's same-name chapter cannot identify the target.
    state_file = write_book(
        books, BOOK_KEY, BOOK_TITLE, [(TARGET, MIXED), (TARGET, "复核第二条基线")]
    )
    write_book(books, "survey-b", "测站归档", [(TARGET, "归档基线")])
    page.goto(base + "/library?view=short-chapters&minutes=2")
    count(page, 3)
    selected = page.locator(".chapter").filter(has_text=BOOK_TITLE + " · 第 1 章")
    state = json.loads(state_file.read_text(encoding="utf-8"))
    chapters = state["chapters"]
    wanted = chapters[0]["url"]
    cache = state_file.parent / (cache_key_of(wanted) + ".cache")
    if change == "over-limit":
        cache.write_text("测" * 601, encoding="utf-8")
    elif change == "lost-cache":
        cache.unlink()
    else:
        if change == "reorder":
            chapters.reverse()
        elif change == "duplicate":
            chapters.append(chapters[0])
        elif change == "cache-key-collision":
            other = wanted.replace("E+N", "E!N")
            assert other != wanted and cache_key_of(other) == cache_key_of(wanted)
            chapters.append({"name": "易混测点", "url": other})
            cache.write_text("另一测点的正文", encoding="utf-8")
        else:
            chapters.pop(0)
        state_file.write_text(json.dumps(state), encoding="utf-8")
    if change == "reorder":
        # The catalog changes yet again between successful preflight and reader startup.
        def restore_order(route):
            chapters.reverse()
            state_file.write_text(json.dumps(state), encoding="utf-8")
            route.continue_()

        page.route("**/reader/*", restore_order, times=1)
        selected.click()
        page.locator("#paper h1", has_text=TARGET).wait_for()
        assert "rod's" in page.locator("#paper .body").inner_text()
        assert (
            page.locator("#chapter-list .current").get_attribute("data-ch-idx") == "1"
        )
        assert parse_qs(urlsplit(page.url).query) == {
            "ch": ["2"],
            "chapter_url": [wanted],
            "time_budget": ["2"],
            "cjk_cpm": ["300"],
            "wpm": ["200"],
        }
    else:
        with page.expect_response(lambda res: "time_budget=" in res.url) as checked:
            selected.click()
        assert checked.value.status == 409
        page.get_by_role("button", name="刷新结果").wait_for()
        assert urlsplit(page.url).path == "/library"
        page.get_by_role("button", name="刷新结果").click()
        count(page, 2)
        assert page.locator(".duration").all_text_contents() == ["约 1 分钟"] * 2


def test_legacy_book_key_and_click_uses_current_pace(survey):
    base, page, books = survey
    write_book(books, "short-chapters", "旧版坐标手册", [("坐标复核", "基准点已复核")])
    open_from_shelf(base, page)
    count(page, 1)
    page.evaluate("""localStorage.setItem('novel_reading_pace_v1',
        JSON.stringify({cjk_cpm:81,wpm:1444}))""")
    with page.expect_request("**/api/books/short-chapters/chapter/1?*") as checked:
        page.locator(".chapter").click()
    query = parse_qs(urlsplit(checked.value.url).query)
    assert query["cjk_cpm"] == ["81"] and query["wpm"] == ["1444"]
    page.locator("#paper h1", has_text="坐标复核").wait_for()
    assert page.title() == "坐标复核 · 旧版坐标手册"


def test_retry_and_recover_page_after_library_shrinks(survey):
    base, page, books = survey
    write_book(
        books, BOOK_KEY, BOOK_TITLE, [(f"高程点 {i}", "水准联测") for i in range(31)]
    )
    page.route(
        "**/api/reading/short-chapters?*",
        lambda route: route.fulfill(status=503),
        times=1,
    )
    page.goto(base + "/library?view=short-chapters&minutes=4&page=2")
    page.get_by_text("本地书库请求失败（HTTP 503）").wait_for()
    page.get_by_role("button", name="刷新结果").click()
    count(page, 31)
    row = page.locator(".chapter")
    assert "高程点 30" in row.inner_text()
    # Even a successful HTTP response must carry the exact requested identity.
    page.route(
        "**/chapter/31?*",
        lambda route: route.fulfill(
            json={
                "url": "local:survey/different",
                "name": "高程点 30",
                "index": 31,
                "downloaded": True,
                "content": "另一条测线",
            }
        ),
        times=1,
    )
    row.click()
    page.get_by_text("原章节已变化或本地正文缺失，请刷新后重新选择。").wait_for()
    assert urlsplit(page.url).path == "/library"
    cache = next((books / BOOK_KEY).glob("*.cache"))
    cache.unlink()
    page.get_by_role("button", name="刷新结果").click()
    count(page, 30)
    assert parse_qs(urlsplit(page.url).query) == {
        "view": ["short-chapters"],
        "minutes": ["4"],
        "page": ["1"],
    }
    assert page.locator(".chapter").count() == 30


def test_changed_reader_pace_is_used_on_return(survey):
    base, page, books = survey
    write_book(books, BOOK_KEY, BOOK_TITLE, [(TARGET, MIXED)])
    open_from_shelf(base, page)
    page.get_by_role("link", name="2 分钟", exact=True).click()
    count(page, 1)
    results_url = page.url
    page.locator(".chapter").click()
    page.locator("#paper h1", has_text=TARGET).wait_for()
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置", exact=True).click()
    page.get_by_role("button", name="阅读速度与校准").click()
    dialog = page.get_by_role("dialog", name="阅读速度与校准")
    dialog.get_by_label("其他文字").fill("100")
    dialog.get_by_role("button", name="保存速度").click()
    page.go_back()
    count(page, 0)
    assert page.url == results_url
    assert page.get_by_label("自定上限").input_value() == "2"
    assert page.locator("#pace-summary").inner_text() == "300 字/分钟 · 100 词/分钟"


@pytest.mark.parametrize("width", [320, 1180])
def test_reader_rejects_lengthened_body_after_successful_preflight(survey, width):
    base, page, books = survey
    state_file = write_book(
        books, BOOK_KEY, BOOK_TITLE, [("测站设置", "仪器整平"), (TARGET, "测" * 60)]
    )
    selected = json.loads(state_file.read_text())["chapters"][1]["url"]
    cache = state_file.parent / (cache_key_of(selected) + ".cache")
    page.set_viewport_size({"width": width, "height": 780})
    page.add_init_script("""
        if (location.pathname.startsWith('/reader/')) {
          // The reader must use the original budget even if another tab changed the pace.
          localStorage.setItem('novel_reading_pace_v1', '{"cjk_cpm":1500,"wpm":1500}');
          window.chapterReads = [];
          const fetchChapter = window.fetch;
          window.fetch = function(input, init) {
            const req = new Request(input, init);
            if (new URL(req.url).pathname.includes('/chapter/')) {
              window.chapterReads.push({url:req.url, cache:req.cache, method:req.method});
            }
            return fetchChapter.apply(this, arguments);
          };
          window.renderedBodies = [];
          new MutationObserver(records => {
            for (const record of records) {
              if (!record.target.closest?.('#paper')) continue;
              for (const node of record.addedNodes) {
                if (node.matches?.('h1,.body,.reader-flow') || node.querySelector?.('.body,h1')) {
                  window.renderedBodies.push(node.textContent);
                }
              }
            }
          }).observe(document, {childList:true, subtree:true});
        } else {
          localStorage.setItem('novel_reading_pace_v1', '{"cjk_cpm":60,"wpm":90}');
        }
    """)
    responses = []
    page.on("response", lambda r: responses.append(r) if "/chapter/" in r.url else None)
    page.goto(base + "/library?view=short-chapters&minutes=1")
    count(page, 2)

    def lengthen_before_reader_load(route):
        assert cache.read_text(encoding="utf-8") == "测" * 60
        cache.write_text("测" * 61, encoding="utf-8")
        route.continue_()

    page.route("**/reader/**", lengthen_before_reader_load, times=1)
    page.locator(".chapter").filter(has_text=TARGET).click()
    page.locator("#paper", has_text="请返回短章筛选").wait_for()
    guard = {
        "chapter_url": [selected],
        "time_budget": ["1"],
        "cjk_cpm": ["60"],
        "wpm": ["90"],
    }
    assert [r.status for r in responses] == [200, 409]
    assert [parse_qs(urlsplit(r.url).query) for r in responses] == [guard, guard]
    assert "时长" in responses[1].json()["error"]
    assert parse_qs(urlsplit(page.url).query) == {"ch": ["2"], **guard}
    assert page.evaluate("window.chapterReads") == [
        {"url": responses[1].url, "method": "GET", "cache": "no-store"}
    ]
    assert page.evaluate("window.renderedBodies") == []
    assert page.locator("#paper h1, #paper .body, #chapter-list .current").count() == 0


@pytest.mark.parametrize("guarded", [False, True])
def test_first_read_preserves_ordinary_prefetch_and_page_turn(survey, guarded):
    base, page, books = survey
    state_file = write_book(
        books, BOOK_KEY, BOOK_TITLE, [("点位校验", "验证基线"), (TARGET, MIXED)]
    )
    chapter_url = json.loads(state_file.read_text())["chapters"][0]["url"]
    requests = []
    page.on(
        "request", lambda r: requests.append(r.url) if "/chapter/" in r.url else None
    )
    if guarded:
        open_from_shelf(base, page)
        count(page, 2)
        page.locator(".chapter").filter(has_text="点位校验").click()
    else:
        from urllib.parse import quote, urlencode

        page.goto(
            base
            + "/reader/"
            + quote(BOOK_KEY)
            + "?"
            + urlencode({"ch": 1, "chapter_url": chapter_url})
        )
    page.locator("#paper h1", has_text="点位校验").wait_for()
    page.wait_for_function("window._chCache[2]?.downloaded === true")
    first = [
        urlsplit(url) for url in requests if urlsplit(url).path.endswith("/chapter/1")
    ]
    assert len(first) == (2 if guarded else 1)
    assert all(("time_budget=" in url.query) == guarded for url in first)
    reveal_reader_tools(page)
    page.locator("#btn-next").click()
    page.locator("#paper h1", has_text=TARGET).wait_for()
    next_reads = [
        urlsplit(url).query
        for url in requests
        if urlsplit(url).path.endswith("/chapter/2")
    ]
    assert next_reads == [""]
