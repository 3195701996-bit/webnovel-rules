"""Choose a tracking edition in Chrome and still read an alternate release by its own ID."""
import json
import time
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

from PIL import Image

import pytest

from engine.manga import download_manager as dm, downloader, mangadex
from manga_detail_web_actions import close_manga_tools, open_manga_tools
from server import manga_api, state
from test_cbz_import import png
from test_manga_release_preferences import raw

expect = pytest.importorskip("playwright.sync_api").expect
BOOK = "harbour-atlas"
PREF = f"/api/manga/mangadex/{BOOK}/release-preference"
TITLE = "潮汐测绘图册"


@pytest.fixture
def catalogue(isolated_comic_library, monkeypatch):
    client, root = isolated_comic_library
    for module in (manga_api, state):
        monkeypatch.setattr(module, "MANGA_CACHE_DIR", str(root / "_cache"))
    folder = root / "_cache" / "mangadex" / BOOK
    folder.mkdir(parents=True)
    rows = [raw("first-1", "1"), raw("second-1", "1", group="second"),
            raw("en-1", "1", lang="en", group=None), raw("other-2", "2", group="second")]
    group_names = {"first": "河口译组", "second": "船厂译组"}
    for row in rows:
        for group in row["relationships"]:
            group["attributes"]["name"] = group_names[group["id"]]
    original = [{"id": row["id"], "name": row["attributes"]["chapter"],
                 "release":{"chapter":row["attributes"]["chapter"]}} for row in rows]
    (folder / "_info_full.json").write_text(json.dumps({"ts": time.time(), "data": {
        "id": BOOK, "source": "mangadex", "title": TITLE, "chapters": original, "volumes": []}}))
    for row in rows:
        target = folder / row["id"]
        target.mkdir()
        for index, color in enumerate(("red", "green") if row["id"] == "en-1" else ("blue", "yellow")):
            (target / f"{index:04d}.png").write_bytes(png(color))
        state._chapter_images_disk_save("mangadex", BOOK, row["id"], [
            f"https://fixture.invalid/{row['id']}/{i}.png" for i in range(2)])

    calls = []
    def fetch(url):
        path = urlsplit(url).path
        calls.append(path)
        if path == f"/manga/{BOOK}/feed":
            return {"data": rows, "offset": 0, "total": len(rows)}
        if path.startswith("/at-home/server/"):
            chapter = path.rsplit("/", 1)[1]
            return {"baseUrl": "https://uploads.mangadex.org",
                    "chapter": {"hash": "ab", "data": [f"{chapter}-{i}.png" for i in range(2)]}}
        assert path == f"/manga/{BOOK}", path
        return {"data": {"id": BOOK, "attributes": {"title": {"zh": TITLE}}}}

    manager = dm.DownloadManager(state_file=str(root / "tasks.json")).configure(
        cache_root=str(root / "_cache"), state_dir=str(root / "state"),
        downloads_root=str(root / "downloads"), library_file=str(root / "library.json"))
    manager._adapter_pool = {"mangadex": mangadex.MangaDex()}
    monkeypatch.setattr(dm, "images_resolver", None)
    for module in (manga_api, state):
        monkeypatch.setattr(module, "_manga_dl", manager)

    def fetch_image(url, *args, **kwargs):
        assert url.startswith("https://uploads.mangadex.org/data/ab/")
        stream = BytesIO()
        Image.new("RGB", (640, 800), "blue" if "/first-1" in url else "yellow").save(stream, format="PNG")
        return SimpleNamespace(status_code=200, headers={"Content-Type":"image/png"}, content=stream.getvalue())

    monkeypatch.setattr(downloader, "fetch_image_checked", fetch_image)
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda source: mangadex.MangaDex())
    monkeypatch.setattr(mangadex, "_get", fetch)
    monkeypatch.setattr(state, "_manga_chapters_cache", {})
    for module in (manga_api, state):
        monkeypatch.setattr(module, "_manga_adapter", lambda source: mangadex.MangaDex())
    assert client.post("/api/manga/favorites", json={"source":"mangadex", "comic_id":BOOK, "title":TITLE}).status_code == 200
    return client, calls


def open_preferences(page):
    open_manga_tools(page)
    panel = page.locator("#release-preference")
    panel.locator("summary").press("Enter")
    expect(panel.get_by_label("语言", exact=True)).to_be_enabled()
    return panel


