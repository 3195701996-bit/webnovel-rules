"""Real Chrome, synthetic survey editions, and the actual local shelf/favorites APIs."""
import json
from urllib.parse import parse_qs, urlsplit

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

TITLE = "河口控制网复测报告"
KEY = "transect-17"
URL = "https://survey.example/editions/estuary%2F17"
ALIAS = "copymanga_web"
OTHER = "survey-archive"
FAVORITE = f"/api/manga/favorites/{ALIAS}/{KEY}"
ADD = "/api/shelves/batch"


@pytest.fixture
def survey(reader_browser, isolated_comic_library, monkeypatch, tmp_path):
    from server import state

    base, page = reader_browser
    client, _ = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(state, "BOOKS_DIR", str(tmp_path / "books"))
    errors, traffic = [], []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type in {"error", "warning"} else None)
    page.on("request", lambda req: traffic.append((req.method, urlsplit(req.url).path)))
    page.route("**/api/sources", lambda r: r.fulfill(json={"sources": [
        dict(uid=OTHER, enabled=True, supports_search=True, bookSourceName="测绘资料馆")]}))
    page.route("**/api/manga/sources*", lambda r: r.fulfill(json={"sources": [dict(key=ALIAS, name="海图档案")]}))
    page.route("**/api/manga/favorites/check-updates", lambda r: r.fulfill(json=dict(ok=True, started=0)))
    page.route("**/api/search-detail", lambda r: r.fulfill(json=dict(ok=True, name=TITLE)))
    page.route("**/api/search-toc*", lambda r: r.fulfill(json=dict(ok=True, chapters=[])))
    # A cancelled favorite may already have a local chapter and reading progress.
    local = tmp_path / "downloads" / "copymanga" / KEY / "survey-plate.png"
    local.parent.mkdir(parents=True)
    local.write_bytes(b"survey plate")
    history = tmp_path / "history.json"
    history.write_text(json.dumps({f"copymanga:{KEY}": dict(title=TITLE, idx=3)}))
    before = history.read_bytes()
    yield base, page, client, traffic
    assert local.read_bytes() == b"survey plate" and history.read_bytes() == before
    assert not [(m, p) for m, p in traffic if m == "POST" and (p == "/api/tasks" or "/download" in p)]
    assert not errors, errors


# Self-drawn contour plates keep the Chrome screenshots independent of remote covers.
SURVEYS = [TITLE, "近岸潮位基准", "流域等高线图集", "库区断面测量", "三角网平差记录",
           "湿地岸线变迁", "河床高程图", "沉降监测手册", "滩涂纵剖面"]


def atlas_cards(page, count):
    def cover(route):
        i = int(urlsplit(route.request.url).path.split("/")[-1].split(".")[0])
        paper, ink = [("#dce7df", "#476c60"), ("#eae2cd", "#826c46"),
                      ("#dae6ee", "#516f83")][i % 3]
        contours = "".join(f'<ellipse cx="44" cy="47" rx="{r}" ry="{r * .62}" />'
                           for r in range(8, 200, 9))
        route.fulfill(content_type="image/svg+xml", body=f"""<svg xmlns="http://www.w3.org/2000/svg"
          viewBox="0 0 160 210"><rect width="160" height="210" fill="{paper}"/>
          <g fill="none" stroke="{ink}" opacity=".65" transform="rotate({-36 + i * 7} 80 105)">{contours}</g>
          <path d="M-12 134Q30 90 68 110T176 59" stroke="{paper}" stroke-width="7" fill="none"/>
          <path d="M-12 134Q30 90 68 110T176 59" stroke="{ink}" stroke-width="2" fill="none"/>
          <rect x="12" y="162" width="136" height="36" rx="2" fill="{paper}"/>
          <text x="20" y="185" font-family="monospace" font-size="13" fill="{ink}">SURVEY / {i+1:02}</text>
          </svg>""")

    page.route("**/survey-plates/*.svg", cover)
    return [dict(title=SURVEYS[i % len(SURVEYS)], id=KEY if i == 0 else f"plate-{i}",
                 cover=f"/survey-plates/{i}.svg", author="航测组", source=ALIAS, source_name="海图档案")
            for i in range(count)]


