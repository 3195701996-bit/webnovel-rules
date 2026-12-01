"""Rendered edition management against the real shelf search and edition store."""
from urllib.parse import parse_qs, urlencode, urlsplit

from novel_detail_web_actions import open_novel_tools

from manga_detail_web_actions import open_manga_tools

import pytest
from test_cbz_import import archive, png

expect = pytest.importorskip("playwright.sync_api").expect

API = "/api/edition-links"
TITLE = "船闸检修交接记录"
LABEL = "轮机组校订本"
REMOTE_NOVEL = dict(kind="novel", source="survey", url="https://survey.example/" + "records/" * 20 + "log/%2F?rev=2&lang=zh", title=TITLE)
REMOTE_MANGA = dict(kind="manga", source="mangadex", key="lock-atlas", title=TITLE)


@pytest.fixture
def library(reader_browser, isolated_comic_library, monkeypatch, tmp_path):
    from server import novel_api, state

    client, _ = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
    monkeypatch.setattr(novel_api, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))

    base, page = reader_browser
    errors, traffic = [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type in ("warning", "error") else None)
    page.on("request", lambda r: traffic.append((r.method, urlsplit(r.url), r.post_data_json if r.post_data else None)))
    page.route("**/api/search-detail", lambda r: r.fulfill(json=dict(ok=True, name=TITLE)))
    page.route("**/api/search-toc", lambda r: r.fulfill(json=dict(ok=True, chapters=[])))
    page.route("**/api/manga/mangadex/lock-atlas", lambda r: r.fulfill(json=dict(title=TITLE, chapters=[])))
    page.route("**/api/net-ips?*", lambda r: r.fulfill(json={"ips": []}))

    for work in (REMOTE_NOVEL, REMOTE_MANGA):
        assert client.post("/api/shelves", json=dict(op="add", id="later", item=work)).status_code == 200
    yield client, base, page, traffic
    assert not [e for e in errors if "409 (CONFLICT)" not in e], errors
    assert not page.locator("vite-error-overlay, nextjs-portal").count()


def local_work(client, kind):
    if kind == "novel":
        name, endpoint = TITLE + ".txt", "/api/books/import"
        data = "第一章 交班记录\n轮机班组已核验启闭机油位。".encode()
    else:
        name, endpoint = TITLE + ".cbz", "/api/manga/import"
        data = archive([("泵站机房/01.png", png("#31546b"))])
    response = client.post(endpoint, query_string=dict(filename=name), data=data)
    assert response.status_code == 201, response.json
    work = dict(kind=kind, key=response.json["key"], title=TITLE)
    if kind == "manga":
        work.update(source="local_cbz", local=True)
    return work


def detail_url(work):
    if work["kind"] == "manga":
        q = dict(source=work["source"], id=work["key"])
        if work.get("local"):
            q["catalog"] = "local"
        return "/manga_detail?" + urlencode(q)
    q = dict(source_uid=work["source"], book_url=work["url"]) if "url" in work else dict(key=work["key"])
    return "/novel_detail?" + urlencode(dict(q, name=work["title"]))


def snapshot(client, work):
    query = dict(work)
    if query.get("local"):
        query["local"] = "1"
    response = client.get(API, query_string=query)
    assert response.status_code == 200, response.data
    return response.json


def change(client, work, action, **fields):
    revision = snapshot(client, work)["revision"]
    response = client.post(API, json=dict(work=work, revision=revision, action=action, **fields))
    assert response.status_code == 200, response.data
    return response.json


def button(scope, name):
    return scope.get_by_role("button", name=name, exact=True)


def open_versions(page):
    if urlsplit(page.url).path == "/novel_detail":
        open_novel_tools(page)
    else:
        open_manga_tools(page)
    button(page, "作品版本").press("Enter")
    dialog = page.get_by_role("dialog", name="作品版本")
    expect(button(dialog, "关联版本")).to_be_focused()
    expect(button(dialog, "重新读取版本")).to_be_hidden()
    return dialog


