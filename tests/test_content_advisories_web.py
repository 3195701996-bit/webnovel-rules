"""Rendered discovery/detail flows, fixture catalogs and the real local advisory store."""
import json
from urllib.parse import urlencode, urlsplit

from manga_detail_web_actions import open_manga_tools

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

API = "/api/content-advisories/"
TITLE = "海港测绘交接记录"
SOURCE = "survey-archive"
URL = "https://survey.example/editions/coast%2Fwest"
TOPIC = "海洋测绘"
CHART = "航图校核"
CREDIT = {"origin": "publisher", "topic": TOPIC}
PERSONAL = "个人备注"
PREFS = "题材提示"


@pytest.fixture
def library(reader_browser, isolated_comic_library, monkeypatch, tmp_path):
    from server import novel_api, state

    base, page = reader_browser
    client, _ = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path / "books"))
    traffic, errors = [], []

    def record(req):
        path = urlsplit(req.url).path
        assert req.url.startswith(base + "/")
        if path.startswith("/api/"):
            traffic.append((req.method, path, req.post_data_json if req.post_data else None))

    page.on("request", record)
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type in ("error", "warning") else None)
    page.route("**/api/sources", lambda r: r.fulfill(json={"sources": [
        dict(uid=SOURCE, enabled=True, supports_search=True, bookSourceName="港务档案馆")]}))
    page.route("**/api/manga/sources*", lambda r: r.fulfill(json={"sources": [
        dict(key="mangadex", name="MangaDex"), dict(key="komiic", name="海图资料馆")]}))
    page.route("**/api/search-detail", lambda r: r.fulfill(json=dict(ok=True, name=TITLE)))
    page.route("**/api/search-toc*", lambda r: r.fulfill(json=dict(ok=True, chapters=[])))
    page.route("**/api/net-ips?*", lambda r: r.fulfill(json={"ips": []}))
    yield base, page, client, traffic
    assert not [msg for msg in errors if "409 (CONFLICT)" not in msg], errors
    assert not page.locator("vite-error-overlay, nextjs-portal").count()


def search(base, page, kind, groups):
    stream = "data: " + json.dumps(dict(finished=True, done=1, total=1, groups=groups)) + "\n\n"
    page.route("**/search/stream?*", lambda r: r.fulfill(content_type="text/event-stream", body=stream))
    manga = kind == "manga"
    page.goto(base + ("/manga" if manga else "/"))
    expect(page).to_have_title("漫画 · webnovel_rules" if manga else "发现作品 · webnovel_rules")
    page.get_by_role("textbox", name="漫画名或禁漫码" if manga else "书名或作者").fill(TITLE)
    page.locator("#manga-search-row .btn-search" if manga else "#btn-search").click()
    return page.locator("#results .work-action-card" if manga else "#search-results .work-action-card")


def edit(page, button):
    open_manga_tools(page)
    page.get_by_role("button", name=button, exact=True).press("Enter")
    dialog = page.get_by_role("dialog", name="此版本的个人备注" if button == PERSONAL else "题材提示偏好")
    expect(dialog.get_by_role("textbox")).to_be_enabled()
    expect(dialog.get_by_role("textbox")).to_be_focused()
    return dialog


def save(page, dialog):
    dialog.get_by_role("button", name="保存", exact=True).press("Enter")
    expect(dialog).to_be_hidden()


def evaluated(traffic):
    return [data["works"] for method, path, data in traffic if path == API + "evaluate"]