def card_rects(cards):
    return cards.evaluate_all("""cards => cards.map(card => {
        const r = card.getBoundingClientRect();
        return [r.x, r.y, r.width, r.height];
    })""")


def search(base, page, kind, *groups):
    manga = kind == "manga"
    stream = "data: " + json.dumps(dict(finished=True, done=1, total=1, groups=groups)) + "\n\n"
    page.route("**/search/stream?*", lambda r: r.fulfill(content_type="text/event-stream", body=stream))
    page.goto(base + ("/manga" if manga else "/"))
    expect(page).to_have_title("漫画 · webnovel_rules" if manga else "发现作品 · webnovel_rules")
    page.get_by_role("textbox", name="漫画名或禁漫码" if manga else "书名或作者").fill(TITLE)
    page.locator("#manga-search-row .btn-search" if manga else "#btn-search").click()
    return page.locator("#results .work-action-card" if manga else "#search-results .work-action-card").first


def menu(page):
    return page.get_by_role("dialog").filter(has=page.locator("#work-action-title"))


def activate(panel, label):
    panel.get_by_role("button", name=label, exact=True).click()


def test_search_favorite_exact_edition_retry_library_and_back(survey, tmp_path):
    base, page, client, traffic = survey
    group = dict(title=TITLE, author="汇编署名", sources=[
        dict(source=OTHER, source_name="测绘档案", id=KEY),
        dict(source=ALIAS, source_name="测绘档案", id=KEY, author="航测组", tags=["水准测量"])])
    other = dict(kind="manga", key=KEY, source=OTHER, title=TITLE)
    assert client.post(ADD, json=dict(favorite=True, items=[other])).json["added"] == 1
    samples = atlas_cards(page, 12)
    group["cover"] = samples[0]["cover"]
    card = search(base, page, "manga", group, *samples[1:])
    cards = page.locator("#results .manga-card")
    expect(cards).to_have_count(12)
    card.scroll_into_view_if_needed()
    before_rects = card_rects(cards)
    card.get_by_role("link").click(button="right")
    panel = menu(page)
    picker = panel.get_by_label("选择操作版本")
    expect(picker).to_have_value("")
    expect(panel.get_by_role("heading", name=TITLE)).to_be_visible()
    assert picker.locator("option").all_text_contents() == ["请选择版本", "测绘档案", "测绘档案 · 航测组"]
    assert card_rects(cards) == before_rects
    box, anchor = panel.bounding_box(), card.bounding_box()
    assert box["width"] > anchor["width"]
    assert anchor["x"] <= box["x"] <= anchor["x"] + anchor["width"]
    assert anchor["y"] <= box["y"] <= anchor["y"] + anchor["height"]
    assert not any(path.startswith("/api/manga/favorites/") for _, path in traffic
                   if "check-updates" not in path)
    assert ("GET", "/api/manga/favorites") not in traffic
    picker.select_option(label="测绘档案")
    expect(panel.get_by_role("button", name="取消收藏")).to_be_visible()

    # Deliver the other edition's negative read after the currently selected positive one.
    held = []
    page.route("**" + FAVORITE, lambda r: held.append((r, r.fetch())), times=1)
    with page.expect_request(lambda req: urlsplit(req.url).path == FAVORITE):
        picker.select_option(label="测绘档案 · 航测组")
    picker.select_option(label="测绘档案")
    expect(panel.get_by_role("button", name="取消收藏")).to_be_visible()
    route, reply = held.pop()
    with page.expect_response(lambda res: urlsplit(res.url).path == FAVORITE):
        route.fulfill(response=reply)
    expect(panel.get_by_role("status")).to_have_text("已收藏")

    # A malformed success response is still a read failure.
    page.route("**" + FAVORITE, lambda r: r.fulfill(json={}), times=1)
    picker.select_option(label="测绘档案 · 航测组")
    expect(panel.get_by_role("button", name="取消收藏")).to_have_count(0)
    activate(panel, "重试读取")
    expect(panel.get_by_role("status")).to_have_text("未收藏")
    page.route("**" + ADD, lambda r: r.fulfill(json={"ok": True, "total": 0}), times=1)
    activate(panel, "收藏漫画")
    expect(panel.get_by_role("status")).to_have_text("保存结果无法确认")
    assert not client.get(FAVORITE).json["favorite"]
    with page.expect_request(lambda req: urlsplit(req.url).path == ADD) as retry:
        activate(panel, "重试收藏")
    assert retry.value.post_data_json == dict(favorite=True, items=[dict(kind="manga", source=ALIAS,
        key=KEY, local=False, title=TITLE, author="航测组", tags=["水准测量"])])
    expect(panel.get_by_role("status")).to_have_text("已收藏")
    assert client.get(f"/api/manga/favorites/copymanga/{KEY}").json["favorite"]
    assert card_rects(cards) == before_rects
    for private in (KEY, ALIAS, OTHER):
        expect(panel).not_to_contain_text(private)
    panel.get_by_role("heading").hover()
    panel.evaluate("p => Promise.allSettled(p.getAnimations({subtree:true}).map(a => a.finished))")
    page.screenshot(path=tmp_path / "search-menu-desktop.png")
    panel.get_by_role("button", name="关闭作品操作").click()
    expect(panel).to_have_count(0)
    assert card_rects(cards) == before_rects
    before = page.url
    page.get_by_role("navigation", name="主导航").get_by_role("link", name="书架").click()
    page.get_by_role("navigation", name="书架视图").get_by_text("收藏", exact=True).click()
    shelf = page.locator("#favorite-manga-books .favorite-manga-card")
    expect(shelf).to_have_count(2)
    expect(shelf.locator(f'a[href*="source={ALIAS}"][href*="id={KEY}"]').first).to_be_visible()
    page.go_back()
    expect(page).to_have_url(base + "/library")
    page.go_back()
    expect(page).to_have_url(before)
    card.get_by_role("link").press("Shift+F10")
    picker.select_option(label="测绘档案 · 航测组")
    expect(panel.get_by_role("button", name="取消收藏")).to_be_visible()

    def fail_remove(route):
        assert route.request.method == "DELETE"
        route.fulfill(json={"ok": False, "error": "存储忙，请重试"})

    page.route("**" + FAVORITE, fail_remove, times=1)
    activate(panel, "取消收藏")
    expect(panel.get_by_role("status")).to_have_text("存储忙，请重试")
    assert client.get(FAVORITE).json["favorite"]
    activate(panel, "重试取消收藏")
    expect(panel.get_by_role("status")).to_have_text("已取消收藏")
    assert not client.get(FAVORITE).json["favorite"]
    assert client.get(f"/api/manga/favorites/{OTHER}/{KEY}").json["favorite"]
    page.keyboard.press("Escape")
    opener = card.get_by_role("button", name="作品操作：")
    expect(opener).to_be_focused()
    opener.press("Space")
    expect(panel.get_by_role("status")).to_have_text("未收藏")
    assert traffic.count(("DELETE", FAVORITE)) == 2


