"""#121. Measure reader hints over loopback with locally drawn topographic sheets."""

import json
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit
from uuid import uuid4

import pytest
from test_manga_reader_magnifier import survey_sheet

from engine.manga.base import Chapter, ComicDetails

expect = pytest.importorskip("playwright.sync_api").expect

TITLE = "北岭测绘手记"
FIRST, MIXED, SAVED, LAST = "datum %2F#1", "transect", "archive", "水准点 &4"
CHAPTERS = [
    Chapter(FIRST, "第1卷"), Chapter(MIXED, "第1话 岸线"),
    Chapter(SAVED, "第2话 高程"), Chapter(LAST, "第3话 水准点"),
]
PRIORITY = "/download/reading-priority"


@pytest.fixture
def chart(reader_browser, isolated_comic_library, monkeypatch):
    from server import manga_api as api

    base, page = reader_browser
    client, root = isolated_comic_library
    cid = "field-" + uuid4().hex
    prefix = f"/api/manga/xkcd/{cid}"
    plates = [survey_sheet(n) for n in (1, 2, 3)]
    art = base + "/field-sheets/"
    page.route(art + "*", lambda r: r.fulfill(
        content_type="image/png", body=plates[int(urlsplit(r.request.url).path.split("/")[-1])]))
    adapter = SimpleNamespace(
        name="外业测绘室", key="xkcd",
        comic_info=lambda key: ComicDetails(key, TITLE, cover=art + "0", chapters=CHAPTERS),
        images=lambda key, chapter: [art + str(i) for i in range(len(plates))],
    )
    for name in ("_manga_adapter", "_manga_read_adapter"):
        monkeypatch.setattr(api, name, lambda source: adapter)

    # The full catalog contains both a partially cached chapter and a permanent
    # offline chapter. Serve their manifests and local media via production Flask.
    mixed = root / "cache" / "xkcd" / cid / MIXED
    mixed.mkdir(parents=True)
    (mixed / "0000.png").write_bytes(plates[0])
    saved = root / "downloads" / "xkcd" / cid / SAVED
    saved.mkdir(parents=True)
    (saved / "0000.png").write_bytes(plates[0])
    (saved.parent / "_info.json").write_text(json.dumps({
        "title": TITLE, "chapters": [{"id": SAVED, "name": CHAPTERS[2].name, "download_page_count": 1}],
    }), encoding="utf-8")

    hints, downloads, originals, errors = [], [], [], []
    chart_positions = []
    expected_http_errors = set()

    def record_console(message):
        if message.type != "error":
            return
        if message.text.startswith("Failed to load resource") and message.location["url"] in expected_http_errors:
            return
        errors.append(message.text)

    def record(req):
        path = urlsplit(req.url).path
        if path.endswith(PRIORITY):
            assert req.url == base + prefix + PRIORITY
            assert req.method == "POST" and req.headers["content-type"] == "application/json"
            body = req.post_data_json
            chart_positions.append(body.pop("reader_position"))
            hints.append(body)
        elif req.method == "POST" and "/download" in path:
            downloads.append(path)
        if req.url.startswith(art):
            originals.append(req.url)

    page.on("request", record)
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", record_console)
    page.add_init_script('localStorage.manga_reader_settings ??= \'{"mode":"paged","prefetchPages":2}\'')
    yield SimpleNamespace(
        base=base, page=page, cid=cid, prefix=prefix, endpoint=base + prefix + PRIORITY,
        detail=base + "/manga_detail?" + urlencode({"source": "xkcd", "id": cid}),
        hints=hints, positions=chart_positions, originals=originals, client=client, manager=api._manga_dl,
        expected_http_errors=expected_http_errors,
    )
    assert errors == [] and downloads == []


def open_reader(chart, chapter, **params):
    query = dict(source="xkcd", cid=chart.cid, chapter_id=chapter, **params)
    chart.page.goto(chart.base + "/manga_reader?" + urlencode(query), wait_until="domcontentloaded")


def displayed(page, index):
    expect(page.locator("#reader-chapter-label")).to_have_text(CHAPTERS[index].name)
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth === 720")


