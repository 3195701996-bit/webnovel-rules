"""Chromium downloads navigation with isolated novel and manga queues."""
import json
from urllib.parse import urlencode, urlsplit

import pytest

from engine.manga.download_manager import DownloadManager

expect = pytest.importorskip("playwright.sync_api").expect
PREVIEW = "/api/download-links/preview"
NOVEL_URL = "https://station.example/books/tide"
MANGA_URL = "/manga_detail?" + urlencode({"source": "xkcd", "id": "741", "name": "潮位图册"})
MANGA_PATH = "/api/manga/xkcd/741/download"


@pytest.fixture
def downloads(reader_browser, isolated_comic_library, monkeypatch):
    from server import manga_api, novel_api, state

    client, root = isolated_comic_library
    tasks = {}
    manager = DownloadManager(str(root / "manga-queue.json"))
    for module in (state, novel_api):
        monkeypatch.setattr(module, "_tasks", tasks)
        monkeypatch.setattr(module, "BOOKS_DIR", str(root / "books"))
        monkeypatch.setattr(module, "_manga_dl", manager)
    monkeypatch.setattr(manga_api, "_manga_dl", manager)
    monkeypatch.setattr(state, "TASKS_DIR", str(root / "tasks"))
    # Stop at the worker boundary. Both POST handlers register and persist their real queue entries.
    monkeypatch.setattr(state, "_run_task", lambda _tid: None)
    monkeypatch.setattr(manager, "_kick_workers", lambda: None)

    base, page = reader_browser
    errors, posts, console = [], [], []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda msg: console.append(msg.text) if msg.type in ("warning", "error") else None)
    page.on("request", lambda r: posts.append((urlsplit(r.url).path, r.post_data_json))
            if r.method == "POST" else None)
    page.goto(base + "/")
    page.get_by_role("navigation", name="主导航").get_by_role("link", name="下载").click()
    expect(page).to_have_url(base + "/tasks_page")
    expect(page).to_have_title("下载进度 · webnovel_rules")
    expect(page.get_by_role("heading", name="下载进度")).to_be_visible()
    expect(page.locator("#tasks")).to_contain_text("暂时没有下载任务")
    yield client, root, manager, page, posts
    assert not errors
    expected_http_errors = ("Failed to load resource: the server responded with a status of 409 ",
                            "Failed to load resource: the server responded with a status of 503 ")
    assert not [msg for msg in console if not msg.startswith(expected_http_errors)]
    assert not page.locator("vite-error-overlay, nextjs-portal").count()


def drop_uris(page, text):
    # Native Chromium drag events with the standard browser link payload.
    session = page.context.new_cdp_session(page)
    data = {"items": [{"mimeType": "text/uri-list", "data": text},
                      {"mimeType": "text/plain", "data": "链接显示名称"}], "dragOperationsMask": 1}
    target = page.locator("#download-links summary")
    # A long list of background jobs can place the target below the viewport.
    target.hover()
    box = target.bounding_box()
    for kind in ("dragEnter", "dragOver", "drop"):
        session.send("Input.dispatchDragEvent", {"type": kind, "x": box["x"] + 25, "y": box["y"] + 10, "data": data})
    session.detach()


def paste_on_page(page, text):
    # Deliver an isolated clipboard payload without accessing the operating system clipboard.
    page.locator("h1").evaluate("""(target, value) => {
        const data = new DataTransfer(); data.setData('text/plain', value);
        target.dispatchEvent(new ClipboardEvent('paste', {bubbles:true, cancelable:true, clipboardData:data}));
    }""", text)