def touch(cdp, kind, x=0, y=0):
    cdp.send("Input.dispatchTouchEvent", {"type":kind, "touchPoints":[] if kind == "touchEnd" else [dict(x=x, y=y)]})


def test_touch_category_hold_scroll_tap_filter_race_and_favorites(survey, tmp_path):
    base, page, client, traffic = survey
    page.set_viewport_size(dict(width=360, height=740))
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled":True})
    category = dict(key="survey", name="测绘专辑", group="专业资料")
    page.route("**/api/explore/sources", lambda r: r.fulfill(json={"manga":{"sources":[
        dict(key="copymanga", name="测绘图册", categories=[category])]}}))

    samples = atlas_cards(page, 20)

    def browse(route):
        filtered = "status=1" in urlsplit(route.request.url).query
        rows = [dict(row) for row in samples]
        if filtered:
            rows[0].update(id="closed", title="竣测归档图")
        route.fulfill(json=dict(results=rows, has_more=False))

    page.route("**/api/manga/browse?*", browse)
    page.route(f"**/api/manga/{ALIAS}/{KEY}*", lambda r: r.fulfill(json=dict(title=TITLE, chapters=[])))
    page.goto(base + "/manga")
    page.locator("#tab-browse").click()
    page.get_by_role("button", name="测绘专辑").click()
    cards = page.locator("#browse-results .work-action-card")
    card = cards.first
    link = card.get_by_role("link")
    expect(cards).to_have_count(20)
    link.scroll_into_view_if_needed()

    def center():
        link.scroll_into_view_if_needed()
        box = link.bounding_box()
        return round(box["x"] + box["width"] / 2), round(box["y"] + box["height"] / 2)

    x, y = center()
    scroll = page.evaluate("scrollY")
    touch(cdp, "touchStart", x, y)
    touch(cdp, "touchMove", x, y - 90)
    page.wait_for_timeout(620)
    touch(cdp, "touchEnd")
    assert page.evaluate("scrollY") > scroll
    expect(menu(page)).to_have_count(0)
    assert ("GET", FAVORITE) not in traffic

    x, y = center()
    links = cards.get_by_role("link")
    before_rects = card_rects(links)
    touch(cdp, "touchStart", x, y)
    expect(menu(page).get_by_role("button", name="收藏漫画")).to_be_visible()
    touch(cdp, "touchEnd")
    panel = menu(page)
    expect(panel).to_be_visible()
    assert urlsplit(page.url).path == "/manga"
    expect(panel.get_by_role("heading", name=TITLE)).to_be_visible()
    expect(panel).to_contain_text("海图档案 · 航测组")
    for private in (ALIAS, KEY):
        expect(panel).not_to_contain_text(private)
    assert card_rects(links) == before_rects
    box = panel.bounding_box()
    assert box["width"] >= 330 and box["width"] > 1.8 * card.bounding_box()["width"]
    assert 0 <= box["x"] and box["y"] + box["height"] <= 740
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path / "browse-menu-touch.png")
    page.keyboard.press("Escape")
    assert card_rects(links) == before_rects
    card.get_by_role("button", name="作品操作：").click()

    # Commit to Flask now, hold only the HTTP reply while a different filter renders.
    held = []
    page.route("**" + ADD, lambda r: held.append((r, r.fetch())), times=1)
    activate(panel, "收藏漫画")
    expect(panel.get_by_role("status")).to_have_text("正在保存…")
    opener = card.get_by_role("button", name="作品操作：")
    opener.click()
    opener.click()
    expect(panel.get_by_role("status")).to_have_text("正在读取状态…")
    assert traffic.count(("GET", FAVORITE)) == 2
    page.get_by_role("button", name="已完结", exact=True).click()
    card.get_by_role("button", name="作品操作：").click()
    expect(panel.get_by_role("heading", name="竣测归档图")).to_be_visible()
    expect(panel.get_by_role("status")).to_have_text("未收藏")
    route, reply = held.pop()
    route.fulfill(response=reply)
    expect(panel.get_by_role("status")).to_have_text("未收藏")
    assert client.get(FAVORITE).json["favorite"]
    page.locator("#tab-fav").click()
    expect(page.locator("#fav-list")).to_contain_text(TITLE)
    page.locator("#tab-browse").click()
    page.get_by_role("button", name="全部状态", exact=True).click()
    card.get_by_role("button", name="作品操作：").click()
    expect(panel.get_by_role("button", name="取消收藏")).to_be_visible()
    page.keyboard.press("Escape")
    x, y = center()
    touch(cdp, "touchStart", x, y)
    touch(cdp, "touchEnd")
    page.wait_for_url(f"**/manga_detail?source={ALIAS}&id={KEY}")
    page.go_back()
    expect(link).to_be_visible()
    expect(menu(page)).to_have_count(0)