def test_detail_idle_prefetch_reload_and_last_chapter(chart, tmp_path):
    page = chart.page
    page.goto(chart.detail)
    expect(page).to_have_title(TITLE + " · 漫画详情")
    page.locator("#cover").click()
    expect(page.locator("#cover-overlay")).to_be_visible()
    page.keyboard.press("Escape")
    page.wait_for_load_state("networkidle")
    assert chart.originals and chart.hints == []

    with page.expect_response(chart.endpoint) as idle:
        page.get_by_role("button", name="从头开始", exact=True).click()
    assert idle.value.status == 200 and idle.value.json() == {"applied": False}
    expect(page).to_have_title(TITLE + " · 漫画阅读")
    displayed(page, 0)
    page.locator("#stage").press("PageDown")
    expect(page.locator(".page-ind")).to_have_text("2 / 3")
    page.wait_for_load_state("networkidle")
    assert len(set(chart.originals)) == 3
    page.screenshot(path=tmp_path / "reader-priority-idle.png")

    # Rebuild the chapter in another layout, then reload the document.
    page.mouse.click(590, 385)
    page.locator("#settings-btn").click()
    page.get_by_role("button", name="滚动", exact=True).click()
    page.wait_for_selector(".img-wrap img")
    page.reload()
    displayed(page, 0)
    page.wait_for_load_state("networkidle")
    assert chart.hints == [{"chapter_id": FIRST, "next_id": MIXED}]

    page.mouse.click(590, 385)
    page.locator(".toc-btn").click()
    with page.expect_response(chart.endpoint) as last:
        page.locator("#toc-chapter-3").click()
    assert last.value.status == 200 and last.value.json() == {"applied": False}
    displayed(page, 3)
    assert chart.hints[-1] == {"chapter_id": LAST}
    assert len(chart.hints) == 2
    assert not chart.manager.all_tasks()


def test_slow_hint_rapid_jumps_coalesce_and_503_preserves_reading(chart):
    page = chart.page
    page.set_viewport_size({"width": 390, "height": 820})
    chart.expected_http_errors.add(chart.endpoint)
    held = []

    def respond(route):
        if route.request.post_data_json["chapter_id"] == FIRST:
            held.append((route, route.fetch()))
        else:
            route.fulfill(status=503, json={"error": "调度暂不可用"})

    page.route(chart.endpoint, respond)
    with page.expect_request(chart.endpoint):
        open_reader(chart, FIRST)
    displayed(page, 0)
    with page.expect_response(lambda r: f"/chapter/{MIXED}/urls" in r.url) as manifest:
        page.locator("#stage").press("End")
    assert [p["local"] for p in manifest.value.json()["images"]] == [True, False, False]
    displayed(page, 1)
    page.locator("#stage").press("End")
    displayed(page, 2)
    page.locator("#stage").press("End")
    displayed(page, 3)
    assert chart.hints == [{"chapter_id": FIRST, "next_id": MIXED}]
    first_request, first_response = held[0]
    assert first_response.status == 200 and first_response.json() == {"applied": False}
    with page.expect_response(lambda r: r.url == chart.endpoint and r.status == 503):
        first_request.fulfill(response=first_response)
    page.locator("#stage").press("PageDown")
    expect(page.locator(".page-ind")).to_have_text("2 / 3")
    expect(page.locator("#stage")).not_to_contain_text("调度暂不可用")
    page.wait_for_load_state("networkidle")
    assert chart.hints == [{"chapter_id": FIRST, "next_id": MIXED}, {"chapter_id": LAST}]
    session, seq = chart.positions[0].split("/")
    assert len(bytes.fromhex(session)) == 16 and seq == "1"
    assert chart.positions[1] == session + "/2"


def test_mixed_online_local_and_cbz(chart, monkeypatch):
    from io import BytesIO
    from zipfile import ZipFile

    from engine.manga import download_manager

    page = chart.page
    # Hold an existing selection in the production queue while the reader opens.
    monkeypatch.setattr(download_manager, "MAX_PARALLEL", 0)
    key, _ = chart.manager.start("xkcd", chart.cid, TITLE, chapters=[MIXED])
    before = chart.manager.all_tasks()
    assert before[key]["status"] == "queued"
    with page.expect_response(chart.endpoint) as active:
        open_reader(chart, MIXED)
    assert active.value.status == 200 and active.value.json() == {"applied": True}
    displayed(page, 1)
    assert chart.hints == [{"chapter_id": MIXED, "next_id": SAVED}]

    page.locator("#stage").press("End")
    displayed(page, 2)
    page.wait_for_load_state("networkidle")
    open_reader(chart, SAVED, catalog="local")
    displayed(page, 2)
    page.wait_for_load_state("networkidle")

    archive = BytesIO()
    with ZipFile(archive, "w") as book:
        book.writestr("北岭/01.png", survey_sheet(1))
    imported = chart.client.post("/api/manga/import?filename=ridge.cbz", data=archive.getvalue())
    assert imported.status_code == 201
    page.goto(chart.base + "/manga_reader?" + urlencode({"source": "local_cbz", "cid": imported.json["key"]}))
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth === 720")
    page.wait_for_load_state("networkidle")
    assert len(chart.hints) == 1
    assert chart.manager.all_tasks() == before