def choose(dialog, description, query=TITLE):
    button(dialog, "关联版本").press("Enter")
    field = dialog.get_by_role("searchbox", name="在书库中查找")
    expect(field).to_be_focused()
    field.fill(query)
    field.press("Enter")
    button(dialog.get_by_role("article").filter(has_text=description), "选择").press("Enter")
    expect(button(dialog, "确认关联")).to_be_focused()


def edition_posts(traffic):
    return [body for method, url, body in traffic if method == "POST" and url.path == API]


@pytest.mark.parametrize(("kind", "width"), [("novel", 1180), ("manga", 360)])
def test_link_manage_open_and_read_original_edition(library, kind, width, tmp_path):
    client, base, page, traffic = library
    local = local_work(client, kind)
    remote = REMOTE_NOVEL if kind == "novel" else REMOTE_MANGA
    identity = remote.get("url") or remote["key"]
    local_description = "本地书库" if kind == "novel" else "本地目录 · CBZ"
    if kind == "novel":
        positions = tmp_path / "progress.json"
        remote_key = snapshot(client, remote)["editions"][0]["key"]
        for key, chapter, percent in [(local["key"], 1, 24), (remote_key, 7, 68)]:
            assert client.post(f"/api/books/{key}/progress", json=dict(idx=chapter, pct=percent)).status_code == 200
    else:
        positions = tmp_path / "history.json"
        chapter = client.get("/api/manga/local_cbz/" + local["key"]).json["chapters"][0]["id"]
        for work, chapter_id, index in [(local, chapter, 0), (remote, "engine-room", 6)]:
            saved = client.post("/api/manga/history", json=dict(source=work["source"], comic_id=work["key"],
                                chapter_id=chapter_id, idx=index, pos="1", title=TITLE))
            assert saved.status_code == 200, saved.json
    original_positions = positions.read_bytes()
    # Two preferred singletons and a same-title sibling already linked to the candidate.
    sibling = dict(remote, title="机房设备附图")
    sibling.update({"url":identity + "#plates"} if kind == "novel" else {"key":"pump-atlas"})
    other_revision = change(client, remote, "link", other=sibling, other_revision="0")["revision"]
    preferred = change(client, remote, "prefer")["revision"]
    assert preferred != other_revision
    page.set_viewport_size(dict(width=width, height=800))
    page.goto(base + detail_url(local))
    expect(page).to_have_title(TITLE if kind == "novel" else TITLE + " · 漫画详情")
    expect(page.locator("#title")).to_have_text(TITLE)
    dialog = open_versions(page)
    rows = dialog.get_by_role("article")
    expect(rows).to_have_count(1)
    button(rows.first, "阅读副本").press("Enter")
    expect(button(rows.first, "阅读副本")).to_have_attribute("aria-pressed", "true")
    choose(dialog, remote["source"])
    expect(dialog.get_by_role("status")).to_contain_text("2 个版本")
    assert not any(body["action"] == "link" for body in edition_posts(traffic))
    button(dialog, "确认关联").press("Enter")
    expect(rows).to_have_count(3)
    linked = edition_posts(traffic)[-1]
    assert linked == dict(work=local, action="link", other=remote, revision=linked["revision"], other_revision=preferred)
    assert linked["revision"] != "0"
    assert all(parse_qs(url.query)["kind"] == [kind] for _, url, _ in traffic if url.path == "/api/shelves/search")
    here = rows.filter(has_text="当前版本")
    other = rows.filter(has=page.get_by_role("heading", name=TITLE, exact=True)).filter(has_text=remote["source"])
    expect(button(here, "阅读副本")).to_have_attribute("aria-pressed", "true")
    expect(button(other, "阅读副本")).to_have_attribute("aria-pressed", "false")
    button(here, "阅读副本").press("Enter")
    expect(button(here, "阅读副本")).to_have_attribute("aria-pressed", "false")
    button(other, "阅读副本").press("Enter")
    expect(button(other, "阅读副本")).to_have_attribute("aria-pressed", "true")
    button(other, "已持有").press("Enter")
    expect(button(other, "已持有")).to_have_attribute("aria-pressed", "true")
    expect(button(other, "已持有")).to_be_focused()
    button(other, "版本名称").press("Enter")
    dialog.get_by_role("textbox", name="版本名称").fill(LABEL)
    dialog.get_by_role("textbox").press("Enter")
    named = rows.filter(has=page.get_by_role("heading", name=LABEL))
    expect(named).to_contain_text(remote["source"])
    expect(named).not_to_contain_text(identity)
    expect(here).to_contain_text(local_description)
    expect(here).not_to_contain_text(local["key"])
    assert dialog.evaluate("""d => d.scrollWidth <= d.clientWidth && [...d.querySelectorAll('button,a')]
        .filter(e => e.getClientRects().length).every(e => e.getBoundingClientRect().right <= innerWidth)""")
    page.screenshot(path=tmp_path / f"{kind}-versions.png")
    named.get_by_role("link", name="打开详情").press("Enter")
    assert page.url == base + detail_url(remote)
    dialog = open_versions(page)
    expect(dialog.get_by_role("article").filter(has_text="当前版本")).to_contain_text(LABEL)
    dialog.get_by_role("article").filter(has_text=local_description).get_by_role("link", name="打开详情").press("Enter")
    assert page.url == base + detail_url(local)
    expect(page.locator("#title")).to_have_text(TITLE)
    assert positions.read_bytes() == original_positions
    # Choosing the online reading copy leaves explicit local chapters on their offline path.
    if kind == "novel":
        page.locator("#chap-list .chap-item.dl").first.click()
        page.wait_for_url("**/reader/*")
        assert urlsplit(page.url).path.endswith("/reader/" + local["key"])
        assert parse_qs(urlsplit(page.url).query)["ch"] == ["1"]
        expect(page.get_by_text("轮机班组已核验启闭机油位。", exact=False).first).to_be_visible()
    else:
        page.locator("#chapters .chap-item").first.click()
        page.wait_for_url("**/manga_reader?*")
        q = parse_qs(urlsplit(page.url).query)
        assert (q["cid"], q["source"], q["catalog"]) == ([local["key"]], ["local_cbz"], ["local"])
        page.wait_for_function("() => document.querySelector('#stage img')?.naturalWidth > 0")
    page.go_back()
    expect(page).to_have_url(base + detail_url(local))
    dialog = open_versions(page)
    target = dialog.get_by_role("article").filter(has_text=LABEL)
    button(target, "已持有").click()
    expect(button(target, "已持有")).to_have_attribute("aria-pressed", "false")
    button(target, "版本名称").click()
    dialog.get_by_role("textbox").fill("")
    button(dialog, "保存名称").click()
    expect(target).to_have_count(0)
    page.once("dialog", lambda prompt: prompt.accept())
    button(other, "解除关联").click()
    expect(rows).to_have_count(2)
    expect(here).to_contain_text(local_description)
    expect(here).not_to_contain_text(local["key"])
    assert len(snapshot(client, remote)["editions"]) == 1
    expect(other).to_have_count(0)
    page.keyboard.press("Escape")
    expect(button(page, "作品版本")).to_be_focused()


