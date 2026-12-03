"""#019: Chrome → detail / favorite checks → real download queue and local pages."""

import json
import re
import time
from io import BytesIO
from types import SimpleNamespace

from manga_detail_web_actions import open_manga_tools, close_manga_tools

import pytest
from PIL import Image, ImageDraw

from engine.manga.base import Chapter, ComicDetails, MangaAdapter

expect = pytest.importorskip("playwright.sync_api").expect

SOURCE = "xkcd"
FIELD = "harbor-field-survey"
PRINT = "harbor-print-survey"
PRINT_SOURCE = "baozi"
TITLE = "港区测绘手记"
COVER = "https://survey.invalid/cover.jpg"
FAVORITES = "/api/manga/favorites"
CHECK = FAVORITES + "/check-updates"


class SurveySource(MangaAdapter):
    name = "港区测绘室"

    def __init__(self, key):
        self.key = key
        self.catalogs = {
            cid: [
                Chapter("origin", "第1话 水准原点"),
                Chapter("scale", "比例尺说明"),
                Chapter("datum", "基准点示意图"),
            ]
            for cid in (FIELD, PRINT)
        }

    def comic_info(self, comic_id):
        return ComicDetails(
            id=comic_id,
            title=TITLE,
            author="港区测绘组",
            cover=COVER,
            description="潮位、水准点与岸线的现场图记。",
            sub_title="外业本" if (self.key, comic_id) == (SOURCE, FIELD) else "校样本",
            chapters=list(self.catalogs[comic_id]),
        )

    def images(self, comic_id, chapter_id):
        assert chapter_id in {ch.id for ch in self.catalogs[comic_id]}
        return [f"https://survey.invalid/{comic_id}/{chapter_id}.jpg"]


@pytest.fixture
def survey(isolated_comic_library, monkeypatch):
    from engine.manga import downloader
    from engine.manga.download_manager import DownloadManager
    from server import manga_api, novel_api, state

    _, root = isolated_comic_library
    sources = {key: SurveySource(key) for key in (SOURCE, PRINT_SOURCE)}
    sheet = Image.new("RGB", (320, 480), "#e4eee7")
    draw = ImageDraw.Draw(sheet)
    for x in range(0, sheet.width, 24):
        draw.line((x, 0, x, sheet.height), fill="#add0c4")
    for y in range(0, sheet.height, 24):
        draw.line((0, y, sheet.width, y), fill="#add0c4")
    draw.line(
        [(20, 398), (87, 320), (140, 333), (210, 198), (278, 102)],
        fill="#19635d",
        width=5,
    )
    buf = BytesIO()
    sheet.save(buf, format="JPEG")
    photo = buf.getvalue()
    fetched = []

    def fetch_image(url, headers, timeout=20, **kwargs):
        assert url.startswith("https://survey.invalid/")
        fetched.append(url)
        return SimpleNamespace(
            status_code=200, headers={"Content-Type": "image/jpeg"}, content=photo
        )

    for module in (manga_api, state):
        monkeypatch.setattr(module, "_manga_adapter", sources.__getitem__)
    monkeypatch.setattr(downloader, "fetch_image_checked", fetch_image)
    manager = DownloadManager(state_file=str(root / "tasks.json"))
    manager.configure(
        cache_root=str(root / "cache"),
        state_dir=str(root / "state"),
        library_file=str(root / "library.json"),
        downloads_root=str(root / "downloads"),
    )
    manager._adapter_pool = sources.copy()
    for module in (manga_api, novel_api, state):
        monkeypatch.setattr(module, "_manga_dl", manager)
    yield SimpleNamespace(
        catalogs=sources[SOURCE].catalogs,
        root=root,
        manager=manager,
        photo=photo,
        fetched=fetched,
    )
    for worker in list(manager._threads.values()):
        worker.join(timeout=10)
        assert not worker.is_alive(), "测绘下载任务未结束"


@pytest.fixture
def web(survey, reader_browser):
    base, page = reader_browser
    page.route(COVER, lambda r: r.fulfill(content_type="image/jpeg", body=survey.photo))
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    yield base, page
    assert not errors


def setting(cid, source=SOURCE):
    return f"{FAVORITES}/{source}/{cid}/auto-download"


def status(
    response, *, enabled, available=True, baseline_pending=False, pending_count=0
):
    assert response.ok, (response.status, response.text())
    data = response.json()
    assert data["available"] is available
    assert data["enabled"] is enabled
    assert data["baseline_pending"] is baseline_pending
    assert type(data["pending_count"]) is int and data["pending_count"] == pending_count
    assert isinstance(data["last_error"], str)
    return data


def detail(web, cid=FIELD, source=SOURCE):
    base, page = web
    page.goto(f"{base}/manga_detail?source={source}&id={cid}")
    expect(page).to_have_title(f"{TITLE} · 漫画详情")


