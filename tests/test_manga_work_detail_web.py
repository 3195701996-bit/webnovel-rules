"""Chrome flows through a partially downloaded, synthetic work and its full catalog."""
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from engine.manga.base import Chapter, ComicDetails
from manga_detail_web_actions import open_manga_tools
import test_favorite_auto_download_web as survey_fixtures
from test_favorite_auto_download_web import COVER, FIELD, SOURCE

survey = survey_fixtures.survey

expect = pytest.importorskip("playwright.sync_api").expect

TITLE = "港区测绘手记：沿旧海堤寻找失落的水准点"
INTRO = "春汛将至，测绘组重访旧港。从防潮闸到灯塔，每一话记录一段岸线和一次实地测量。"
SAVED, PARTIAL, ONLINE = "scale", "datum", "estuary"
ROWS = [
    Chapter(SAVED, "第41话 水准点复测"), Chapter(PARTIAL, "番外 交班记录"),
    Chapter(ONLINE, "第42话 河口潮线"), Chapter("logbook", "番外 交班记录"),
    Chapter("lighthouse", "第43话 灯塔的影子"), Chapter("breakwater", "第44话 防波堤"),
]
DETAIL = f"/manga_detail?source={SOURCE}&id={FIELD}"
API = f"/api/manga/{SOURCE}/{FIELD}"


@pytest.fixture
def fieldwork(survey, reader_browser, monkeypatch):
    from server import manga_api

    base, page = reader_browser
    page.set_default_timeout(6500)
    adapter = manga_api._manga_adapter(SOURCE)
    calls = []
    # The read service may inspect capabilities even for an offline file.
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda source: None)

    def catalog(cid):
        calls.append(cid)
        return ComicDetails(cid, TITLE, cover=COVER, description=INTRO, author="港区测绘组",
                            tags=["纪实"], chapters=ROWS.copy())

    monkeypatch.setattr(adapter, "comic_info", catalog)
    monkeypatch.setattr(adapter, "images", lambda cid, ch: [
        f"https://survey.invalid/{cid}/{ch}-{i}.jpg" for i in range(3)])
    directory = survey.root / "downloads" / SOURCE / FIELD
    directory.mkdir(parents=True)
    for ch, count in ((SAVED, 3), (PARTIAL, 1)):
        folder = directory / ch
        folder.mkdir()
        for i in range(count):
            (folder / f"{i:04}.jpg").write_bytes(survey.photo)
    rows = [dict(id=c.id, name=c.name, download_page_count=3) for c in ROWS[:2]]
    (directory / "_info.json").write_text(json.dumps(dict(title=TITLE, description=INTRO,
                                           chapters=rows)), encoding="utf-8")
    (directory / "cover.jpg").write_bytes(survey.photo)
    page.route(COVER, lambda route: route.fulfill(content_type="image/jpeg", body=survey.photo))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    yield base, page, calls
    assert not errors


def row(page, chapter):
    return page.locator(f'#chapters button[data-chapter-id="{chapter}"]')


