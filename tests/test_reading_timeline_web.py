"""#115 — named stops in the real Chrome readers, backed by an isolated library."""
import json
from threading import Event
from urllib.parse import parse_qs, urlsplit

import pytest
import test_cbz_spreads_web as spreads
import test_manga_auto_read as manga
import test_manga_reader_hand_layout_web as hand
import test_novel_local_reader_scope as local_scope
import test_novel_reader_tools_web as tools
from novel_reader_controls import reveal_reader_tools
from test_novel_chapter_seek_web import select_mode
from test_short_chapters_web import cache_key_of

expect = pytest.importorskip("playwright.sync_api").expect
novel = tools.novel
atlas = manga.atlas
imported_atlas = spreads.imported_atlas
partial_book = local_scope.partial_book


def open_timeline(page, reveal):
    reveal(page)
    page.get_by_role("button", name="阅读时间线").press("Enter")
    dialog = page.get_by_role("dialog", name="阅读时间线")
    expect(dialog.locator("[data-controls]")).to_be_visible()
    return dialog, dialog.get_by_role("slider", name="章界与书签")


def novel_marks(page, rows, tmp_path, monkeypatch):
    from server import novel_api
    monkeypatch.setattr(novel_api, "DATA_DIR", str(tmp_path))
    url = page.url.split("/reader")[0] + "/api/books/tidal"
    for index, paragraph, note in rows:
        chapter = page.request.get(f"{url}/chapter/{index}").json()
        anchor = {"url": chapter["url"], "revision": chapter["revision"], "paragraph": paragraph, "start": 0}
        response = page.request.post(url + "/bookmarks", data={"anchor": anchor})
        assert response.ok, response.text()
        marks = page.request.get(url + "/bookmarks").json()["items"]
        saved = next(m for m in marks if m["url"] == anchor["url"] and m["paragraph"] == paragraph)
        assert page.request.post(url + "/bookmarks/" + saved["id"], data={"note": note}).ok
    return url


def touch(cdp, kind, point=None):
    cdp.send("Input.dispatchTouchEvent", {"type": "touch" + kind, "touchPoints": [point] if point else []})


@pytest.mark.parametrize("mode", ["scroll", "paged"])
def test_novel_touch_cluster_cancel_and_release(novel, tmp_path, monkeypatch, mode):
    page = novel(320)
    select_mode(page, mode)
    novel_marks(page, [(1, i, f"观测 {i}") for i in range(2, 10)] + [(2, 23, "低潮")], tmp_path, monkeypatch)
    dialog, slider = open_timeline(page, reveal_reader_tools)
    expect(dialog.locator("[data-status]")).to_contain_text("3 个章界 · 9 个书签")
    initial_groups = dialog.locator(".timeline-ticks span").count()
    page.add_style_tag(content=":root {font-size:28px}")
    expect(dialog.locator(".timeline-ticks span")).not_to_have_count(initial_groups)
    expect(dialog.get_by_label("相邻标记")).to_be_visible()
    for label in ("上弦 · 章首", "上弦 · 书签 · 观测 2 · 第 3 段"):
        expect(dialog.get_by_label("相邻标记").locator("option", has_text=label)).to_have_count(1)
    dialog.get_by_label("相邻标记").select_option(label="上弦 · 书签 · 观测 2 · 第 3 段")
    expect(slider).to_have_attribute("aria-valuetext", "上弦 · 书签 · 观测 2 · 第 3 段")
    page.screenshot(path=tmp_path / "timeline-320.png")
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth")
    cdp = page.context.new_cdp_session(page)
    cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
    slider.scroll_into_view_if_needed()
    box = slider.bounding_box()
    def point(index):
        return {"x": box["x"] + 8 + (box["width"] - 16) * index / 11, "y": box["y"] + box["height"] / 2}
    requests = []
    page.on("request", lambda req: requests.append(req.url))
    for end in ["Cancel", "End"]:
        touch(cdp, "Start", point(0))
        touch(cdp, "Move", point(10))
        expect(slider).to_have_attribute("aria-valuetext", "下弦 · 书签 · 低潮 · 第 24 段")
        page.wait_for_timeout(750)  # Hold beyond the normal scroll-progress debounce.
        expect(page.locator("#paper h1")).to_have_text("上弦")
        assert not any("/locations/" in u or "/progress" in u or "/chapter/" in u for u in requests)
        touch(cdp, end)
        if end == "Cancel":
            expect(slider).to_have_value("0")
            expect(dialog).to_be_visible()
    expect(dialog).to_be_hidden()
    expect(page.locator("#paper h1")).to_have_text("下弦")
    mark = page.locator("#paper mark")
    expect(mark).to_contain_text("第24段记录")
    page.wait_for_function("""() => {
      const flow = document.querySelector('.reader-flow').getBoundingClientRect();
      return [...document.querySelector('#paper mark').getClientRects()].some(r =>
        r.right > flow.left && r.left < flow.right && r.top < innerHeight && r.bottom > 0);
    }""")
    assert sum("/locations/resolve" in u for u in requests) == 1