def test_novel_search_editions_detail_notes_and_saved_copy(library, tmp_path):
    base, page, client, traffic = library
    west = dict(source_uid=SOURCE, book_url=URL, source_name="港务档案馆 · 西卷", content_topics=[CREDIT])
    east = dict(source_uid=SOURCE, book_url=URL + "/east", source_name="港务档案馆 · 东卷", content_topics=[])
    groups = [dict(name=TITLE, author="航测工程组", tags=[TOPIC], sources=[west, east]),
              dict(name="基准面复核手册", sources=[dict(source_uid=SOURCE, book_url=URL+"/base", tags=[TOPIC])]),
              dict(name=TOPIC+"现场日志", intro=TOPIC, sources=[dict(source_uid=SOURCE, book_url=URL+"/log")])]
    toc_path = "/api/search-toc-count"
    page.route(base + toc_path, lambda r: r.fulfill(json=dict(ok=True, chapter_count=17)))
    # Advisory rows start hidden and the evaluator sends its batch on a later timer.
    with page.expect_response(base + API + "evaluate") as initial:
        cards = search(base, page, "novel", groups)
    expect(cards).to_have_count(3)
    assert [result["status"] for result in initial.value.json()["results"]] == ["off"] * 3
    assert [len(batch) for batch in evaluated(traffic)] == [3]
    expect(cards.locator(".topic-advisory:visible")).to_have_count(0)
    # Search rows lazy-load their selected edition's count as they enter the viewport.
    # Wait for each response to render before attributing traffic to the preference edit.
    for card in cards.all():
        card.scroll_into_view_if_needed()
        expect(card.locator(".src-detail-line")).to_have_text("共 17 章")
    assert sorted((method, data["source_uid"], data["book_url"])
                  for method, path, data in traffic if path == toc_path) == sorted(
        ("POST", g["sources"][0]["source_uid"], g["sources"][0]["book_url"]) for g in groups)
    cutoff = len(traffic)
    dialog = edit(page, PREFS)
    dialog.get_by_role("textbox").fill(TOPIC + "\n" + CHART)
    save(page, dialog)
    expect(cards.nth(0)).to_contain_text("出版资料")
    expect(cards.nth(1)).to_contain_text("来源分类")
    expect(cards.nth(2).locator(".topic-advisory")).to_have_text("题材资料未知，无法判断")
    assert not [path for _, path, _ in traffic[cutoff:] if not path.startswith(API)]
    page.screenshot(path=tmp_path / "novel-search.png")
    selector = cards.first.get_by_label("选择下载来源")
    selector.select_option("1")
    expect(cards.first).to_contain_text("东卷 · 题材资料未知")
    cards.first.get_by_role("button", name="查看详情").click()
    expect(page).to_have_title(TITLE)
    note = page.locator(".topic-detail-result")
    expect(note).to_contain_text("题材资料未知")
    dialog = edit(page, PERSONAL)
    expect(dialog).to_contain_text("东卷")
    dialog.get_by_role("textbox").fill(CHART)
    save(page, dialog)
    expect(note).to_contain_text("个人备注")
    page.get_by_label("切换书源").select_option("0")
    expect(note).to_contain_text("出版资料")
    expect(note).not_to_contain_text("个人备注")
    assert [data for m, p, data in traffic if p == API+"personal"] == [
        dict(kind="novel", source=SOURCE, id=east["book_url"], previous=[], topics=[CHART])]
    # Read a downloaded novel through the actual bookshelf detail projection.
    directory = tmp_path / "books" / "survey-copy"
    directory.mkdir(parents=True)
    (directory / "_state.json").write_text(json.dumps(dict(book=dict(name=TITLE, **east), chapters=[])))
    page.goto(base + "/novel_detail?key=survey-copy")
    expect(note).to_contain_text("个人备注")
    assert evaluated(traffic)[-1][0]["id"] == east["book_url"]


def test_imported_epub_and_cbz_use_their_own_metadata_and_personal_keys(library):
    from test_cbz_import import archive, png

    base, page, client, traffic = library
    assert client.put(API+"preferences", json=dict(topics=[TOPIC, CHART])).status_code == 200
    package = f'''<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/" version="3.0">
      <metadata><dc:title>{TITLE}</dc:title><dc:subject>{TOPIC}</dc:subject></metadata>
      <manifest><item id="log" href="log.xhtml" media-type="application/xhtml+xml"/></manifest>
      <spine><itemref idref="log"/></spine></package>'''
    epub = archive([("META-INF/container.xml", '<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>'),
                    ("book.opf", package), ("log.xhtml", "<html><body><p>复核港区高程。</p></body></html>")])
    cbz = archive([("plate.png", png("#486878")),
                   ("ComicInfo.xml", f"<ComicInfo><Title>{TITLE}</Title><Genre>{TOPIC}</Genre></ComicInfo>")])
    for kind, source, origin, raw, path, filename in [
            ("novel", "local", "出版资料", epub, "/api/books/import", "survey.epub"),
            ("manga", "local_cbz", "来源分类", cbz, "/api/manga/import", "survey.cbz")]:
        imported = client.post(path, query_string=dict(filename=filename), data=raw)
        assert imported.status_code == 201, imported.json
        key = imported.json["key"]
        url = "/novel_detail?key="+key if kind == "novel" else "/manga_detail?catalog=local&source=local_cbz&id="+key
        page.goto(base + url)
        note = page.locator(".topic-detail-result")
        expect(note).to_contain_text(origin)
        expect(note).not_to_contain_text("个人备注")
        dialog = edit(page, PERSONAL)
        dialog.get_by_role("textbox").fill(CHART)
        save(page, dialog)
        expect(note).to_contain_text("个人备注")
        assert [data for _, path, data in traffic if path == API+"personal"][-1] == dict(
            kind=kind, source=source, id=key, previous=[], topics=[CHART])