def assert_fits(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("width,height,local", [(360, 800, True), (1366, 900, False)])
def test_work_layout_and_keyboard(fieldwork, tmp_path, width, height, local):
    base, page, calls = fieldwork
    page.set_viewport_size(dict(width=width, height=height))
    if local:
        mobile = page.context.new_cdp_session(page)
        mobile.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=height,
                    deviceScaleFactor=1, mobile=True))
        mobile.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    if not local:
        assert page.request.post(base + "/api/manga/history", data=dict(
            source=SOURCE, comic_id=FIELD, idx=0, chapter_id=SAVED,
            pos="第41话 水准点复测 P2", title=TITLE)).ok
    page.goto(base + DETAIL + ("&catalog=local" if local else ""))
    expect(page.get_by_role("heading", name=TITLE)).to_be_visible()
    primary = page.get_by_role("button", name="从头开始" if local else "继续阅读", exact=True)
    expect(primary).to_be_enabled()
    expect(page.get_by_role("button", name="收藏", exact=True)).to_be_enabled()
    expect(page.get_by_role("button", name="编辑漫画资料")).to_have_count(0)
    heading = page.get_by_role("heading", name="本地目录" if local else "完整目录")
    expect(heading).to_be_in_viewport()
    expect(row(page, SAVED)).to_be_in_viewport()
    expect(page.get_by_role("button", name="下载", exact=True)).to_be_in_viewport()
    if local:
        expect(page.locator("#online-catalog-link")).to_be_in_viewport()
        assert calls == []
    else:
        assert calls == [FIELD]
        assert page.locator(".chap-sec").bounding_box()["x"] > primary.bounding_box()["x"] + primary.bounding_box()["width"]
    cover = page.get_by_role("button", name="查看完整封面")
    page.wait_for_function("document.getElementById('cover').naturalWidth > 0")
    assert_fits(page)
    if not local:
        favorite = page.locator(".op-fav")
        favorite.press("Enter")
        expect(page.get_by_role("status").filter(has_text="已加入收藏")).to_be_visible()
        expect(favorite).to_be_focused()
        favorite.press("Enter")
        undo = page.get_by_role("button", name="撤销取消收藏", exact=False)
        expect(undo).to_be_focused()
    page.screenshot(path=tmp_path / f"manga-detail-{width}.png", animations="disabled")

    if not local:
        undo.press("Enter")
        expect(favorite).to_be_focused()
        expect(favorite).to_have_attribute("data-fav", "1")
    cover.press("Enter")
    dialog = page.get_by_role("dialog", name="完整封面")
    expect(dialog).to_be_visible()
    page.wait_for_function("document.querySelector('#cover-overlay img').naturalWidth > 0")
    page.keyboard.press("Escape")
    expect(cover).to_be_focused()
    open_manga_tools(page)
    expect(page.get_by_role("button", name="编辑漫画资料")).to_be_visible()
    page.go_back()
    expect(page.get_by_role("button", name="更多操作")).to_be_focused()
    expect(page.locator("#detail-more")).not_to_be_visible()

    page.get_by_role("link", name="目录", exact=True).press("Enter")
    expect(heading).to_be_focused()
    page.keyboard.press("Tab")
    expect(page.get_by_role("button", name="下载", exact=True)).to_be_focused()
    row(page, PARTIAL).focus()
    if local:
        mobile.send("Emulation.clearDeviceMetricsOverride")
    for w, h, font in ((844, 390, 100), (320, 700, 200), (1366, 850, 150)):
        page.set_viewport_size(dict(width=w, height=h))
        page.evaluate("size => document.documentElement.style.fontSize = size + '%'", font)
        assert_fits(page)
        expect(row(page, PARTIAL)).to_be_focused()
        if w == 320:
            assert page.locator("#title").evaluate("e => e.scrollWidth <= e.clientWidth")
            open_manga_tools(page)
            assert page.locator("#detail-more").evaluate("e => e.scrollWidth <= e.clientWidth")
            page.keyboard.press("Escape")
            expect(page.get_by_role("button", name="更多操作")).to_be_focused()
            row(page, PARTIAL).focus()


def test_read_offline_resume_return_and_download(fieldwork, survey):
    base, page, calls = fieldwork
    assert page.request.post(base + "/api/manga/history", data={
        "source": SOURCE, "comic_id": FIELD, "chapter_id": SAVED,
        "idx": 99, "pos": "第41话 水准点复测 P2", "title": TITLE}).ok
    page.goto(base + DETAIL + "&catalog=local")
    primary = page.get_by_role("button", name="继续阅读")
    expect(primary).to_be_enabled()
    expect(row(page, SAVED)).to_contain_text("已下载")
    expect(row(page, PARTIAL)).to_contain_text("可补齐")
    expect(row(page, ONLINE)).to_have_count(0)
    # Browser loses its connection with the local page still open.
    page.context.set_offline(True)
    page.get_by_role("link", name="目录", exact=True).press("Enter")
    expect(page.locator("#catalog-heading")).to_be_focused()
    expect(row(page, PARTIAL)).to_be_visible()
    page.context.set_offline(False)
    primary.press("Enter")
    page.wait_for_url("**/manga_reader?*")
    query = parse_qs(urlsplit(page.url).query)
    assert (query["chapter_id"], query["pg"], query["catalog"]) == ([SAVED], ["2"], ["local"])
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    expect(page.locator("#reader-page-label")).to_contain_text("2 / 3")
    page.go_back()
    expect(row(page, SAVED)).to_be_focused()
    row(page, PARTIAL).press("Enter")
    page.wait_for_url("**/manga_reader?*")
    query = parse_qs(urlsplit(page.url).query)
    assert (query["chapter_id"], query["pg"], query["catalog"]) == ([PARTIAL], ["1"], ["local"])
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    page.keyboard.press("Tab")
    parent = page.locator("#work-parent")
    expect(parent).to_be_in_viewport()
    parent.press("Enter")
    expect(row(page, PARTIAL)).to_be_focused()
    assert calls == [] and survey.fetched == []

    page.locator("#online-catalog-link").press("Enter")
    expect(row(page, ONLINE)).to_be_visible()
    expect(page.get_by_role("heading", name="完整目录")).to_be_visible()
    assert calls == [FIELD]
    assert page.locator("#chapters button").filter(has_text="番外 交班记录").count() == 2
    page.once("dialog", lambda prompt: prompt.dismiss())
    page.get_by_role("button", name="下载", exact=True).click()
    expect(row(page, ONLINE)).to_be_visible()
    page.once("dialog", lambda prompt: prompt.accept())
    page.get_by_role("button", name="下载", exact=True).press("Enter")
    page.wait_for_url("**/manga_download?*")
    with page.expect_response(base + API + "/download") as submitted:
        page.get_by_role("button", name="开始下载").press("Enter")
    assert submitted.value.ok
    picked = submitted.value.request.post_data_json["chapters"]
    assert sorted(picked) == sorted(c.id for c in ROWS if c.id != SAVED)
    expect(page.locator("#status")).to_contain_text("完成", timeout=20000)
    assert not any(f"/{SAVED}-" in url for url in survey.fetched)
    page.go_back()
    expect(row(page, ONLINE)).to_contain_text("已下载")
    expect(page.get_by_role("button", name="下载", exact=True)).to_have_count(0)

    for selected in (ONLINE, "logbook"):
        row(page, selected).press("Enter")
        page.wait_for_url("**/manga_reader?*")
        query = parse_qs(urlsplit(page.url).query)
        assert (query["chapter_id"], query["pg"]) == ([selected], ["1"])
        page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
        page.go_back()
        expect(row(page, selected)).to_be_focused()