def test_novel_reorder_and_ambiguous_original(novel, tmp_path, monkeypatch):
    page = novel(1280)
    url = novel_marks(page, [(2, 23, "潮差")], tmp_path, monkeypatch)
    folder = tmp_path / "books" / "tidal"
    dialog, slider = open_timeline(page, reveal_reader_tools)
    slider.press("End")
    expect(slider).to_have_attribute("aria-valuetext", "附记 · 章首")
    slider.press("ArrowLeft")
    expect(slider).to_have_attribute("aria-valuetext", "下弦 · 书签 · 潮差 · 第 24 段")
    slider.press("Escape")
    expect(dialog).to_be_hidden()
    expect(page.get_by_role("button", name="阅读时间线")).to_be_focused()
    expect(page.locator("#paper h1")).to_have_text("上弦")
    dialog, slider = open_timeline(page, reveal_reader_tools)
    slider.press("End")
    slider.press("ArrowLeft")
    target = page.request.get(url + "/chapter/2").json()
    cache = folder / (cache_key_of(target["url"]) + ".cache")
    old = cache.read_text()
    cache.write_text(old + "\n" + old)
    slider.press("Enter")
    expect(dialog.locator("[data-status]")).to_contain_text("多个候选")
    expect(page.locator("#paper h1")).to_have_text("上弦")
    cache.write_text(old)
    statefile = folder / "_state.json"
    state = json.loads(statefile.read_text())
    state["chapters"].reverse()
    statefile.write_text(json.dumps(state, ensure_ascii=False))
    slider.press("End")
    # The catalog moved since opening. The selected boundary still opens 附记.
    slider.press("Enter")
    expect(dialog).to_be_hidden()
    expect(page.locator("#paper h1")).to_have_text("附记")
    assert page.request.get(url + "/chapter/1").json()["name"] == "附记"


def manga_marks(page, rows):
    parsed = urlsplit(page.url)
    cid = parse_qs(parsed.query)["cid"][0]
    url = f"{parsed.scheme}://{parsed.netloc}/api/manga/local_cbz/{cid}"
    chapters = page.request.get(url).json()["chapters"]
    for index, number, note in rows:
        response = page.request.post(url + "/bookmarks", data={"chapter_id": chapters[index]["id"], "page": number})
        assert response.ok, response.text()
        mark_id = response.json()["id"]
        assert page.request.post(url + "/bookmarks/" + mark_id, data={"note": note}).ok
    return chapters


def test_manga_double_original_and_cross_boundary(reader_browser, isolated_comic_library, tmp_path):
    base, page = reader_browser
    page.set_viewport_size({"width": 1280, "height": 780})
    hand.import_and_read(base, page, "海岸观测")
    manga.configure(page, "double")
    chapters = manga_marks(page, [(0, 3, "岸线"), (0, 4, "沙洲")])
    dialog, slider = open_timeline(page, manga.reveal)
    slider.press("Home")
    slider.press("ArrowRight")
    slider.press("ArrowRight")
    expect(slider).to_have_attribute("aria-valuetext", chapters[0]["name"] + " · 沙洲 · 原第 4 页")
    page.screenshot(path=tmp_path / "timeline-desktop.png")
    slider.press("Enter")
    expect(dialog).to_be_hidden()
    expect(page.locator("#reader-page-label")).to_contain_text("原第 4 页")
    assert parse_qs(urlsplit(page.url).query)["pg"] == ["4"]
    expect(page.locator(".page-view.double .page-img")).to_have_count(2)
    dialog, slider = open_timeline(page, manga.reveal)
    requests = []
    page.on("request", lambda req: requests.append(req.url))
    slider.press("End")
    expect(slider).to_have_attribute("aria-valuetext", chapters[1]["name"] + " · 话首")
    assert not any("/urls" in u for u in requests)
    slider.press("Enter")
    expect(dialog).to_be_hidden()
    page.wait_for_function("id => new URL(location.href).searchParams.get('chapter_id') === id",
                           arg=chapters[1]["id"])
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    manifests = [urlsplit(u) for u in requests if "/urls" in u]
    assert len(manifests) == 1
    assert parse_qs(manifests[0].query)["catalog"] == ["local"]