def test_manga_search_browse_detail_local_and_tab_isolation(library, tmp_path):
    base, page, client, traffic = library
    page.set_viewport_size(dict(width=390, height=844))
    assert client.put(API+"preferences", json=dict(topics=[TOPIC, "Sci-Fi"])).status_code == 200
    versions = [dict(source="mangadex", id="plate", source_name="MangaDex", tags=["Sci-Fi"]),
                dict(source="komiic", id="plate", source_name="海图资料馆", content_topics=[], tags=["Sci-Fi"])]
    group = dict(title=TITLE, tags=["Sci-Fi"], author="海图编制组", sources=versions)
    card = search(base, page, "manga", [group]).first
    rows = card.locator(".topic-advisory")
    expect(rows.nth(0)).to_contain_text("MangaDex · 题材提示")
    expect(rows.nth(0)).to_contain_text("读者标注")
    expect(rows.nth(1)).to_have_text("海图资料馆 · 题材资料未知，无法判断")
    page.screenshot(path=tmp_path / "manga-search-mobile.png", full_page=True)
    browse_key = "sheet"
    page.route("**/api/explore/sources", lambda r: r.fulfill(json=dict(manga={"sources":[
        dict(key="komiic", name="海图资料馆", categories=[dict(key=browse_key, name="港航图集")])]})))
    page.route("**/api/manga/browse?*", lambda r: r.fulfill(json=dict(has_more=False, results=[
        dict(source="komiic", id="harbor", title="港区水深图", tags=[TOPIC]),
        dict(source="komiic", id="estuary", title=TOPIC, content_topics=[], tags=[TOPIC])])))
    page.get_by_role("button", name="分类", exact=True).click()
    page.get_by_role("button", name="港航图集").click()
    listings = page.locator("#browse-results .work-action-card")
    expect(listings.first).to_contain_text("来源分类")
    expect(listings.last).to_contain_text("题材资料未知")
    assert [[item["id"] for item in batch] for batch in evaluated(traffic)] == [
        ["plate", "plate"], ["harbor", "estuary"]]
    expect(rows.first).to_have_text("")
    page.get_by_role("button", name="搜索", exact=True).first.click()
    expect(rows.first).to_contain_text("读者标注")
    card.get_by_role("link").press("Enter")
    page.route("**/api/manga/mangadex/plate*", lambda r: r.fulfill(json=dict(title=TITLE, source_name="MangaDex",
        author="海图编制组", tags=["Sci-Fi", "Hydrography"], chapters=[], volumes=[])))
    page.get_by_role("dialog").get_by_role("button", name="MangaDex", exact=True).click()
    expect(page).to_have_title(TITLE + " · 漫画详情")
    note = page.locator(".topic-detail-result")
    expect(note).to_contain_text("读者标注")
    dialog = edit(page, PREFS)
    dialog.get_by_role("button", name="Hydrography · 读者标注").press("Enter")
    expect(dialog.get_by_role("textbox")).to_have_value(TOPIC+"\nSci-Fi\nHydrography")
    save(page, dialog)
    expect(note).to_contain_text("Hydrography")
    dialog = edit(page, PERSONAL)
    dialog.get_by_role("button", name="Sci-Fi · 读者标注").press("Enter")
    expect(dialog.get_by_role("textbox")).to_have_value("Sci-Fi")
    assert dialog.bounding_box()["width"] <= 390
    page.screenshot(path=tmp_path / "manga-detail-mobile.png")
    save(page, dialog)
    expect(note).to_contain_text("读者标注、个人备注")
    page.goto(base + "/manga_detail?source=mangadex&id=plate&catalog=local")
    expect(note).to_contain_text("读者标注、个人备注")
    dialog = edit(page, PERSONAL)
    dialog.get_by_role("textbox").fill("")
    save(page, dialog)
    expect(note).not_to_contain_text("个人备注")
    expect(note).to_contain_text("读者标注")
    dialog = edit(page, PREFS)
    dialog.get_by_role("textbox").fill("")
    save(page, dialog)
    expect(note.locator(".topic-advisory")).to_be_hidden()
    assert client.get(API+"preferences").json == {"topics": []}