def favorite(page, saved):
    close_manga_tools(page)
    label = r"已收藏$" if saved else r"(?<!已)收藏$"
    return page.get_by_role("button", name=re.compile(label))


def switch(page):
    open_manga_tools(page)
    return page.get_by_role("switch", name="自动下载新章", exact=True)


def toggle(page, cid, enabled):
    with page.expect_response(
        lambda r: r.url.endswith(setting(cid)) and r.request.method == "POST"
    ) as sent:
        switch(page).click()
    response = sent.value
    assert response.request.post_data_json == {"enabled": enabled}
    assert response.request.headers["content-type"].startswith("application/json")
    status(response, enabled=enabled, baseline_pending=enabled)
    expect(switch(page)).to_be_checked(checked=enabled)


def check(web, *, succeeded=1, failed=0):
    base, page = web
    if page.url.startswith(base + "/manga_detail?"):
        open_manga_tools(page)
        page.get_by_role("region", name="自动下载新章").get_by_role(
            "link", name="检查收藏"
        ).click()
    else:
        page.goto(base + "/manga_inbox")
    with page.expect_response(
        lambda r: r.url.endswith(CHECK) and r.request.method == "POST"
    ) as sent:
        page.get_by_role("button", name="检查收藏", exact=True).click()
    assert sent.value.ok and sent.value.json()["started"] == succeeded + failed
    expect(page.get_by_role("status")).to_contain_text(
        f"检查完成 · {succeeded} 部成功，{failed} 部失败"
    )


@pytest.mark.parametrize(
    "width,other_source,other_id",
    [(1180, SOURCE, PRINT), (390, PRINT_SOURCE, FIELD)],
    ids=["same-source-different-id", "different-source-same-id"],
)
def test_switch_persists_per_edition_and_resets_on_refavorite(
    web, tmp_path, width, other_source, other_id
):
    base, page = web
    page.set_viewport_size({"width": width, "height": 800})
    detail(web)
    expect(favorite(page, False)).to_be_enabled()
    expect(switch(page)).to_be_hidden()
    status(page.request.get(base + setting(FIELD)), enabled=False, available=False)
    favorite(page, False).click()
    expect(switch(page)).to_be_visible()
    expect(switch(page)).not_to_be_checked()
    status(page.request.get(base + setting(FIELD)), enabled=False)
    toggle(page, FIELD, True)
    panel = page.get_by_role("region", name="自动下载新章")
    expect(switch(page)).to_have_accessible_description(
        re.compile("下次成功检查.*基线.*以前看过目录")
    )
    expect(panel.get_by_role("status")).to_contain_text("等待下次成功检查建立基线")
    expect(panel.get_by_role("link", name="下载页")).to_have_attribute(
        "href", "/tasks_page"
    )
    panel.scroll_into_view_if_needed()
    bounds = switch(page).bounding_box()
    assert 0 <= bounds["x"] and bounds["x"] + bounds["width"] <= width
    if width == 1180:
        page.screenshot(path=tmp_path / "favorite-auto-download-baseline.png")

    detail(web, other_id, other_source)
    expect(page.get_by_text("校样本", exact=True)).to_be_visible()
    favorite(page, False).click()
    expect(switch(page)).to_be_visible()
    expect(switch(page)).not_to_be_checked()
    status(page.request.get(base + setting(other_id, other_source)), enabled=False)
    detail(web)
    expect(switch(page)).to_be_checked()
    toggle(page, FIELD, False)
    detail(web)
    expect(switch(page)).to_be_visible()
    expect(switch(page)).not_to_be_checked()
    toggle(page, FIELD, True)
    favorite(page, True).click()
    expect(favorite(page, False)).to_be_enabled()
    expect(switch(page)).to_be_hidden()
    detail(web)
    expect(favorite(page, False)).to_be_enabled()
    expect(switch(page)).to_be_hidden()
    status(page.request.get(base + setting(FIELD)), enabled=False, available=False)
    favorite(page, False).click()
    expect(switch(page)).to_be_visible()
    expect(switch(page)).not_to_be_checked()


def seed_local_chapter(survey, source, cid, chapter):
    book = survey.root / "downloads" / source / cid
    folder = book / chapter.id
    folder.mkdir(parents=True)
    (folder / "0000.jpg").write_bytes(survey.photo)
    row = {"id": chapter.id, "name": chapter.name, "download_page_count": 1}
    (book / "_info.json").write_text(
        json.dumps({"title": TITLE, "chapters": [row]}), encoding="utf-8"
    )
    return book