@pytest.mark.parametrize("width", [320, 1280])
def test_ambiguous_alias_partial_queue_and_retry(downloads, width, monkeypatch):
    from engine import source_mgr

    client, root, manager, page, posts = downloads
    page.set_viewport_size({"width": width, "height": 760})
    panel = page.locator("#download-links")
    origin = page.url.removesuffix("/tasks_page")

    def detail(source, url):
        return "/novel_detail?" + urlencode({"source_uid": source, "book_url": url, "name": "港区测绘手记"})

    rules = [{"uid": uid, "bookSourceName": "测绘室", "bookSourceUrl": "https://station.example"}
             for uid in ("east", "west")]
    monkeypatch.setattr(source_mgr, "load_enabled", lambda: list(rules))
    alias = detail("west", NOVEL_URL)
    invalid = "https://unlisted.example/missing"
    unchecked = origin + detail("east", "https://station.example/books/other")
    manga_url = origin + MANGA_URL
    paste_on_page(page, NOVEL_URL + "\n" + alias)
    drop_uris(page, f"# comment\r\n{manga_url}\r\n{invalid}\r\n{unchecked}")
    urls = [NOVEL_URL, alias, manga_url, invalid, unchecked]
    expect(panel.get_by_role("textbox")).to_have_value("\n".join(urls))
    assert page.url.endswith("/tasks_page")
    preview_button = panel.get_by_role("button", name="预览链接")
    preview_button.press("Enter")
    rows = panel.get_by_role("listitem")
    expect(rows).to_have_count(5)
    assert posts == [(PREVIEW, {"links": urls})]
    assert client.get("/api/tasks").json == {"tasks": []}
    first, duplicate, manga, bad, extra = rows.all()
    confirm = panel.get_by_role("button", name="确认加入下载队列", exact=False)
    expect(confirm).to_be_disabled()
    expect(first.get_by_role("checkbox")).to_be_disabled()
    expect(bad).to_contain_text("找不到支持此作品地址的已启用书源")
    first.get_by_role("combobox").select_option(label="小说 · 测绘室 · west · tide")
    expect(duplicate.get_by_role("checkbox")).to_be_disabled()
    expect(duplicate).to_contain_text("与第 1 项为同一作品")
    first.get_by_role("checkbox").check()
    manga.get_by_role("checkbox").check()
    expect(extra.get_by_role("checkbox")).not_to_be_checked()
    assert panel.evaluate("p => p.scrollWidth <= p.clientWidth && document.documentElement.scrollWidth <= innerWidth")
    # A real queue reservation produces the original endpoint's 409 message.
    manager._media_deleting.add("xkcd:741")
    confirm.press("Enter")
    expect(manga).to_contain_text("正在删除本地漫画内容")
    expect(first).to_contain_text("已加入下载队列")
    expect(first.get_by_role("checkbox")).to_be_disabled()
    expect(first.get_by_role("combobox")).to_be_disabled()
    expect(duplicate.get_by_role("checkbox")).to_be_disabled()
    recorded = client.get("/api/tasks").json["tasks"]
    assert [(r["source_uid"], r["book_url"]) for r in recorded] == [("west", NOVEL_URL)]
    assert posts[1:] == [("/api/tasks", {"source_uid": "west", "book_url": NOVEL_URL}), (MANGA_PATH, {"title": "潮位图册"})]
    manga.scroll_into_view_if_needed()
    page.screenshot(path=root / f"download-links-{width}.png")
    manager._media_deleting.clear()
    manga.get_by_role("button", name="重试此项").press("Enter")
    expect(manga).to_contain_text("已加入下载队列")
    expect(page.locator("#tasks tr[data-task-id]")).to_have_count(2)
    assert [p for p, _ in posts] == [PREVIEW, "/api/tasks", MANGA_PATH, MANGA_PATH]
    assert {r["source_uid"] for r in client.get("/api/tasks").json["tasks"]} == {"west", "xkcd"}
    assert json.loads(next((root / "tasks").glob("*.json")).read_text())["book_url"] == NOVEL_URL
    persisted = json.loads((root / "manga-queue.json").read_text())["xkcd:741"]
    assert (persisted["title"], persisted["status"]) == ("潮位图册", "queued")
    rules.append({"uid": "new", "bookSourceName": "补录本", "bookSourceUrl": "https://unlisted.example"})
    bad.get_by_role("button", name="重新识别").click()
    expect(bad.get_by_role("checkbox")).to_be_enabled()
    expect(bad.get_by_role("checkbox")).not_to_be_checked()
    assert posts[-1] == (PREVIEW, {"links": [invalid]})
    preview_button.click()
    expect(first.get_by_role("checkbox")).to_be_disabled()
    expect(first).to_contain_text("已加入下载队列")
    expect(duplicate).to_contain_text("同一作品已加入下载队列")
    expect(confirm).to_be_disabled()
    assert len([p for p, _ in posts if p != PREVIEW]) == 3
    expect(first.get_by_role("combobox")).to_have_count(0)
    task = recorded[0]
    page.locator("#tasks").get_by_role("link", name="详情").click()
    expect(page).to_have_url(origin + "/task/" + task["id"])
    expect(page.locator("#log")).to_contain_text("west")
    page.go_back()
    expect(page).to_have_url(origin + "/tasks_page")
    expect(panel.get_by_role("textbox")).to_have_value("\n".join(urls))
    preview_button.click()
    expect(first).to_contain_text("已加入下载队列")
    expect(first.get_by_role("checkbox")).to_be_disabled()
    expect(confirm).to_be_disabled()
    assert [p for p, _ in posts if p != PREVIEW] == ["/api/tasks", MANGA_PATH, MANGA_PATH]