def test_novel_category_bulk_limits_and_racing_editions(library):
    base, page, client, traffic = library
    assert client.put(API+"preferences", json=dict(topics=[TOPIC])).status_code == 200
    topic = {"origin":"source", "topic":TOPIC}
    invalid = [{"origin":"personal", "topic":TOPIC}, None, dict(topic, topic="量"*81),
               dict(topic, topic="线\x00段"), dict(topic, topic=5)]
    category = dict(title="测量文集", url="/measure")
    page.route("**/api/explore/sources", lambda r: r.fulfill(json={"sources":[
        dict(uid=SOURCE, name="港务档案馆", categories=[category])]}))
    books = [dict(book_url=URL+"/"+str(i), name=f"港口测量工作日志 {i}", genre="地质") for i in range(202)]
    books[0]["content_topics"] = [*invalid, topic, *[dict(topic, topic=f"港池 {i}") for i in range(140)]]
    books[1]["content_topics"] = []
    page.route("**/api/explore?*", lambda r: r.fulfill(json={"page":1, "books":books}))
    page.goto(base+"/explore")
    expect(page).to_have_title("小说榜单 · webnovel_rules")
    page.get_by_role("button", name="港务档案馆 · 1 个入口").click()
    page.get_by_role("button", name=category["title"]).click()
    cards = page.locator(".explore-book")
    expect(cards.first).to_contain_text("来源分类")
    expect(cards.nth(1)).to_contain_text("题材资料未知")
    expect(cards.last).to_contain_text("现有标注未匹配偏好")
    batches = evaluated(traffic)
    assert sorted(map(len, batches)) == [2, 200]
    assert len(next(w for batch in batches for w in batch if w["id"] == books[0]["book_url"])["evidence"]) == 128
    # Hold an older edition's positive evaluation through a source change on the detail page.
    page.evaluate("(versions) => sessionStorage.setItem('novel_detail_sources', JSON.stringify(versions))", [
        dict(source_uid=SOURCE, source_name="西卷", book_url=books[0]["book_url"]),
        dict(source_uid=SOURCE, source_name="东卷", book_url=URL+"/east", content_topics=[])])
    held = []
    page.route("**"+API+"evaluate", lambda r: held.append((r, r.fetch())), times=1)
    with page.expect_request("**"+API+"evaluate"):
        cards.first.get_by_role("link", name="查看详情").click()
    page.get_by_label("切换书源").select_option("1")
    note = page.locator(".topic-detail-result")
    expect(note).to_contain_text("题材资料未知")
    route, reply = held.pop()
    route.fulfill(response=reply)
    page.wait_for_load_state("networkidle")
    expect(note).to_contain_text("题材资料未知")
    expect(note).not_to_contain_text("来源分类")


@pytest.mark.parametrize("personal", [False, True])
def test_concurrent_editor_preserves_draft_and_can_retry(library, personal):
    base, page, client, traffic = library
    identity = dict(kind="novel", source=SOURCE, id=URL) if personal else {}
    path = API + ("personal" if personal else "preferences")
    page.goto(base + ("/novel_detail?" + urlencode(dict(source_uid=SOURCE, book_url=URL, name=TITLE))
                      if personal else "/"))
    dialog = edit(page, PERSONAL if personal else PREFS)
    # Simulate the other tab committing after this editor loaded.
    assert client.put(path, json=dict(identity, topics=[TOPIC], previous=[])).status_code == 200
    draft = dialog.get_by_role("textbox")
    draft.fill(CHART)
    dialog.get_by_role("button", name="保存").click()
    expect(dialog.get_by_role("status")).to_contain_text("其他页面已修改")
    expect(dialog.get_by_role("status")).to_contain_text(TOPIC)
    expect(draft).to_have_value(CHART)
    expect(dialog.get_by_role("button", name="保存")).to_be_disabled()
    dialog.get_by_role("button", name="重新读取").click()
    expect(draft).to_have_value(TOPIC)
    draft.fill("量"*81)
    dialog.get_by_role("button", name="保存").click()
    expect(dialog.get_by_role("status")).to_contain_text("80")
    draft.fill(TOPIC+"\n"+CHART)
    save(page, dialog)
    writes = [data for m, p, data in traffic if m == "PUT" and p == path]
    assert writes == [dict(identity, previous=[], topics=[CHART]), dict(identity, previous=[TOPIC], topics=[TOPIC, CHART])]