@pytest.mark.parametrize("stale_work", ["candidate", "member"])
def test_stale_edits_require_fresh_selection_or_revision(library, stale_work):
    client, base, page, traffic = library
    local = local_work(client, "novel")
    if stale_work == "member":
        change(client, local, "link", other=REMOTE_NOVEL, other_revision="0")
    page.goto(base + detail_url(local))
    dialog = open_versions(page)
    if stale_work == "candidate":
        choose(dialog, "在线书源 · survey")
        change(client, REMOTE_NOVEL, "label", label="夜班校样")
        submit = button(dialog, "确认关联")
    else:
        member = dialog.get_by_role("article").filter(has_text="在线书源 · survey")
        button(member, "版本名称").press("Enter")
        dialog.get_by_role("textbox").fill("值班校样")
        # A second writer detached the target; the old group revision cannot rename it.
        change(client, REMOTE_NOVEL, "unlink")
        submit = button(dialog, "保存名称")
    with page.expect_response(lambda r: urlsplit(r.url).path == API and r.request.method == "POST") as reply:
        submit.press("Enter")
    assert reply.value.status == 409
    expect(dialog.get_by_role("status")).to_contain_text("版本资料")
    expect(button(dialog, "重新读取版本")).to_be_focused()
    button(dialog, "重新读取版本").press("Enter")
    expect(dialog.get_by_role("article")).to_have_count(1)
    expect(dialog.get_by_role("article").get_by_role("link", name="打开详情")).to_have_attribute("href", detail_url(local))
    assert len(edition_posts(traffic)) == 1
    assert snapshot(client, REMOTE_NOVEL)["editions"][0]["label"] == ("夜班校样" if stale_work == "candidate" else "")
    if stale_work == "candidate":
        choose(dialog, "在线书源 · survey")
        button(dialog, "确认关联").click()
        expect(dialog.get_by_role("article")).to_have_count(2)
        assert edition_posts(traffic)[-1]["other_revision"] != "0"


