"""Exercise the discovery templates and their real styles in installed Chrome."""

import json
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def discovery(reader_browser):
    base, page = reader_browser
    problems = []
    page.on(
        "console",
        lambda msg: (
            problems.append(msg.text) if msg.type in {"warning", "error"} else None
        ),
    )
    page.on("pageerror", lambda exc: problems.append(str(exc)))
    # Optional catalog counts fetch upstream independently of the local title search.
    page.route(
        "**/api/search-toc-count", lambda route: route.fulfill(json={"ok": False})
    )
    yield base, page
    assert not problems, problems


def assert_geometry(page, controls, cards, width):
    first, second = cards.nth(0).bounding_box(), cards.nth(1).bounding_box()
    content_bottom = (page.get_by_role("navigation", name="主导航").bounding_box()["y"]
                      if width < 600 else page.viewport_size["height"])
    assert first["y"] + first["height"] <= content_bottom
    if width >= 840:
        assert abs(first["y"] - second["y"]) < 2
        assert second["x"] >= first["x"] + first["width"]
    assert_no_overflow(page)
    page.mouse.move(width // 2, page.viewport_size["height"] - 80)
    page.mouse.wheel(0, 1250)
    page.wait_for_function(
        "selector => document.querySelector(selector).getBoundingClientRect().bottom <= 0",
        arg=controls,
    )
    assert cards.evaluate_all("""nodes => nodes.some(node => {
        const r = node.getBoundingClientRect();
        return r.top >= 0 && r.bottom <= innerHeight;
    })""")
    assert_no_overflow(page)


def assert_no_overflow(page):
    widths = page.evaluate("""() => [
        innerWidth, document.documentElement.scrollWidth, document.body.scrollWidth
    ]""")
    assert max(widths) == widths[0], widths


@pytest.mark.parametrize("width,height", [(1440, 900), (360, 740)])
def test_novel_search_layout(discovery, width, height):
    base, page = discovery
    page.set_viewport_size({"width": width, "height": height})
    page.goto(base + "/")
    query = page.get_by_role("textbox", name="书名或作者")
    page.keyboard.press("/")
    expect(query).to_be_focused()
    if width == 360:
        toggle = page.locator(".search-options summary")
        expect(page.locator("#search-sort")).to_be_hidden()
        toggle.press("Enter")
        expect(page.locator("#search-sort")).to_be_visible()
        toggle.click()
    page.get_by_label("小说来源").select_option("zh.wikisource.org")
    query.fill("古典小说")
    query.press("Enter")
    cards = page.locator("#search-results .search-result")
    expect(page.locator("#search-status")).to_contain_text("搜索结果")
    expect(cards.first).to_be_visible()
    assert cards.count() >= 12
    assert_geometry(page, ".discovery-tools", cards, width)
    # Cross an actual navigation boundary. Detail fetching is outside this test.
    page.route("**/api/search-detail", lambda route: route.fulfill(json={"ok": False}))
    page.route("**/api/search-toc", lambda route: route.fulfill(json={"chapters": []}))
    before = page.url
    cards.first.get_by_role("button", name="查看详情").click()
    page.wait_for_url("**/novel_detail?**")
    assert "book_url" in parse_qs(urlsplit(page.url).query)
    page.go_back()
    expect(page).to_have_url(before)
    expect(cards.first).to_be_visible()
    expect(page.get_by_label("小说来源")).to_have_value("zh.wikisource.org")


def stream(route, *events):
    body = "".join("data: " + json.dumps(event) + "\n\n" for event in events)
    route.fulfill(content_type="text/event-stream", body=body)


@pytest.mark.parametrize("width,height", [(1440, 900), (840, 740), (839, 740), (600, 740), (360, 740), (320, 740)])
def test_manga_search_layout(discovery, width, height):
    base, page = discovery
    page.set_viewport_size({"width": width, "height": height})
    books = [
        {
            "title": f"太空短篇 {i}",
            "author": "Randall Munroe",
            "sources": [
                {"id": str(i), "source": "xkcd_tw", "source_name": "xkcd（繁中译本）"}
            ],
        }
        for i in range(1, 31)
    ]

    def results(route):
        assert parse_qs(urlsplit(route.request.url).query)["source"] == ["xkcd_tw"]
        stream(
            route,
            {"groups": books, "done": 1, "total": 1},
            {"finished": True, "total": 1},
        )

    page.route("**/api/manga/search/stream?*", results)
    page.goto(base + "/manga")
    source = page.get_by_label("漫画来源")
    source.select_option("jm")
    expect(page.get_by_label("漫画排序")).to_be_visible()
    source.select_option("xkcd_tw")
    expect(page.get_by_label("漫画排序")).to_be_hidden()
    page.get_by_label("漫画名或禁漫码").fill("太空")
    page.locator("#manga-search-row").get_by_role(
        "button", name="搜索", exact=True
    ).click()
    cards = page.locator("#results .manga-card")
    expect(cards).to_have_count(len(books))
    expect(page.locator("#status")).to_contain_text("30 部漫画")
    assert_geometry(page, ".discovery-tools", cards, width)
    panels = ["manga-search-panel", "manga-browse-panel", "hist-list", "fav-list"]
    for tab, active in [
        ("browse", panels[1]),
        ("hist", panels[2]),
        ("fav", panels[3]),
        ("search", panels[0]),
    ]:
        button = page.locator("#tab-" + tab)
        button.click()
        expect(button).to_have_attribute("aria-pressed", "true")
        assert [
            panel for panel in panels if page.locator("#" + panel).is_visible()
        ] == [active]
        assert_no_overflow(page)
    # The result card's keyboard handler opens the same detail URL as a click.
    before = page.url
    page.route(
        "**/api/manga/xkcd_tw/1*",
        lambda route: route.fulfill(json={"error": "测试详情"}),
    )
    cards.first.press("Enter")
    page.wait_for_url("**/manga_detail?source=xkcd_tw&id=1")
    page.go_back()
    expect(page).to_have_url(before)
    expect(source).to_have_value("xkcd_tw")
    expect(cards).to_have_count(len(books))


@pytest.mark.parametrize(
    "route,api,box,submit",
    [
        ("/", "/api/search/stream", "#search-results", "#btn-search"),
        (
            "/manga",
            "/api/manga/search/stream",
            "#results",
            "#manga-search-row .btn-search",
        ),
    ],
)
def test_search_terminal_states(discovery, route, api, box, submit):
    base, page = discovery
    events = [
        {"finished": True, "total": 1, "groups": [], "errors": {"source": "timeout"}}
    ]
    page.route("**" + api + "?*", lambda request: stream(request, *events))
    # A fresh URL with no cached cards also goes through the background restore path.
    page.goto(base + route + "?q=太空")
    results = page.locator(box)
    expect(results).to_contain_text("未能完成")
    expect(results).not_to_contain_text("没有找到")
    events[0]["errors"] = {}
    page.locator(submit).click()
    expect(results).to_contain_text("没有找到相关")
    expect(results).not_to_contain_text("未能完成")
    events.clear()  # A clean HTTP EOF can still be an incomplete search.
    page.locator(submit).click()
    status = page.locator("#status" if route == "/manga" else "#search-status")
    expect(status).to_contain_text("提前结束" if route == "/manga" else "未完成")
    expect(results).not_to_contain_text("没有找到")
    expect(page.locator(".cancel-search:visible")).to_have_count(0)


@pytest.mark.parametrize("kind", ["novel", "manga"])
@pytest.mark.parametrize("legacy_cache", [False, True], ids=["different-source", "withdrawn-catalog"])
def test_restored_results_match_source_and_catalog_version(discovery, kind, legacy_cache):
    base, page = discovery
    old_name = "其他来源的旧结果"
    if kind == "novel":
        source = "zh.wikisource.org"
        route, api, selector = "/", "/api/search/stream", "#search-results"
        key = "novel_search_cache_v2"
        stale = {
            "q": "作品",
            "conditions": "?q=作品&source=old",
            "groups": [{"name": old_name, "sources": []}],
        }
        fresh = {
            "name": "当前来源的作品",
            "sources": [
                {"source_uid": source, "source_name": "文库", "book_url": "/new"}
            ],
        }
    else:
        source = "copymanga"
        route, api, selector = "/manga", "/api/manga/search/stream", "#results"
        key = "manga_search_cache_v2"
        stale = {
            "q": "作品",
            "src": "old",
            "order": "mr",
            "page": 1,
            "list": [{"title": old_name, "id": "old"}],
        }
        fresh = {
            "title": "当前来源的作品",
            "sources": [{"source": source, "source_name": "拷贝漫画", "id": "new"}],
        }

        # The explicit APP source must be requested even if the Web source is the default.
        def source_list(request):
            assert parse_qs(urlsplit(request.request.url).query)["include"] == [source]
            request.fulfill(json={"sources": [{"key": source, "name": "拷贝漫画"}]})

        page.route("**/api/manga/sources*", source_list)

    stored_key = key
    if legacy_cache:
        # Before upgrade, even matching the exact search could refer to a withdrawn edition.
        stored_key = key.replace("_v2", "_v1")
        if kind == "novel":
            stale["conditions"] = "?" + urlencode({"q": "作品", "source": source})
        else:
            stale["src"] = source
    page.add_init_script(
        f"sessionStorage.setItem({json.dumps(stored_key)}, "
        f"JSON.stringify(Object.assign({json.dumps(stale)}, {{ts: Date.now()}})))"
    )

    def reply(request):
        assert parse_qs(urlsplit(request.request.url).query)["source"] == [source]
        stream(request, {"groups": [fresh], "finished": True, "total": 1})

    page.route("**" + api + "?*", reply)
    page.goto(base + route + "?q=作品&source=" + source)
    results = page.locator(selector)
    expect(results).to_contain_text("当前来源的作品")
    expect(results).not_to_contain_text(old_name)
    assert old_name not in page.evaluate("(key) => sessionStorage.getItem(key)", key)


def test_novel_keyboard_cancel_clears_loading(discovery):
    base, page = discovery
    pending = []
    page.route("**/api/search/stream?*", lambda route: pending.append(route))
    page.goto(base + "/")
    page.keyboard.press("/")
    page.locator("#search-q").fill("水浒传")
    page.keyboard.press("Enter")
    expect(page.locator("#btn-cancel-search")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#search-status-text")).to_have_text("已取消搜索。")
    expect(page.locator("#search-results .skeleton-card")).to_have_count(0)
    expect(page.locator("#btn-cancel-search")).to_be_hidden()
    for request in pending:
        request.abort("aborted")