def test_manga_cached_group_refresh_and_evaluator_retry(library):
    base, page, client, traffic = library
    assert client.put(API+"preferences", json=dict(topics=[TOPIC, CHART])).status_code == 200
    versions = [dict(source="mangadex", id="west", source_name="西区图集", content_topics=[dict(topic=TOPIC, origin="community")]),
                dict(source="komiic", id="east", source_name="东区图集", content_topics=[])]
    original = dict(title=TITLE, sources=versions)
    # Seed the same session cache as a return from details, then deliver the new edition-only metadata.
    page.goto(base+"/manga")
    page.evaluate("entry => cacheMangaSearch(entry.title, '', 'mr', 1, [entry])", original)
    held = []
    page.route("**/search/stream?*", lambda r: held.append(r))
    page.goto(base+"/manga?"+urlencode(dict(q=TITLE)))
    rows = page.locator("#results .topic-advisory")
    expect(rows.first).to_contain_text("读者标注")
    expect(rows.last).to_contain_text("题材资料未知")
    latest = dict(title=TITLE, sources=[dict(versions[0], content_topics=[]),
                                       dict(versions[1], content_topics=[dict(topic=CHART, origin="source")])])
    page.route("**"+API+"evaluate", lambda r: r.fulfill(json={"results":[]}), times=1)
    held.pop().fulfill(content_type="text/event-stream", body="data: "+json.dumps(dict(
        finished=True, done=1, total=1, groups=[latest]))+"\n\n")
    expect(rows.first).to_contain_text("暂时无法读取题材提示")
    cutoff = len(traffic)
    rows.first.get_by_role("button", name="重试题材提示").click()
    expect(rows.first).to_contain_text("西区图集 · 题材资料未知")
    expect(rows.last).to_contain_text(CHART)
    expect(rows.last).to_contain_text("来源分类")
    assert [(m, path) for m, path, _ in traffic[cutoff:]] == [("POST", API+"evaluate")]