def test_novel_search_selected_version_shelf_and_return(survey):
    base, page, client, _ = survey
    first, second = "field-west", "field-east"
    versions = [dict(source_uid=src, source_name=name, book_url=URL, author=name, chapter_count=count)
                for src, name, count in [(first, "西岸组", 12), (second, "东岸组", 7)]]
    card = search(base, page, "novel", dict(name=TITLE, sources=versions))
    selection = card.get_by_label("选择下载来源")
    selection.select_option("1")
    opener = card.get_by_role("button", name="作品操作：")
    opener.press("Enter")
    panel = menu(page)
    expect(panel).to_contain_text("东岸组")
    for private in (first, second, URL):
        expect(panel).not_to_contain_text(private)
    activate(panel, "加入稍后读")
    expect(panel.get_by_role("status")).to_have_text("已加入稍后读")
    stored = client.get("/api/shelves/later").json["entries"]
    assert [(r["source"], r["url"], r["author"]) for r in stored] == [(second, URL, "东岸组")]
    before = page.url
    page.get_by_role("navigation", name="主导航").get_by_role("link", name="书架").click()
    page.get_by_role("link", name="书架分组", exact=True).click()
    page.get_by_role("link", name="稍后读", exact=True).click()
    entry = page.get_by_role("link", name=TITLE, exact=True)
    expect(entry).to_be_visible()
    params = parse_qs(urlsplit(entry.get_attribute("href")).query)
    assert params["source_uid"] == [second] and params["book_url"] == [URL]
    for _ in range(3):
        page.go_back()
    expect(page).to_have_url(before)
    expect(selection).to_have_value("1")
    selection.select_option("0")
    opener.press("Enter")
    expect(panel.get_by_role("button", name="加入稍后读")).to_be_visible()
    selection.select_option("1")
    expect(panel).to_have_count(0)
    opener.press("Enter")
    activate(panel, "移出稍后读")
    expect(panel.get_by_role("status")).to_have_text("已移出稍后读")
    assert not client.get("/api/shelves/later").json["entries"]