def test_changed_source_and_query_discard_late_reads(library):
    client, base, page, traffic = library
    local_work(client, "novel")
    east = dict(REMOTE_NOVEL, url=REMOTE_NOVEL["url"] + "#night")
    change(client, east, "label", label="夜班记录")
    page.goto(base + "/shelves")
    versions = [dict(source_uid=w["source"], book_url=w["url"], source_name=n)
                for w, n in [(REMOTE_NOVEL, "日班"), (east, "夜班")]]
    page.evaluate("v => sessionStorage.setItem('novel_detail_sources', JSON.stringify(v))", versions)
    page.goto(base + detail_url(REMOTE_NOVEL))
    held = []
    page.route("**/api/edition-links?*", lambda r: held.append((r, r.fetch())), times=1)
    open_novel_tools(page)
    with page.expect_request("**/api/edition-links?*"):
        button(page, "作品版本").press("Enter")
    dialog = page.get_by_role("dialog", name="作品版本")
    expect(dialog.get_by_role("status")).to_have_text("正在读取版本…")
    page.keyboard.press("Escape")
    page.get_by_label("切换书源").select_option("1")
    dialog = open_versions(page)
    r, response = held.pop()
    r.fulfill(response=response)
    expect(dialog.get_by_role("heading", name="夜班记录")).to_be_visible()
    assert urlsplit(page.url).path == "/novel_detail" and parse_qs(urlsplit(page.url).query)["book_url"] == [east["url"]]

    page.route("**/api/shelves/search?*", lambda r: held.append((r, r.fetch())), times=1)
    with page.expect_request("**/api/shelves/search?*"):
        button(dialog, "关联版本").press("Enter")
    query = dialog.get_by_role("searchbox")
    query.fill("无此交接记录")
    query.press("Enter")
    expect(dialog.get_by_role("status")).to_contain_text("没有可关联")
    r, response = held.pop()
    r.fulfill(response=response)
    expect(dialog.get_by_role("article")).to_have_count(0)
    query.fill(TITLE)
    query.press("Enter")
    # The selected candidate's preview also becomes obsolete when the user backs out.
    page.route("**/api/edition-links?*", lambda r: held.append((r, r.fetch())), times=1)
    with page.expect_request("**/api/edition-links?*"):
        button(dialog.get_by_role("article").filter(has_text="本地书库"), "选择").press("Enter")
    button(dialog, "返回搜索").press("Enter")
    expect(query).to_be_focused()
    r, response = held.pop()
    r.fulfill(response=response)
    expect(dialog.get_by_role("article").filter(has_text="本地书库")).to_be_visible()
    expect(button(dialog, "确认关联")).to_have_count(0)
    assert not edition_posts(traffic)