def test_checks_download_only_first_unambiguous_chapters_after_fresh_baseline(
    web, survey, monkeypatch
):
    from engine.manga import download_manager

    base, page = web
    pref = base + setting(FIELD)
    detail(web)
    favorite(page, False).click()
    expect(favorite(page, True)).to_be_enabled()
    check(web)  # Previous successful inbox catalog while auto-download was off.
    detail(web)
    toggle(page, FIELD, True)
    catalog = survey.catalogs[FIELD]
    previous = list(catalog)
    catalog.clear()
    check(web, succeeded=0, failed=1)
    status(page.request.get(pref), enabled=True, baseline_pending=True)
    catalog.extend([*previous, Chapter("old", "第2话 水尺复核")])
    check(web)
    status(page.request.get(pref), enabled=True)
    assert not survey.manager.all_tasks()

    # Acquired separately before the source publishes this revision.
    soundings = Chapter("soundings", "第4话 测深线")
    book = seed_local_chapter(survey, SOURCE, FIELD, soundings)
    catalog.extend(
        [
            Chapter("buoys", "第3话 浮标校位"),
            soundings,
            Chapter("tide", "番外 潮汐附图", "番外"),
            Chapter("reissue", previous[0].name),
        ]
    )
    endpoint = f"{base}/api/manga/download/status?source={SOURCE}&cid={FIELD}"
    # Keep a manual selection queued until it can be paused through the download page.
    # A favorite check may neither resume it nor merge new chapters into that selection.
    task_row = page.get_by_role("row").filter(
        has=page.get_by_role("link", name=re.compile(TITLE))
    )
    with monkeypatch.context() as blocked:
        blocked.setattr(download_manager, "MAX_PARALLEL", 0)
        manual = page.request.post(
            f"{base}/api/manga/{SOURCE}/{FIELD}/download",
            data={"title": TITLE, "chapters": ["origin"]},
        )
        assert manual.ok and manual.json()["status"] == "queued"
        page.goto(base + "/tasks_page")
        task_row.get_by_role("button", name=re.compile("暂停")).click()
        expect(task_row).to_contain_text("已暂停")
    paused = page.request.get(endpoint).json()
    check(web)
    status(page.request.get(pref), enabled=True, pending_count=2)
    assert page.request.get(endpoint).json() == paused
    detail(web)
    open_manga_tools(page)
    panel = page.get_by_role("region", name="自动下载新章")
    expect(panel.get_by_role("status")).to_contain_text("待入队 2 章")
    expect(panel.get_by_role("status")).to_contain_text("下一轮检查时重试")
    panel.get_by_role("link", name="下载页").click()
    task_row.get_by_role("button", name=re.compile("删除")).click()
    expect(task_row).to_have_count(0)
    status(page.request.get(pref), enabled=True, pending_count=2)
    assert page.request.get(endpoint).json()["status"] == "idle"
    check(web)  # Same catalog, first available round after the manual task was removed.
    deadline = time.monotonic() + 10
    while True:
        task = page.request.get(endpoint).json()
        if task["status"] not in ("queued", "running") or time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    assert task["status"] == "done", task
    assert {
        row["id"] if isinstance(row, dict) else row for row in task["chapters"]
    } == {"buoys", "tide"}
    assert {p.parent.name for p in book.glob("*/0000.jpg")} == {
        "buoys",
        "tide",
        "soundings",
    }
    for cid in ("buoys", "tide"):
        assert (book / cid / "0000.jpg").read_bytes() == survey.photo
    assert sorted(survey.fetched) == sorted(
        f"https://survey.invalid/{FIELD}/{ch}.jpg" for ch in ("buoys", "tide")
    )
    assert status(page.request.get(pref), enabled=True)["last_error"] == ""
    check(web)
    assert page.request.get(endpoint).json()["started_at"] == task["started_at"]

    detail(web)
    open_manga_tools(page)
    expect(
        page.get_by_role("region", name="自动下载新章").get_by_role("status")
    ).to_contain_text("基线已建立")
    toggle(page, FIELD, False)
    panel.get_by_role("link", name="下载页").click()
    expect(task_row).to_contain_text("已完成")
    catalog.append(Chapter("later", "第5话 岸线复测"))
    check(web)
    assert page.request.get(endpoint).json()["started_at"] == task["started_at"]
    assert not (book / "later").exists()


def test_retired_favorite_hides_switch(web, survey):
    base, page = web
    source, cid = "peppercarrot", "survey-archive"
    seed_local_chapter(survey, source, cid, Chapter("origin", "第1话 水准原点"))
    (survey.root / "favorites.json").write_text(
        json.dumps({f"{source}:{cid}": {"title": TITLE, "ts": 1}}), encoding="utf-8"
    )
    detail(web, cid, source)
    expect(favorite(page, True)).to_be_enabled()
    expect(switch(page)).to_be_hidden()
    status(
        page.request.get(base + setting(cid, source)), available=False, enabled=False
    )