@pytest.mark.parametrize("kind", ["novel", "manga"])
def test_feed_reopens_actual_membership(survey, monkeypatch, kind):
    from server import discovery_feed

    base, page, client, _ = survey
    source = ALIAS if kind == "manga" else OTHER
    query = dict(kind=kind, source=source, q=TITLE)
    key = client.post("/api/saved-searches", json=dict(query=query, name="水文测绘资料")).json["item"]["id"]
    item = dict(source=source, id=KEY, title=TITLE) if kind == "manga" else dict(
        name=TITLE, sources=[dict(source_uid=source, book_url=URL)])
    data = {"results" if kind == "manga" else "groups":[item]}
    monkeypatch.setattr(discovery_feed, "_lookup", lambda _: data)
    assert client.post(f"/api/discovery-feed/{key}/subscription", json=dict(follow=True)).json["item"]["subscribed"]
    page.goto(base + "/discovery-feed")
    row = page.locator("#sections li").filter(has_text=TITLE)
    link = row.get_by_role("link")
    if kind == "manga":
        page.set_viewport_size(dict(width=360, height=740))
        cdp = page.context.new_cdp_session(page)
        cdp.send("Emulation.setTouchEmulationEnabled", {"enabled":True})
        link.scroll_into_view_if_needed()
        box = link.bounding_box()
        touch(cdp, "touchStart", box["x"] + 10, box["y"] + 5)
        expect(menu(page)).to_be_visible()
        touch(cdp, "touchEnd")
    else:
        link.press("Shift+F10")
    label = "收藏漫画" if kind == "manga" else "加入稍后读"
    activate(menu(page), label)
    expect(menu(page).get_by_role("status")).to_have_text("已收藏" if kind == "manga" else "已加入稍后读")
    page.reload()
    row.get_by_role("button", name="作品操作：").click()
    activate(menu(page), "取消收藏" if kind == "manga" else "移出稍后读")
    expect(menu(page).get_by_role("button", name=label)).to_be_visible()