@pytest.mark.parametrize("width", [320, 1280])
def test_legacy_refresh_track_preferred_and_read_alternate(catalogue, reader_browser, tmp_path, width):
    client, upstream = catalogue
    base, page = reader_browser
    page.set_viewport_size({"width":width, "height":760})
    page.set_default_timeout(6500)
    errors, visits = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda r: visits.append((r.method, urlsplit(r.url).query,
                                               r.post_data_json if r.method == "PUT" else None))
            if urlsplit(r.url).path == PREF else None)
    # Returning to Favorites in the same engine session does not launch another startup check.
    instance = client.get("/api/health").json["runtime"]["instance_id"]
    session_key = json.dumps("manga-favorite-update-check:" + instance)
    page.add_init_script(f"sessionStorage.setItem({session_key}, '1')")
    page.add_init_script("localStorage.setItem('manga_reader_settings', JSON.stringify({mode:'single', prefetchPages:0}))")
    page.goto(base + "/library?tab=favorites")
    page.get_by_role("link", name=TITLE, exact=False).first.click()
    expect(page.locator("#catalog-heading")).to_have_text("完整目录")
    chapters = page.locator("#chapters .chap-item")
    expect(chapters).to_have_count(4)
    assert not upstream
    panel = open_preferences(page)
    expect(panel.get_by_role("status")).to_contain_text("本地暂无译本资料")
    assert visits == [("GET", "", None)] and not upstream
    panel.get_by_role("button", name="刷新译本目录").press("Enter")
    expect(panel.get_by_role("status")).to_have_text("译本目录已刷新。")
    assert visits[-1] == ("GET", "refresh=1", None)
    assert upstream.count(f"/manga/{BOOK}/feed") == 1
    lang = panel.get_by_label("语言", exact=True)
    group = panel.get_by_label("译组", exact=True)
    fallback = panel.get_by_role("checkbox")
    lang.select_option("zh")
    group.select_option("first")
    fallback.check()
    assert client.get(PREF).json["preference"] == {"language":"", "group_id":"", "allow_fallback":False}
    panel.screenshot(path=tmp_path / f"release-choice-{width}.png")
    panel.get_by_role("button", name="保存译本偏好").press("Enter")
    expect(panel.get_by_role("status")).to_have_text("已保存本书译本偏好。")
    panel.screenshot(path=tmp_path / f"release-saved-{width}.png")
    expected = {"language":"zh", "group_id":"first", "allow_fallback":True}
    assert visits[-1] == ("PUT", "", expected)
    assert client.get(PREF).json["preference"] == expected
    assert client.get("/api/manga/favorites").json["favorites"][0]["unread_count"] == 2
    close_manga_tools(page)
    page.wait_for_function("!history.state?.mangaTools")
    page.reload()
    panel = open_preferences(page)
    expect(lang).to_have_value("zh")
    expect(group).to_have_value("first")
    expect(fallback).to_be_checked()
    close_manga_tools(page)
    expect(chapters).to_have_count(4)
    expect(chapters.filter(has_text="船厂译组")).to_have_count(2)
    alternate = chapters.filter(has_text="未知译组")
    expect(alternate).to_have_count(1)
    expect(alternate).to_contain_text("英语")
    page.locator(".chap-sec").screenshot(path=tmp_path / f"release-catalog-{width}.png")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    alternate.press("Enter")
    page.wait_for_url("**/manga_reader?**")
    assert "chapter_id=en-1" in page.url
    page.wait_for_function("[...document.querySelectorAll('#stage img')].some(i => i.naturalWidth && i.src.includes('/en-1/img/0'))")
    assert client.get(PREF).json["preference"] == expected
    page.locator("#stage").focus()
    page.keyboard.press("Tab")
    page.locator("#reader-next-page").press("Enter")
    page.wait_for_function("document.querySelector('#stage img')?.src.includes('/en-1/img/1') && document.querySelector('#stage img').naturalWidth")
    page.locator(".toc-btn").press("Enter")
    page.locator("#open-page-marks").click()
    marks = page.locator("#manga-page-marks")
    marks.get_by_role("button", name="收藏第 2 页").click()
    expect(marks.get_by_role("status")).to_have_text("已保存第 2 页")
    mark = client.get(f"/api/manga/mangadex/{BOOK}/bookmarks").json["items"][0]
    assert (mark["chapter_id"], mark["page"]) == ("en-1", 2)
    history_url = f"/api/manga/history?source=mangadex&comic_id={BOOK}"
    page.wait_for_function("""async url => {
        const row = (await (await fetch(url)).json()).history[0];
        return row?.chapter_id === 'en-1' && row.pos.endsWith('P2');
    }""", arg=history_url)
    assert client.get(history_url).json["history"][0]["read_chapter_ids"] == ["en-1"]
    assert client.get("/api/manga/favorites").json["favorites"][0]["unread_count"] == 2
    page.goto(base + f"/manga_detail?source=mangadex&id={BOOK}")
    expect(page.locator("#chapters .chap-item.read")).to_have_count(1)
    expect(page.locator("#chapters .chap-item.read")).to_contain_text("英语")
    page.locator("#continue-btn").click()
    page.wait_for_function("document.querySelector('#stage img')?.src.includes('/en-1/img/1') && document.querySelector('#stage img').naturalWidth")
    # Open the preferred release, then return to the alternate via its own page bookmark.
    page.goto(base + f"/manga_detail?source=mangadex&id={BOOK}")
    page.locator('#chapters [data-chapter-id="first-1"]').click()
    page.wait_for_function("document.querySelector('#stage img')?.src.includes('/first-1/img/0') && document.querySelector('#stage img').naturalWidth")
    page.locator("#stage").focus()
    page.keyboard.press("Tab")
    page.locator(".toc-btn").press("Enter")
    page.locator("#open-page-marks").click()
    marks.get_by_role("button", name="从这里阅读").click()
    page.wait_for_function("document.querySelector('#stage img')?.src.includes('/en-1/img/1') && document.querySelector('#stage img').naturalWidth")
    pixel = page.locator("#stage img").first.evaluate("""img => {
        const canvas = document.createElement('canvas');
        const ctx = canvas.getContext('2d');
        ctx.drawImage(img, 0, 0);
        return Array.from(ctx.getImageData(0, 0, 1, 1).data);
    }""")
    assert pixel == [0, 128, 0, 255]
    page.screenshot(path=tmp_path / f"bookmark-return-{width}.png")
    page.locator("#next-unread").click()
    page.wait_for_function("document.querySelector('#stage img')?.src.includes('/other-2/img/0') && document.querySelector('#stage img').naturalWidth")
    assert not errors