def test_reopen_during_pending_save_reads_committed_revision(library):
    client, base, page, traffic = library
    work = local_work(client, "novel")
    page.goto(base + detail_url(work))
    dialog = open_versions(page)
    held = []
    page.route("**/api/edition-links", lambda r: held.append(r), times=1)
    with page.expect_request("**/api/edition-links"):
        button(dialog, "已持有").press("Enter")
    page.keyboard.press("Escape")
    button(page, "作品版本").press("Enter")
    expect(dialog.get_by_role("status")).to_have_text("正在读取版本…")
    assert sum(method == "GET" and url.path == API for method, url, _ in traffic) == 1
    held.pop().continue_()
    expect(button(dialog, "已持有")).to_have_attribute("aria-pressed", "true")
    assert snapshot(client, work)["editions"][0]["owned"] is True
    assert len(edition_posts(traffic)) == 1


def test_pick_downloaded_candidate_offline_then_use_online_route_when_copy_removed(library, tmp_path):
    import json
    from engine.app_utils import book_key_of
    from test_short_chapters_web import write_book

    client, base, page, _ = library
    anchor = local_work(client, "novel")
    key = book_key_of(REMOTE_NOVEL["source"], REMOTE_NOVEL["url"])
    state_file = write_book(tmp_path / "books", key, TITLE, [("机房检查", "校核扭矩记录。")])
    data = json.loads(state_file.read_text())
    data["book"].update(source_uid=REMOTE_NOVEL["source"], book_url=REMOTE_NOVEL["url"])
    state_file.write_text(json.dumps(data))
    page.goto(base + detail_url(anchor))
    dialog = open_versions(page)
    choose(dialog, "本地书库 · survey")
    expect(dialog).to_contain_text("本地书库 · survey")
    button(dialog, "确认关联").click()
    cached = dialog.get_by_role("article").filter(has_text="本地书库 · survey")
    cached.get_by_role("link", name="打开详情").press("Enter")
    assert parse_qs(urlsplit(page.url).query)["key"] == [key]
    expect(page.locator(".chap-item.dl")).to_contain_text("机房检查")
    page.go_back()
    state_file.parent.rename(tmp_path / "removed-copy")
    dialog = open_versions(page)
    dialog.get_by_role("article").filter(has_text="在线书源 · survey").get_by_role("link", name="打开详情").click()
    assert page.url == base + detail_url(REMOTE_NOVEL)
    expect(page.locator("#title")).to_have_text(TITLE)


@pytest.mark.parametrize("kind", ["novel", "manga"])
def test_tied_imports_keep_compact_distinct_descriptions_and_exact_routes(library, tmp_path, kind):
    from test_short_chapters_web import write_book

    client, base, page, traffic = library
    anchor = REMOTE_NOVEL if kind == "novel" else REMOTE_MANGA
    local = local_work(client, kind)
    if kind == "novel":
        # Match the leading and trailing characters; truncating both ends would still collide.
        key = local["key"]
        different = "a" if key[30] != "a" else "b"
        second = dict(local, key=key[:30] + different + key[31:])
        write_book(tmp_path / "books", second["key"], TITLE, [("闸门检查", "复核轴承间隙。")])
    else:
        raw = archive([("液压巡检/01.png", png("#345a68"))])
        imported = client.post("/api/manga/import", query_string=dict(filename=TITLE + ".cbz"), data=raw)
        assert imported.status_code == 201
        second = dict(local, key=imported.json["key"])

    page.set_viewport_size(dict(width=320, height=740))
    page.goto(base + detail_url(anchor))
    dialog = open_versions(page)
    button(dialog, "关联版本").press("Enter")
    picks = dialog.get_by_role("article", name=TITLE, exact=True)
    expect(picks).to_have_count(2)
    descriptions = picks.locator(".edition-route").all_text_contents()
    assert len(set(descriptions)) == 2
    assert all("#" in text and len(text) < 42 for text in descriptions)
    page.screenshot(path=tmp_path / f"{kind}-choices-320.png")
    button(picks.filter(has_text=descriptions[0]), "选择").press("Enter")
    expect(dialog).to_contain_text(descriptions[0])
    button(dialog, "确认关联").press("Enter")
    rows = dialog.get_by_role("article")
    expect(rows).to_have_count(2)
    chosen = edition_posts(traffic)[-1]["other"]
    remaining = local if chosen["key"] == second["key"] else second
    button(dialog, "关联版本").press("Enter")
    expect(picks).to_have_count(1)
    expect(picks).not_to_contain_text("#")
    button(picks, "选择").press("Enter")
    button(dialog, "确认关联").press("Enter")
    expect(rows).to_have_count(3)
    assert edition_posts(traffic)[-1]["other"] == remaining

    tied = rows.filter(has_text="#")
    expect(tied).to_have_count(2)
    by_route = {row.get_by_role("link").get_attribute("href"): row.locator(".edition-route").inner_text()
                for row in tied.all()}
    assert set(by_route) == {detail_url(local), detail_url(second)}
    assert set(by_route.values()) == set(descriptions)
    assert by_route[detail_url(chosen)] == descriptions[0]
    for work in [local, second]:
        expect(dialog).not_to_contain_text(work["key"])
    assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")

    tied.filter(has_text=descriptions[0]).get_by_role("link").press("Enter")
    assert page.url == base + detail_url(chosen)
    dialog = open_versions(page)
    here = dialog.get_by_role("article").filter(has_text="当前版本")
    expect(here).to_contain_text(descriptions[0])
    button(here, "版本名称").press("Enter")
    expect(dialog).to_contain_text(descriptions[0])
    dialog.get_by_role("textbox").fill("机务校订本")
    button(dialog, "保存名称").press("Enter")
    expect(here).to_contain_text("机务校订本")
    expect(dialog).not_to_contain_text("#")
    expect(here.get_by_role("link")).to_have_attribute("href", detail_url(chosen))
    page.screenshot(path=tmp_path / f"{kind}-named-320.png")