def test_manga_sparse_bookmark_does_not_land_on_neighbor(atlas):
    page, open_atlas, history = atlas
    open_atlas(partial=True, width=390)
    manga.configure(page, "paged")
    manga_marks(page, [(0, 2, "缺页"), (0, 4, "潮位表")])
    dialog, slider = open_timeline(page, manga.reveal)
    slider.press("Home")
    slider.press("ArrowRight")
    slider.press("Enter")
    expect(dialog.locator("[data-status]")).to_have_text("原第 2 页当前不可读。")
    expect(page.locator("#manga-page-0")).to_be_in_viewport()
    slider.press("ArrowRight")
    slider.press("Enter")
    expect(dialog).to_be_hidden()
    expect(page.locator("#manga-page-1")).to_be_in_viewport()
    dialog, slider = open_timeline(page, manga.reveal)
    slider.press("Home")
    writes = []
    page.on("request", lambda req: writes.append(req.url) if req.method == "POST" else None)
    page.clock.run_for(2200)
    assert not any("/manga/history" in url for url in writes)
    slider.press("Escape")
    page.clock.run_for(2100)
    assert history()["pos"].endswith(" P4")

def test_novel_local_scope_and_unavailable_boundary(partial_book):
    base, page, chapters, reads, writes = partial_book
    page.goto(base + "/novel_detail?key=field&catalog=local")
    page.get_by_role("button", name="开始阅读", exact=False).click()
    dialog, slider = open_timeline(page, reveal_reader_tools)
    expect(dialog.locator("[data-status]")).to_contain_text("3 个章界")
    slider.press("End")
    expect(slider).to_have_attribute("aria-valuetext", chapters[6]["name"] + " · 章首")
    slider.press("Enter")
    expect(page.locator("#paper h1")).to_have_text(chapters[6]["name"])
    page.goto(base + "/novel_detail?key=field")
    page.locator('#chap-list [data-ch-idx="2"]').click()
    dialog, slider = open_timeline(page, reveal_reader_tools)
    expect(dialog.locator("[data-status]")).to_contain_text("8 个章界")
    slider.press("Home")
    expect(slider).to_have_attribute("aria-valuetext", chapters[0]["name"] + " · 章首 · 尚未下载")
    expect(dialog.get_by_role("button", name="前往此处")).to_be_disabled()
    before = list(reads)
    slider.press("Enter")
    expect(dialog.locator("[data-status]")).to_have_text("尚未下载")
    expect(page.locator("#paper h1")).to_have_text(chapters[1]["name"])
    assert reads == before
    assert not any("retry" in path or "crawl" in path or "download" in path for path in writes)


def test_manga_file_mark_and_cancel_pending_chapter(imported_atlas, monkeypatch):
    from app import app

    page, _, _ = imported_atlas(explicit_false=True, appendix=True)
    page.get_by_role("dialog", name="更多操作").get_by_role("button", name="关闭").click()
    page.locator("#chapters").get_by_role("button", name="Tide survey", exact=False).click()
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    chapters = manga_marks(page, [(0, 6, "海平面")])
    dialog, slider = open_timeline(page, manga.reveal)
    expect(dialog.locator("[data-status]")).to_contain_text("2 个章界 · 2 个书签")
    slider.press("End")
    entered, release, finished = Event(), Event(), Event()
    endpoint = "manga.api_manga_chapter_urls"
    original = app.view_functions[endpoint]

    def delayed(**kwargs):
        entered.set()
        try:
            assert release.wait(10)
            return original(**kwargs)
        finally:
            finished.set()

    monkeypatch.setitem(app.view_functions, endpoint, delayed)
    try:
        slider.press("Enter")
        assert entered.wait(3)
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        dialog, slider = open_timeline(page, manga.reveal)
        slider.press("Home")
        slider.press("ArrowRight")
        expect(slider).to_have_attribute("aria-valuetext", "Tide survey · 海平面 · 原第 6 页")
        names = dialog.get_by_label("相邻标记")
        expect(names.locator("option")).to_have_count(2)
        names.select_option(label="Tide survey · Datum · 原第 6 页")
        expect(slider).to_have_attribute("aria-valuetext", "Tide survey · Datum · 原第 6 页")
        slider.press("Enter")
    finally:
        release.set()
    assert finished.wait(3)
    expect(dialog).to_be_hidden()
    expect(page.locator("#manga-page-5")).to_be_in_viewport()
    assert parse_qs(urlsplit(page.url).query)["chapter_id"] == [chapters[0]["id"]]