def choose_group(panel, group, fallback=False):
    panel.get_by_label("语言", exact=True).select_option("zh")
    panel.get_by_label("译组", exact=True).select_option(group)
    panel.get_by_role("checkbox").set_checked(fallback)
    panel.get_by_role("button", name="保存译本偏好").click()
    expect(panel.get_by_role("status")).to_have_text("已保存本书译本偏好。")


def test_visible_late_and_cross_tab_previews(catalogue, reader_browser, tmp_path):
    client, _ = catalogue
    base, page = reader_browser
    detail = base + f"/manga_detail?source=mangadex&id={BOOK}"
    page.goto(detail)
    panel = open_preferences(page)
    panel.get_by_role("button", name="刷新译本目录").click()
    expect(panel.get_by_role("status")).to_have_text("译本目录已刷新。")
    choose_group(panel, "first")
    preview = page.locator("#update-preview")
    check = preview.get_by_role("button", name="检查更新")
    submit = preview.get_by_role("button", name="下载缺失章节", exact=False)
    items = preview.locator("li")
    check.click()
    expect(items).to_have_count(1)
    expect(items.first).to_contain_text("河口译组")
    expect(panel.locator("[data-policy]")).to_contain_text("等待首选译组")
    choose_group(panel, "second")
    expect(submit).to_have_count(0)
    expect(items).to_have_count(0)

    # Hold delivery of an actual completed server response across a preference save.
    held = []
    pattern = "**/check-update?release_tracking=1"
    def delay(route):
        held.append((route, route.fetch()))
    page.route(pattern, delay, times=1)
    with page.expect_request(pattern):
        check.click()
    page.wait_for_function("document.querySelector('#update-preview button').disabled")
    choose_group(panel, "first", fallback=True)
    check.click()
    expect(items).to_have_count(2)
    expect(items.first).to_contain_text("河口译组")
    expect(items.last).to_contain_text("船厂译组")
    expect(items.last).to_contain_text("同语言替代")
    route, response = held.pop()
    with page.expect_event("requestfinished", predicate=lambda r: r == route.request):
        route.fulfill(response=response)
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    expect(items.first).to_contain_text("河口译组")
    expect(items.last).to_contain_text("同语言替代")
    preview.locator("summary").click()
    preview.screenshot(path=tmp_path / "checked-fallback.png")

    # Change away and back from another tab. Equal choice values can still belong
    # to a newer baseline. The old confirmation must never enqueue a task.
    with page.expect_popup() as popup:
        page.evaluate("void window.open('about:blank')")
    other = popup.value
    other.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
    other.goto(detail)
    settings = open_preferences(other)
    choose_group(settings, "second")
    choose_group(settings, "first", fallback=True)
    page.on("dialog", lambda dialog: dialog.accept())
    submissions = []
    page.on("request", lambda req: submissions.append(req.post_data_json)
            if urlsplit(req.url).path.endswith("/download") else None)
    submit.click()
    expect(submit).to_have_count(0)
    expect(preview.get_by_role("status")).to_contain_text("重新检查更新")
    assert manga_api._manga_dl.status(f"mangadex:{BOOK}")["status"] == "idle"
    assert submissions == []
    preview.screenshot(path=tmp_path / "expired-preview.png")
    # Save from the other tab after browser preflight but before the download
    # reaches the server. Only a revision check at enqueue can reject this POST.
    check.click()
    expect(submit).to_have_text("下载缺失章节（2）")
    pending = []
    page.route("**/download", lambda route: pending.append(route), times=1)
    with page.expect_request("**/download"):
        submit.click()
    choose_group(settings, "second")
    choose_group(settings, "first", fallback=True)
    other.close()
    with page.expect_response("**/download") as rejected:
        pending.pop().continue_()
    assert rejected.value.status == 409 and rejected.value.json()["code"] == "stale_release_preference"
    expect(submit).to_have_count(0)
    expect(preview.get_by_role("status")).to_contain_text("重新检查更新")
    assert manga_api._manga_dl.status(f"mangadex:{BOOK}")["status"] == "idle"

    check.click()
    expect(submit).to_have_text("下载缺失章节（2）")
    with page.expect_response(lambda r: r.url.endswith("/download")) as accepted:
        submit.click()
    assert accepted.value.status == 200
    task = manga_api._manga_dl.status(f"mangadex:{BOOK}")
    assert task["chapters"] == ["first-1", "other-2"]
    assert [req["chapters"] for req in submissions] == [task["chapters"], task["chapters"]]
    assert submissions[0]["release_revision"] != submissions[1]["release_revision"]
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        task = client.get(f"/api/manga/download/status?source=mangadex&cid={BOOK}").json
        if task["status"] in ("done", "error"):
            break
        time.sleep(0.02)
    assert (task["status"], task["images_done"]) == ("done", 4), task
    folder = Path(manga_api.MANGA_DOWNLOADS_DIR) / "mangadex" / BOOK
    assert sorted(p.parent.name for p in folder.glob("*/0001.png")) == ["first-1", "other-2"]
    for cid in task["chapters"]:
        for i in range(2):
            with Image.open(folder / cid / f"{i:04d}.png") as image:
                image.verify()
    expect(preview.get_by_role("status")).to_contain_text("已提交 2 个章节")
    check.click()
    expect(preview.get_by_role("status")).to_have_text("当前译本偏好下没有待下载章节")
    expect(submit).to_have_count(0)