def test_stale_manifest_and_failed_open_do_not_move_reader_or_send(chart):
    page = chart.page
    delayed = []
    middle_manifest = "**/chapter/transect/urls*"
    page.route(middle_manifest, lambda route: delayed.append(route))
    open_reader(chart, FIRST)
    displayed(page, 0)
    with page.expect_request(middle_manifest):
        page.locator("#stage").press("End")
    page.locator("#stage").press("End")
    displayed(page, 2)
    delayed[0].fulfill(json={"chapter_id": MIXED, "images": [{"local": False, "url": "/field-sheets/0"}]})
    page.wait_for_load_state("networkidle")
    displayed(page, 2)
    assert parse_qs(urlsplit(page.url).query)["chapter_id"] == [SAVED]
    assert chart.hints == [{"chapter_id": FIRST, "next_id": MIXED}]

    page.unroute(middle_manifest)
    chart.expected_http_errors.add(chart.base + chart.prefix + f"/chapter/{MIXED}/urls?prefetch=0")
    page.route(middle_manifest, lambda r: r.fulfill(status=503, json={"error": "测线清单不可用"}))
    page.locator("#stage").press("Home")
    expect(page.get_by_role("link", name="点击重试")).to_be_visible()
    assert len(chart.hints) == 1
    page.unroute(middle_manifest)
    with page.expect_response(chart.endpoint):
        page.get_by_role("link", name="点击重试").click()
    displayed(page, 1)
    assert chart.hints[-1] == {"chapter_id": MIXED, "next_id": SAVED}


def test_failed_visible_image_waits_for_a_readable_page(chart):
    page = chart.page
    # Metadata and speculative sheets remain available even when the displayed
    # original and its normal proxy fallback both fail to decode.
    page.route("**/field-sheets/0", lambda r: r.fulfill(content_type="image/png", body=b""))
    page.route("**/proxy?*", lambda r: r.fulfill(content_type="image/png", body=b""))
    open_reader(chart, FIRST)
    expect(page.locator(".page-ph")).to_contain_text("加载失败")
    page.wait_for_load_state("networkidle")
    assert set(chart.originals) == {chart.base + f"/field-sheets/{n}" for n in range(3)}
    assert chart.hints == []
    with page.expect_response(chart.endpoint):
        page.locator("#stage").press("PageDown")
    expect(page.locator(".page-ind")).to_have_text("2 / 3")
    displayed(page, 0)
    assert chart.hints == [{"chapter_id": FIRST, "next_id": MIXED}]


def test_late_entry_history_cannot_replace_manual_selection(chart):
    page = chart.page
    held = []
    page.route("**/api/manga/history?*", lambda route: held.append(route))
    with page.expect_request("**/api/manga/history?*"):
        page.goto(chart.base + "/manga_reader?" + urlencode({"source": "xkcd", "cid": chart.cid}),
                  wait_until="domcontentloaded")
    with page.expect_response(chart.endpoint):
        page.locator("#stage").press("End")
    displayed(page, 1)
    held[0].fulfill(json={"history": [{"source": "xkcd", "comic_id": chart.cid, "idx": 3,
                                      "chapter_id": LAST, "pos": "水准点 P3", "read_chapter_ids": [LAST]}]})
    page.wait_for_load_state("networkidle")
    displayed(page, 1)
    expect(page.locator(".page-ind")).to_have_text("1 / 3")
    assert chart.hints == [{"chapter_id": MIXED, "next_id": SAVED}]


def test_pending_deep_link_keeps_end_in_controls_before_turning_from_requested_chapter(chart):
    page = chart.page
    history = []
    page.route("**/api/manga/history?*", lambda route: history.append(route))
    with page.expect_request("**/api/manga/history?*"):
        open_reader(chart, SAVED, ch=0)  # The stable chapter ID takes precedence over a stale index.
    stage = page.locator("#stage")
    entry_url = page.url
    stage.press("Tab")
    toc_button = page.locator(".toc-btn")
    toc_button.press("End")
    expect(page).to_have_url(entry_url)
    toc_button.click()
    search = page.locator("#toc-search")
    search.fill("测线")
    search.press("Home")
    assert search.evaluate("input => input.selectionStart") == 0
    search.press("End")
    assert search.evaluate("input => input.selectionStart") == 2
    page.locator("#toc-list").press("End")
    stage.press("End")
    expect(page).to_have_url(entry_url)
    page.locator("#open-page-marks").click()
    dialog = page.locator("#manga-page-marks")
    expect(dialog).to_be_visible()
    page.keyboard.press("End")
    expect(page).to_have_url(entry_url)
    dialog.locator(".mark-close").click()
    page.keyboard.press("Escape")
    expect(page.locator("#toc-panel")).to_be_hidden()

    stage.press("End")
    displayed(page, 3)
    history[0].fulfill(json={"history": [{"source": "xkcd", "comic_id": chart.cid, "idx": 0,
                                          "chapter_id": FIRST, "read_chapter_ids": [FIRST]}]})
    page.wait_for_load_state("networkidle")
    displayed(page, 3)
    assert parse_qs(urlsplit(page.url).query)["chapter_id"] == [LAST]
    assert chart.hints == [{"chapter_id": LAST}]