@pytest.mark.parametrize("missing", ["absent", "broken"])
def test_missing_cover_releases_title_space(fieldwork, survey, missing):
    base, page, _ = fieldwork
    cover_file = survey.root / "downloads" / SOURCE / FIELD / "cover.jpg"
    if missing == "absent":
        cover_file.unlink()
    else:
        page.route("**/cover?catalog=local", lambda r: r.fulfill(content_type="image/jpeg", body=b"broken"))
    page.set_viewport_size(dict(width=360, height=760))
    page.goto(base + DETAIL + "&catalog=local")
    expect(page.get_by_role("button", name="从头开始")).to_be_enabled()
    expect(page.locator("#cover")).to_be_hidden()
    head = page.locator(".manga-head").bounding_box()
    title = page.get_by_role("heading", name=TITLE).bounding_box()
    assert abs(head["x"] - title["x"]) < 1 and abs(head["width"] - title["width"]) < 1
    expect(row(page, SAVED)).to_be_in_viewport()


def test_unreachable_catalog_offers_local_and_only_repairs_its_gap(fieldwork, survey):
    base, page, calls = fieldwork
    page.route(base + API, lambda route: route.abort("internetdisconnected"))
    page.goto(base + DETAIL)
    error = page.get_by_role("alert").filter(has_text="详情加载失败")
    expect(error).to_be_visible(timeout=12000)
    error.get_by_role("link", name="打开本地目录").press("Enter")
    expect(row(page, SAVED)).to_be_visible()
    expect(row(page, PARTIAL)).to_contain_text("可补齐")
    assert calls == [] and survey.fetched == []
    page.once("dialog", lambda prompt: prompt.accept())
    page.get_by_role("button", name="下载", exact=True).press("Enter")
    with page.expect_response(base + API + "/download") as submitted:
        page.get_by_role("button", name="开始下载").click()
    assert submitted.value.ok and submitted.value.request.post_data_json["chapters"] == [PARTIAL]
    expect(page.locator("#status")).to_contain_text("完成", timeout=20000)
    page.go_back()
    expect(row(page, PARTIAL)).to_contain_text("已下载")
    expect(row(page, ONLINE)).to_have_count(0)
    expect(page.locator("#online-catalog-link")).to_be_visible()


def test_local_resume_of_an_online_only_chapter_preserves_progress(fieldwork):
    base, page, calls = fieldwork
    history = base + "/api/manga/history"
    assert page.request.post(history, data=dict(source=SOURCE, comic_id=FIELD, chapter_id=ONLINE,
                             idx=1, pos="第42话 河口潮线 P3", title=TITLE)).ok
    page.goto(base + DETAIL + "&catalog=local")
    primary = page.get_by_role("button", name="继续阅读")
    expect(primary).to_be_enabled()
    primary.press("Enter")
    page.wait_for_url("**/manga_reader?*")
    query = parse_qs(urlsplit(page.url).query)
    assert query["catalog"] == ["local"] and "chapter_id" not in query and "ch" not in query
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    expect(page.locator("#resume-note")).to_be_visible()
    page.go_back()
    expect(primary).to_be_enabled()
    record, = page.request.get(history).json()["history"]
    assert (record["chapter_id"], record["pos"]) == (ONLINE, "第42话 河口潮线 P3")
    assert calls == []