def test_preview_selects_before_public_limits_and_rejects_ambiguous_ids(isolated_comic_library, monkeypatch):
    client, _ = isolated_comic_library
    pref = {"language": "zh", "group_id": "first", "allow_fallback": True}
    manga_api.manga_releases.write(manga_api.MANGA_FAV_FILE, BOOK, pref)
    # The missing alternate for #1 fits in the public catalog. Its downloaded
    # preferred release falls just beyond the public 5,000-row limit.
    rows = [{"id": str(n), "release": {"chapter": str(n), "language": "zh" if n <= 205 else "en",
                                       "groups": [{"id": "second"}]}} for n in range(1, 5001)]
    rows.append({"id": "preferred-1", "release": {"chapter": "1", "language": "zh", "groups": [{"id": "first"}]}})
    missing = [r["id"] for r in rows[:-1]]

    def checked(*args, **kwargs):
        return dict(ok=True, new_total=len(rows), all_chapters=rows[:5000], _catalog_chapters=rows,
                    missing_ids=missing, missing_count=len(missing), has_update=True)

    monkeypatch.setattr(manga_api, "_manga_check_one", checked)
    endpoint = f"/api/manga/mangadex/{BOOK}/check-update"
    preview = client.post(endpoint + "?release_tracking=1")
    assert preview.status_code == 200
    assert preview.json["missing_ids"] == missing[1:205]
    assert len(preview.json["missing"]) == 200 and preview.json["missing_count"] == 204
    assert "_catalog_chapters" not in preview.json
    legacy = client.post(endpoint).json
    assert legacy["missing_ids"] == missing and "release_revision" not in legacy
    rows.append(rows[-1])
    assert client.post(endpoint + "?release_tracking=1").status_code == 409