def test_missing_key_only_copy_keeps_metadata_and_has_no_online_route(library, tmp_path):
    from test_short_chapters_web import write_book

    client, base, page, traffic = library
    anchor = local_work(client, "novel")
    # A legacy downloaded folder can have an ordinary key and no fetchable URL.
    legacy = dict(kind="novel", key="survey_older_copy", title="船闸现场记录")
    metadata = write_book(tmp_path / "books", legacy["key"], legacy["title"], [("夜间检查", "核验备用油泵。")])
    change(client, anchor, "link", other=legacy, other_revision="0")
    page.set_viewport_size(dict(width=320, height=740))
    page.goto(base + detail_url(anchor))
    dialog = open_versions(page)
    row = dialog.get_by_role("article", name=legacy["title"])
    expect(row.get_by_role("link")).to_have_attribute("href", detail_url(legacy))
    page.keyboard.press("Escape")
    folder = metadata.parent
    folder.rename(tmp_path / "unmounted")
    dialog = open_versions(page)
    expect(row).to_contain_text("本地文件不可用")
    expect(row).not_to_contain_text("在线")
    open_link = row.get_by_role("link", name="打开详情")
    expect(open_link).to_be_disabled()
    assert open_link.get_attribute("href") is None
    button(row, "已持有").press("Enter")
    expect(button(row, "已持有")).to_have_attribute("aria-pressed", "true")
    button(row, "阅读副本").press("Enter")
    expect(button(row, "阅读副本")).to_have_attribute("aria-pressed", "true")
    button(row, "版本名称").press("Enter")
    dialog.get_by_role("textbox").fill("存档本")
    button(dialog, "保存名称").press("Enter")
    renamed = dialog.get_by_role("article", name="存档本")
    expect(renamed.get_by_role("link")).to_be_disabled()
    expect(button(renamed, "解除关联")).to_be_enabled()
    assert all(body["work"] == legacy for body in edition_posts(traffic))
    page.screenshot(path=tmp_path / "unavailable-320.png")
    page.keyboard.press("Escape")
    (tmp_path / "unmounted").rename(folder)
    dialog = open_versions(page)
    expect(renamed.get_by_role("link")).to_have_attribute("href", detail_url(legacy))
    renamed.get_by_role("link").press("Enter")
    expect(page.locator(".chap-item.dl")).to_contain_text("夜间检查")
