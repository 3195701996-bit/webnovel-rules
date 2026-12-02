import pytest
from test_book_transfer import libraries as libraries
from test_chapter_ranges import BASE, serial as serial, page as chapter_page

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.mark.parametrize("width", [375, 1280])
def test_browser_previews_cycle_then_reads_last_chapter_offline(width, libraries, reader_browser, serial):
    _, select = libraries
    select("range-chrome")
    base, tab = reader_browser
    pages, calls = serial
    pages["c2"] = chapter_page("丙续页", "雾后见桥。", following="b")
    tab.set_viewport_size({"width": width, "height": 800})
    tab.goto(base + "/library?tab=favorites")
    tab.get_by_role("link", name="收藏网页").click()
    tab.get_by_role("link", name="按首末章保存连载").click()
    tab.get_by_label("首章网址").fill(BASE + "b")
    tab.get_by_label("末章网址").fill(BASE + "d")
    tab.get_by_role("button", name="预览章节").click()
    expect(tab.get_by_role("status")).to_contain_text("尚未抵达末章")
    expect(tab.get_by_role("button", name="存入本地书库")).to_have_count(0)
    tab.get_by_role("button", name="调整范围").click()
    pages["c2"] = chapter_page("丙续页", "雾后见桥。", following="d")
    tab.get_by_role("button", name="预览章节").click()
    expect(tab.get_by_role("heading", name="已读取 3 章")).to_be_focused()
    tab.get_by_text("丙 · 2 页", exact=True).click()
    expect(tab.get_by_text("雾后见桥。", exact=False).last).to_be_visible()
    before = list(calls)
    pages.clear()
    tab.get_by_role("button", name="存入本地书库").click()
    tab.get_by_role("link", name="查看本地目录").click()
    tab.locator("#chap-list").get_by_text("丁", exact=True).click()
    expect(tab.locator("#paper .body")).to_contain_text("抵达北港。")
    tab.reload()
    expect(tab.locator("#paper .body")).to_contain_text("抵达北港。")
    assert calls == before
