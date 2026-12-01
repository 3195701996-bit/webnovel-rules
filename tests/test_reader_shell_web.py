"""Exercise the opt-in shell with Flask, Chrome and a synthetic library."""
import json
import re
from urllib.parse import parse_qs, urlsplit

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

from test_cbz_import import archive, png
from test_short_chapters_web import write_book


def test_destinations_keyboard_touch_and_links(reader_browser):
    base, desktop = reader_browser
    for touch, width in [(False, 1280), (True, 320)]:
        context = desktop.context.browser.new_context(
            viewport={"width": width, "height": 740}, has_touch=touch, is_mobile=touch)
        context.route("**/*", lambda route: route.continue_()
                      if route.request.url.startswith(base + "/") else route.abort())
        page = context.new_page()
        page.set_default_timeout(5000)
        errors = []
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base + "/library")
        nav = page.get_by_role("navigation", name="主导航")
        expect(nav.get_by_role("link")).to_have_text(["书架", "浏览", "下载", "设置"])
        expect(page.get_by_role("navigation", name="书架视图").locator("[aria-current]")).to_have_text("最近阅读")
        if not touch:
            page.keyboard.press("Tab")
            expect(page.get_by_role("link", name="跳到主要内容")).to_be_focused()
            page.keyboard.press("Enter")
            expect(page.get_by_role("main")).to_be_focused()
        for name, path, ready in [
            ("浏览", "/", "#search-q"), ("漫画", "/manga", "#manga-search-row"),
            ("下载", "/tasks_page", "#task-state-filter"),
            ("设置", "/library?view=settings", "#nav-clean"), ("书架", "/library", "#recent-query"),
        ]:
            link = (page.get_by_role("navigation", name="浏览类型") if name == "漫画" else nav
                    ).get_by_role("link", name=name, exact=True)
            if touch:
                assert link.bounding_box()["height"] >= 48
                link.tap()
            else:
                link.focus()
                page.keyboard.press("Enter")
            expect(page).to_have_url(base + path)
            expect(page.locator(ready)).to_be_visible()
            expect(nav.locator("[aria-current]")).to_have_text("浏览" if name == "漫画" else name)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            rect = nav.bounding_box()
            if touch:
                assert rect["y"] + rect["height"] == 740 and rect["width"] == width
            else:
                assert rect["x"] == rect["y"] == 0 and rect["height"] == 740
            if name == "设置":
                for href in page.locator(".shell-settings a").evaluate_all("(links) => links.map(a => a.href)"):
                    assert page.request.get(href).ok
                page.once("dialog", lambda dialog: dialog.dismiss())
                page.locator("#nav-clean").click()
        for href in page.locator(".shelf-tools a").evaluate_all("(links) => links.map(a => a.href)"):
            assert page.request.get(href).ok
        assert not errors
        context.close()