def test_novel_category_quick_action_leaves_download_separate(survey):
    base, page, client, _ = survey
    category = dict(group="测绘", title="控制网", url="/survey")
    page.route("**/api/explore/sources", lambda r: r.fulfill(json={"sources":[
        dict(uid=OTHER, name="测绘馆", categories=[category])]}))
    page.route("**/api/explore?*", lambda r: r.fulfill(json={"page":1, "books":[
        dict(source_uid=OTHER, book_url=URL, name=TITLE, author="控制网复核组")]}))
    page.goto(base + "/explore")
    page.get_by_role("button", name="测绘馆 · 1 个入口").click()
    page.get_by_role("button", name="控制网").click()
    card = page.locator(".explore-book")
    card.get_by_role("heading", name=TITLE).click(button="right")
    expect(menu(page)).to_contain_text("测绘馆 · 控制网复核组")
    expect(menu(page)).not_to_contain_text(URL)
    activate(menu(page), "加入稍后读")
    expect(menu(page).get_by_role("status")).to_have_text("已加入稍后读")
    assert client.get("/api/shelves/later").json["entries"][0]["url"] == URL
    page.keyboard.press("Escape")
    card.get_by_role("link", name="查看详情").click()
    page.wait_for_url("**/novel_detail?*")
    assert parse_qs(urlsplit(page.url).query)["book_url"] == [URL]


def test_novel_final_stream_preserves_open_edition_and_keyboard_focus(survey):
    base, page, client, traffic = survey
    original = dict(source_uid=OTHER, source_name="东岸复核组", book_url=URL, chapter_count=7)
    later = dict(source_uid="survey-west", source_name="西岸复核组", book_url=URL, chapter_count=19)
    page.add_init_script(r"""(() => {
      const fetchOriginal = window.fetch;
      window.fetch = (url, init) => {
        if (!String(url).includes('/api/search/stream?')) return fetchOriginal(url, init);
        return Promise.resolve(new Response(new ReadableStream({start(controller) {
          window.surveySearch = event => {
            controller.enqueue(new TextEncoder().encode('data: '+JSON.stringify(event)+'\n\n'));
            if (event.finished) controller.close();
          };
        }})));
      };
    })()""")
    page.goto(base + "/")
    page.get_by_label("书名或作者").fill(TITLE)
    page.locator("#btn-search").click()
    page.wait_for_function("typeof window.surveySearch === 'function'")
    page.evaluate("event => surveySearch(event)", dict(done=1, total=2, groups=[dict(name=TITLE, sources=[original])]))
    card = page.locator("#search-results .work-action-card")
    card.get_by_role("button", name="作品操作：").press("Enter")
    add = menu(page).get_by_role("button", name="加入稍后读")
    add.focus()
    page.evaluate("event => surveySearch(event)", dict(done=2, total=2, finished=True,
                  groups=[dict(name=TITLE, sources=[later, original])]))
    expect(card.get_by_label("选择下载来源")).to_have_value("1")
    expect(add).to_be_focused()
    page.keyboard.press("Enter")
    expect(menu(page).get_by_role("status")).to_have_text("已加入稍后读")
    assert [(r["source"], r["url"]) for r in client.get("/api/shelves/later").json["entries"]] == [(OTHER, URL)]
    assert traffic.count(("POST", ADD)) == 1


@pytest.mark.parametrize("width", [1180, 320])
def test_popup_dismissal_keyboard_order_and_viewport_edges(survey, width):
    base, page, _, _ = survey
    page.set_viewport_size(dict(width=width, height=650))
    samples = atlas_cards(page, 24)
    search(base, page, "manga", *samples)
    cards = page.locator("#results .work-action-card")
    expect(cards).to_have_count(24)
    # Choose a card at the right edge with more works following it in keyboard order.
    columns = cards.first.evaluate("card => getComputedStyle(card.parentNode).gridTemplateColumns.split(' ').length")
    card = cards.nth(columns - 1)
    opener = card.get_by_role("button")
    opener.scroll_into_view_if_needed()
    opener.press("Enter")
    panel = menu(page)
    expect(panel.get_by_role("button", name="收藏漫画")).to_be_visible()
    bounds = panel.bounding_box()
    assert bounds["x"] >= 0 and bounds["x"] + bounds["width"] <= width
    assert bounds["y"] >= 0 and bounds["y"] + bounds["height"] <= 650
    page.keyboard.press("Tab")
    expect(panel.get_by_role("button", name="关闭作品操作")).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(panel).to_have_count(0)
    expect(opener).to_be_focused()
    opener.press("Space")
    panel.get_by_role("button", name="收藏漫画").focus()
    page.keyboard.press("Tab")
    expect(panel).to_have_count(0)
    expect(cards.nth(columns).get_by_role("link")).to_be_focused()

    opener.press("Enter")
    expect(panel).to_be_visible()
    page.mouse.click(2, 325)
    expect(panel).to_have_count(0)
    opener.press("Shift+F10")
    expect(panel).to_be_visible()
    page.mouse.move(2, 325)
    page.mouse.wheel(0, 190)
    expect(panel).to_have_count(0)
    expect(opener).to_be_focused()

    # An automatic list replacement does not leave a floating menu for a vanished work.
    opener.press("Enter")
    expect(panel).to_be_visible()
    card.evaluate("card => card.remove()")
    expect(panel).to_have_count(0)