def test_limits_failed_preview_and_edited_draft(downloads):
    _, _, _, page, posts = downloads
    panel = page.locator("#download-links")
    panel.locator("summary").press("Enter")
    text = panel.get_by_role("textbox")
    preview = panel.get_by_role("button", name="预览链接")
    urls = [f"https://station.example/books/{i}" for i in range(101)]
    text.fill("\n".join(urls))
    preview.click()
    expect(panel.get_by_role("status")).to_contain_text("101 行")
    assert not posts
    text.fill("\n".join(urls[:100]))
    page.route("**" + PREVIEW, lambda route: route.fulfill(status=503, json={"error": "书库暂不可用"}), times=1)
    preview.click()
    expect(panel.get_by_role("status")).to_contain_text("书库暂不可用")
    expect(text).to_have_value("\n".join(urls[:100]))
    assert posts == [(PREVIEW, {"links": urls[:100]})]
    received = []
    page.route("**" + PREVIEW, lambda route: received.append(route))
    with page.expect_request(lambda r: urlsplit(r.url).path == PREVIEW):
        preview.click()
    text.fill(NOVEL_URL)
    received[0].fulfill(json={"items": [{"url": urls[0], "error": "旧结果"}]})
    expect(panel.get_by_role("region", name="链接预览")).to_be_hidden()
    expect(text).to_have_value(NOVEL_URL)
    assert all(path == PREVIEW for path, _ in posts)


def test_preview_100_lines_select_all_keeps_distinct_sources(downloads):
    client, _, _, page, posts = downloads
    panel = page.locator("#download-links")
    panel.locator("summary").click()
    links = [f"https://xkcd.com/{i}/" for i in range(1, 98)]
    links.extend(["https://xkcd.tw/1/", "/manga_detail?source=xkcd&id=1", "not-a-work-link"])
    panel.get_by_role("textbox").fill("\n".join(links))
    panel.get_by_role("button", name="预览链接").click()
    rows = panel.get_by_role("listitem")
    expect(rows).to_have_count(100)
    expect(rows.nth(98)).to_contain_text("与第 1 行重复")
    expect(rows.nth(99).get_by_role("checkbox")).to_be_disabled()
    all_ready = panel.get_by_role("checkbox", name="全选可加入项")
    all_ready.check()
    expect(panel.get_by_role("button", name="确认加入下载队列（98）")).to_be_enabled()
    expect(rows.nth(97).get_by_role("checkbox")).to_be_checked()
    all_ready.uncheck()
    expect(panel.get_by_role("button", name="确认加入下载队列（0）")).to_be_disabled()
    assert posts == [(PREVIEW, {"links": links})]
    assert not client.get("/api/tasks").json["tasks"]


def test_repeated_ambiguous_url_allows_separate_confirmed_sources(downloads, monkeypatch):
    from engine import source_mgr

    client, _, _, page, posts = downloads
    rules = [{"uid": uid, "bookSourceName": uid, "bookSourceUrl": "https://station.example"}
             for uid in ("east", "west")]
    monkeypatch.setattr(source_mgr, "load_enabled", lambda: rules)
    panel = page.locator("#download-links")
    paste_on_page(page, f"{NOVEL_URL}\n{NOVEL_URL}")
    preview = panel.get_by_role("button", name="预览链接")
    preview.click()
    rows = panel.get_by_role("listitem")
    expect(rows).to_have_count(2)
    east, west = rows.all()
    for row in (east, west):
        row.get_by_role("combobox").select_option(label="小说 · east · tide")
    expect(west.get_by_role("checkbox")).to_be_disabled()
    east.get_by_role("checkbox").check()
    submit = panel.get_by_role("button", name="确认加入下载队列", exact=False)
    submit.click()
    expect(east).to_contain_text("已加入下载队列")
    preview.click()
    expect(east.get_by_role("combobox")).to_have_count(0)
    west.get_by_role("combobox").select_option(label="小说 · west · tide")
    west.get_by_role("checkbox").check()
    submit.click()
    expect(west).to_contain_text("已加入下载队列")
    tasks = client.get("/api/tasks").json["tasks"]
    assert {(t["source_uid"], t["book_url"]) for t in tasks} == {("east", NOVEL_URL), ("west", NOVEL_URL)}
    assert [path for path, _ in posts] == [PREVIEW, "/api/tasks", PREVIEW, "/api/tasks"]