def test_personal_shelf_search_uses_catalog_provenance_and_edition_notes(library, monkeypatch, tmp_path):
    from engine.app_utils import book_key_of
    from server import state
    from test_content_evidence_imports import edition

    base, page, client, traffic = library
    books = tmp_path / "books"
    monkeypatch.setattr(state, "BOOKS_DIR", str(books))
    title = "港口注册工程师交班记录"
    keys = []
    # The second edition has the same searchable display tag in a non-Dublin-Core field.
    for subject in (f"<d:subject>{TOPIC}</d:subject>", f"<f:subject>{TOPIC}</f:subject>"):
        imported = client.post("/api/books/import?filename=shift.epub", data=edition(subject))
        assert imported.status_code == 201
        keys.append(imported.json["key"])
    online = books / book_key_of(SOURCE, URL)
    online.mkdir()
    (online / "_state.json").write_text(json.dumps(dict(
        book=dict(name=title, author="航测工程组", source_uid=SOURCE, book_url=URL,
                  tags=[CHART], content_topics=[dict(origin="source", topic=TOPIC)]),
        chapters=[dict(name="设备交接", url=URL+"/log")])))
    # A known favorite can be enriched by the existing local manga metadata cache.
    assert client.post("/api/shelves", json=dict(op="add", id="later", item=dict(
        title=title, kind="manga", source="mangadex", key="chart-plate", tags=[CHART]))).json["ok"]
    folder = tmp_path / "cache" / "mangadex" / "chart-plate"
    folder.mkdir(parents=True)
    (folder / "_info_full.json").write_text(json.dumps(dict(data=dict(
        id="chart-plate", title=title, content_topics=[dict(origin="community", topic=TOPIC)]))))

    page.route("**/api/manga/favorites/check-updates", lambda r: r.fulfill(json=dict(ok=True, started=0)))
    page.goto(base + "/library")
    page.get_by_role("link", name="跨书目搜索").click()
    form = page.locator("#catalog-form")
    form.get_by_role("searchbox").fill(title)
    with page.expect_response("**/api/shelves/search?*") as response:
        form.get_by_role("button", name="搜索", exact=True).click()
    expect(page).to_have_title("跨书目搜索 · 我的书架")
    rows = page.locator("#rows .shelf-row")
    expect(rows).to_have_count(4)
    catalog = {item["key"]: item for item in response.value.json()["entries"]}
    assert catalog[keys[0]]["content_topics"] == [CREDIT]
    assert catalog[keys[1]]["tags"] == [TOPIC] and catalog[keys[1]]["content_topics"] == []
    page.wait_for_load_state("networkidle")
    expect(rows.locator(".topic-advisory:visible")).to_have_count(0)

    dialog = edit(page, PREFS)
    dialog.get_by_role("textbox").fill(TOPIC + "\n" + CHART)
    cutoff = len(traffic)
    save(page, dialog)
    first = rows.filter(has=page.locator(f'a[href*="{keys[0]}"]'))
    other = rows.filter(has=page.locator(f'a[href*="{keys[1]}"]'))
    expect(first).to_contain_text("出版资料")
    expect(other).to_contain_text("题材资料未知，无法判断")
    expect(rows.filter(has=page.locator(f'a[href*="{online.name}"]'))).to_contain_text("来源分类")
    expect(rows.filter(has=page.locator('a[href*="chart-plate"]'))).to_contain_text("读者标注")
    batch, = evaluated(traffic[cutoff:])
    assert {(w["source"], w["id"]) for w in batch} == {
        ("local", keys[0]), ("local", keys[1]), (SOURCE, URL), ("mangadex", "chart-plate")}
    assert all(path.startswith(API) for _, path, _ in traffic[cutoff:])

    first.get_by_role("link").click()
    dialog = edit(page, PERSONAL)
    dialog.get_by_role("textbox").fill(CHART)
    save(page, dialog)
    expect(page.locator(".topic-detail-result")).to_contain_text("个人备注")
    page.go_back()
    expect(form.get_by_role("searchbox")).to_have_value(title)
    expect(first.locator(".topic-advisory")).to_contain_text(CHART)
    expect(first.locator(".topic-advisory")).to_contain_text("个人备注")
    expect(other.locator(".topic-advisory")).to_contain_text("题材资料未知，无法判断")
    expect(rows.filter(has_text="个人备注")).to_have_count(1)
    page.screenshot(path=tmp_path / "personal-shelf-advisories.png", full_page=True)


def test_legacy_shelf_rows_never_promote_display_tags_or_guess_identity(library):
    base, page, client, traffic = library
    # Older catalogs can lack an evidence array, or carry a partial identity.
    fixture = [dict(kind="novel", title=TITLE, source=SOURCE, url=URL, tags=[TOPIC]),
               dict(kind="novel", title=TITLE, key="local-ledger", cached=True, tags=[TOPIC]),
               dict(kind="manga", title=TITLE, key="missing-source", tags=[TOPIC], content_topics=[CREDIT]),
               dict(kind="novel", title=TITLE, source=SOURCE, tags=[TOPIC]),
               dict(kind="novel", title=TITLE, key="unresolved", source=None, tags=[TOPIC])]
    page.route("**/api/shelves/search?*", lambda r: r.fulfill(json=dict(
        entries=fixture, total=len(fixture), page=1, pages=1, offset=0)))
    page.set_viewport_size(dict(width=320, height=740))
    page.goto(base + "/shelves?view=search")
    rows = page.locator("#rows .shelf-row")
    expect(rows).to_have_count(5)
    page.wait_for_load_state("networkidle")
    expect(rows.locator(".topic-advisory:visible")).to_have_count(0)
    dialog = edit(page, PREFS)
    dialog.get_by_role("textbox").fill(TOPIC)
    save(page, dialog)
    expect(rows.locator('.topic-advisory[data-state="unknown"]:visible')).to_have_count(5)
    expect(rows.get_by_role("link")).to_have_count(2)
    expected = [dict(kind="novel", source=SOURCE, id=URL, evidence=[]),
                dict(kind="novel", source="local", id="local-ledger", evidence=[])]
    assert evaluated(traffic) == [expected, expected]
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    del fixture[:2]
    cutoff = len(traffic)
    page.reload()
    expect(rows.locator('.topic-advisory[data-state="unknown"]:visible')).to_have_count(3)
    assert evaluated(traffic[cutoff:]) == [[]]