def test_keyboard_menu_survives_focus_scroll_to_a_distant_result(survey):
    base, page, _, _ = survey
    page.set_viewport_size(dict(width=320, height=650))
    search(base, page, "manga", *atlas_cards(page, 24))
    opener = page.locator("#results .work-action-card").nth(18).get_by_role("button")
    assert opener.bounding_box()["y"] > 650
    # Keyboard/assistive focus may land on a work far down the current result page.
    opener.focus()
    page.keyboard.press("Shift+F10")
    panel = menu(page)
    expect(panel.get_by_role("button", name="收藏漫画")).to_be_visible()
    # A compositor scroll originally dismissed the menu after it first appeared.
    # Wait for the focused card to reach the viewport, then actually activate the item.
    expect(opener).to_be_in_viewport()
    panel.get_by_role("button", name="收藏漫画").press("Enter")
    expect(panel.get_by_role("status")).to_have_text("已收藏")


@pytest.mark.parametrize("kind", ["manga", "novel"])
def test_only_tied_version_labels_use_edition_identifiers(survey, kind):
    base, page, _, _ = survey
    if kind == "manga":
        versions = [dict(source=src, source_name="河口图档", author=author, id=key) for src, author, key in [
            (OTHER, "复测组", "north"), (OTHER, "复测组", "south"), (ALIAS, "复测组", "north"),
            (OTHER, "水准组", "west")]]
        versions.append(dict(source=ALIAS, id="basin", author="地形组"))
        card = search(base, page, kind, dict(title=TITLE, sources=versions))
        card.get_by_role("button", name="作品操作：").click()
        picker = menu(page).get_by_label("选择操作版本")
        labels = [f"河口图档 · 复测组 · {OTHER} · north", f"河口图档 · 复测组 · {OTHER} · south",
                  f"河口图档 · 复测组 · {ALIAS}", "河口图档 · 水准组", "海图档案 · 地形组"]
        expect(picker.locator("option")).to_have_text(["请选择版本", *labels])
        picker.select_option("1")
        expect(menu(page).get_by_role("status")).to_have_text("未收藏")
        # Identity appears only in picker options, never in headings, metadata or action feedback.
        assert menu(page).evaluate("""p => {
            const copy = p.cloneNode(true); copy.querySelector('select').remove();
            return !/survey-archive|copymanga_web|north|south|west/.test(copy.textContent);
        }""")
        page.keyboard.press("Escape")
        card.get_by_role("link").press("Enter")
        detail_picker = page.get_by_role("dialog")
        expect(detail_picker.locator("button:not(.cancel)")).to_have_text(labels)
    else:
        versions = [dict(source_uid=OTHER, source_name="河口图档", author=author, book_url=URL + suffix)
                    for author, suffix in [("复测组", "/north"), ("复测组", "/south"), ("水准组", "/west")]]
        card = search(base, page, kind, dict(name=TITLE, sources=versions))
        picker = card.get_by_label("选择下载来源")
        expect(picker.locator("option")).to_have_text([
            f"河口图档 · 复测组 · {URL}/north", f"河口图档 · 复测组 · {URL}/south", "河口图档 · 水准组"])
        picker.select_option("1")
        card.get_by_role("button", name="作品操作：").click()
        expect(menu(page)).to_contain_text("河口图档 · 复测组")
        expect(menu(page)).not_to_contain_text(URL)
        expect(menu(page)).not_to_contain_text(OTHER)