def test_shelf_catalog_return_and_breakpoints(reader_browser, isolated_comic_library, tmp_path, monkeypatch):
    from server import novel_api, state

    base, page = reader_browser
    page.set_default_timeout(6000)
    books = tmp_path / "books"
    progress = tmp_path / "progress.json"
    for module in [state, novel_api]:
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(progress))
    file = write_book(books, "survey", "断面测量", [("未缓存章", None), ("已缓存章", "测量正文" * 100)])
    data = json.loads(file.read_text())
    data["book"].update(source_uid="synthetic", book_url="https://example.invalid/survey")
    file.write_text(json.dumps(data))
    saved = {"survey": {"ts": 99, "idx": 2, "chapter_url": data["chapters"][1]["url"]}}
    write_book(books, "missing", "无正文记录", [("无正文", None)])
    for i in range(18):
        key = f"fixture_{i}"
        write_book(books, key, f"测点记录 {i}", [("测点", "坐标")])
        saved[key] = {"ts": i + 1, "idx": 1}
    progress.write_text(json.dumps(saved))
    client, _ = isolated_comic_library
    cbz = client.post("/api/manga/import?filename=atlas.cbz", data=archive([("1.png", png("white"))]))
    assert cbz.status_code == 201
    cid = cbz.json["key"]
    monkeypatch.setitem(state._manga_lib_stats, state._manga_stats_skey("local_cbz", cid),
                        state._manga_stats_compute_entry("local_cbz", cid))
    chapter = client.get(f"/api/manga/local_cbz/{cid}").json["chapters"][0]
    assert client.post("/api/manga/history", json={"source":"local_cbz", "comic_id":cid, "title":"atlas",
                                                  "idx":0, "chapter_id":chapter["id"], "pos":"P1"}).status_code == 200
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(base + "/library")
    rows = page.locator(".recent-work")
    expect(rows).to_have_count(20)
    page.evaluate("scrollTo(0, 900)")
    assert page.locator("#recent-query").bounding_box()["y"] < 0
    assert page.locator(".reader-primary").bounding_box()["y"] == 0
    page.get_by_label("查找最近阅读").fill("断面")
    page.get_by_label("作品类型").select_option("novel")
    expect(rows).to_have_count(1)
    assert "catalog=full" in rows.first.get_by_role("link", name="断面测量").get_attribute("href")
    page.reload()
    expect(page.get_by_label("查找最近阅读")).to_have_value("断面")
    expect(rows).to_have_count(1)
    tabs = page.get_by_role("navigation", name="书架视图")
    tabs.get_by_text("收藏", exact=True).click()
    favorite = page.locator("#favorite-manga-books .favorite-manga-card").first
    expect(favorite).to_be_visible()
    assert "catalog=local" not in favorite.locator("a").first.get_attribute("href")
    page.locator("#favorite-filter-query").fill("atlas")
    page.reload()
    expect(page.locator("#favorite-filter-query")).to_have_value("atlas")
    expect(favorite).to_be_visible()
    tabs.get_by_text("已下载", exact=True).click()
    expect(page.locator("#books").get_by_text("无正文记录")).to_have_count(0)
    page.get_by_role("link", name="未完成与待核验记录").click()
    expect(page.locator("#books").get_by_text("无正文记录")).to_be_visible()
    page.get_by_role("link", name="本机可读").click()
    for selector in ["#books h3 a", ".manga-library-open"]:
        title = page.locator(selector)
        (title.filter(has_text="断面测量") if selector.startswith("#books") else title.first).click()
        is_novel = urlsplit(page.url).path == "/novel_detail"
        expect(page.locator("#chap-list a" if is_novel else "#chapters .chap-item").first).to_be_visible()
        for width, height in [(320, 740), (599, 740), (600, 740), (839, 740), (840, 599),
                              (840, 600), (1199, 740), (1200, 740)]:
            page.set_viewport_size({"width":width, "height":height})
            nav = page.locator(".reader-primary")
            if width < 600:
                expect(nav).to_be_hidden()
            else:
                expect(nav).to_be_visible()
                assert (nav.bounding_box()["width"] >= 160) == (width >= 1200)
            info = page.locator(".shell-work > .detail-wrap").bounding_box()
            toc = page.locator(".shell-work > .chap-sec").bounding_box()
            assert (toc["x"] >= info["x"] + info["width"]) == (width >= 840 and height >= 600)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (page.url, width)
        if is_novel:
            row = page.locator("#chap-list a")
            expect(row).to_have_count(1)
            expect(row).to_have_attribute("data-ch-idx", "2")
            expect(row).to_contain_text("已缓存章")
            expect(row).to_have_attribute("aria-current", "location")
            target = parse_qs(urlsplit(row.get_attribute("href")).query)
            assert target["ch"] == ["2"]
            assert target["chapter_url"] == [data["chapters"][1]["url"]]
            expect(page.locator("#full-catalog")).to_have_attribute("href", re.compile("key=survey&catalog=full"))
            page.locator("#full-catalog").click()
            expect(page.locator("#chap-list .chap-item")).to_have_count(2)
            expect(page.get_by_role("link", name="查看来源最新目录")).to_have_attribute(
                "href", re.compile("source_uid=synthetic"))
            page.locator("#work-parent").click()
            expect(page.locator("#chap-list .chap-item")).to_have_count(1)
            page.locator("#chap-list a").click()
            expect(page.locator("#paper h1")).to_contain_text("已缓存章")
            expect(page.locator("#paper .body")).to_contain_text("测量正文")
        else:
            page.locator("#chapters .chap-item").first.click()
            expect(page).to_have_url(re.compile(r"/manga_reader\?.*chapter_id="))
            expect(page.locator("#stage img").first).to_be_visible()
        page.go_back()
        page.locator("#work-parent").click()
        expect(page).to_have_url(base + "/library?tab=downloaded")
    page.goto(base + "/library")
    expect(tabs.locator("[aria-current]")).to_have_text("已下载")
    assert not errors
