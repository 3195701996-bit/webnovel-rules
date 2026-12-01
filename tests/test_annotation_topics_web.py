"""Create two local books and exercise real selections, topic edits and verified jumps in Chrome."""
import os
import re
from pathlib import Path

from engine.app_utils import cache_key_of
from test_book_transfer import libraries as libraries
from test_novel_annotations_web import button, checked_page, drag, expect


def test_two_edition_topic_flow(libraries, reader_browser):
    _, use = libraries
    root = use("theme-shelf")
    base, page = reader_browser
    errors = checked_page(page)
    samples = [("潮汐手记", "岸边🌊留下三道潮痕。"), ("山地测候", "南坡🌬吹过山口的风。")]
    keys = []
    page.set_default_timeout(7000)
    for name, passage in samples:
        original = f"第一章 序言\n出发前整理了笔记。\n第二章 现场记录\n{passage}\n收起测量仪，开始绘图。"
        imported = page.request.post(base + "/api/books/import", params={"filename": name + ".txt"},
                                     data=original.encode())
        assert imported.ok, imported.text()
        key = imported.json()["key"]
        keys.append(key)
        page.goto(base + "/reader/" + key + "?ch=2")
        para = page.locator("#paper .body p").filter(has_text=passage)
        expect(para).to_have_text(passage)
        drag(page, para, 0, para, len(passage) - 1)
        page.locator("#annotation-selection").click()
        panel = page.locator("#novel-annotations")
        expect(panel.locator("form blockquote")).to_have_text(passage)
        button(panel, "保存划线").click()
        row = panel.locator("li").filter(has_text=passage)
        row.get_by_text("编辑主题标签", exact=True).click()
        row.get_by_label("新标签").fill("野外观测")
        button(row, "添加标签").click()
        expect(row.locator(".topic-chip")).to_have_text("野外观测")
    page.goto(base + "/library?tab=favorites")
    page.get_by_role("link", name="摘录主题", exact=True).click()
    expect(page.get_by_role("heading", name="摘录主题", exact=True)).to_be_visible()
    button(page, "野外观测 · 2").click()
    rows = page.locator("#excerpts > li")
    expect(rows).to_have_count(2)
    one = rows.filter(has_text=samples[0][0])
    two = rows.filter(has_text=samples[1][0])
    two.get_by_text("编辑主题标签", exact=True).click()
    two.get_by_label("新标签").fill("风向")
    button(two, "添加标签").click()
    expect(button(page, "风向 · 1")).to_be_visible()
    for index, row in enumerate((one, two)):
        button(row, "回到原文").click()
        expect(page).to_have_url(re.compile("/reader/" + keys[index] + r"\?annotation="))
        target = page.locator("#paper .body p").filter(has_text=samples[index][1])
        expect(target).to_be_focused()
        page.wait_for_function("""q => [...(CSS.highlights.get('novel-note-yellow') || [])]
            .some(range => range.toString() === q)""", arg=samples[index][1])
        page.go_back()
        expect(rows).to_have_count(2)
    if directory := os.getenv("WR_TOPIC_SCREENSHOTS"):
        page.screenshot(path=str(Path(directory) / "cross-book-topics.png"))
    one.get_by_text("编辑主题标签", exact=True).click()
    button(one, "移除「野外观测」").click()
    expect(rows).to_have_count(1)
    expect(rows).to_contain_text(samples[1][0])
    button(page, "风向 · 1").click()
    expect(rows).to_have_count(1)
    page.set_viewport_size({"width": 390, "height": 844})
    page.reload()
    expect(rows).to_have_count(1)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    if directory:
        page.screenshot(path=str(Path(directory) / "topic-mobile.png"))
    # After the original changes ambiguously, stay in the selected topic.
    mark, = page.request.get(base + "/api/books/" + keys[1] + "/annotations").json()["items"]
    cache = root / "books" / keys[1] / (cache_key_of(mark["url"]) + ".cache")
    cache.write_text((samples[1][1] + "\n") * 2)
    before = page.url
    button(rows, "回到原文").click()
    expect(page.locator("#summary")).to_contain_text("核对")
    assert page.url == before
    two.get_by_text("编辑主题标签", exact=True).click()
    button(two, "移除「风向」").click()
    expect(rows).to_have_count(0)
    expect(page.locator("#summary")).to_contain_text("没有摘录")
    button(page, "全部摘录").click()
    expect(rows).to_have_count(2)
    assert not errors
