"""Real chapter catalogs, map generation, edition checks and highlighted reader text in Chrome."""
import json
import re

import pytest

from novel_detail_web_actions import open_novel_tools
from novel_reader_controls import reveal_reader_tools
from server import novel_api, state
from test_novel_annotations import cache, write_catalog

expect = pytest.importorskip("playwright.sync_api").expect
KEY = "estuary"
BOOK = "海湾观测笔记"
TOPIC = "潮界"
ORIGINAL = "🧭南岸第51次测绘，记录潮界与回流水位。"
URL = "urn:observations:51"


@pytest.fixture
def atlas(tmp_path, monkeypatch):
    books = tmp_path / "books"
    folder = books / KEY
    folder.mkdir(parents=True)
    for mod in (novel_api, state):
        monkeypatch.setattr(mod, "BOOKS_DIR", str(books))
    monkeypatch.setattr(novel_api, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    chapters = [dict(name=f"观测记录 {i:02}", url=f"urn:observations:{i}") for i in range(1, 54)]
    write_catalog(folder, chapters)
    catalog = folder / "_state.json"
    data = json.loads(catalog.read_text())
    data["book"]["name"] = BOOK
    catalog.write_text(json.dumps(data, ensure_ascii=False))
    for i in (1, 51):
        filler = [f"第 {j} 号浮标的读数已核对。" for j in range(64)]
        cache(folder, chapters[i-1]["url"], "\n".join(filler + [
            ORIGINAL if i == 51 else "北岸踏勘确认潮界的边缘。", "观测结束。"]))
    return folder


def check(page, number):
    page.get_by_role("checkbox", name=f"{number} · 观测记录 {number:02}", exact=True).check()


def prepare(page, base, width):
    page.set_viewport_size(dict(width=width, height=770))
    page.goto(base + "/novel_detail?key=" + KEY + "&catalog=local")
    open_novel_tools(page)
    if width == 320:
        page.get_by_role("link", name="导出划线笔记").click()
    page.get_by_role("link", name="读书思维导图").click()
    expect(page.locator("#map-page")).to_contain_text("1 / 2")
    check(page, 1)
    page.get_by_role("button", name="下一页").click()
    check(page, 51)
    page.get_by_label("筛选章节").fill("记录 53")
    page.get_by_label("筛选章节").press("Enter")
    check(page, 53)
    expect(page.locator("#map-selection")).to_contain_text("3 / 24")
    page.get_by_role("textbox", name="关联关键词（可选）").fill(TOPIC)
    with page.expect_response(lambda r: r.url.endswith("/mind-map") and r.request.method == "POST") as response:
        page.get_by_role("button", name="生成导图").click()
    assert response.value.status == 200, response.value.text()
    result = response.value.json()
    assert [row["index"] for row in result["chapters"]] == [1, 51]
    expect(page.locator("#map-unavailable")).to_contain_text("观测记录 53")
    return result


def topic_hit(page):
    page.get_by_role("button", name="主题关联").click()
    branches = page.locator("#map-branches")
    topic = branches.get_by_role("button", name=re.compile("潮界.*2 章"))
    expect(topic).to_have_attribute("aria-expanded", "true")
    topic.press("Enter")
    found = branches.get_by_role("button", name=re.compile(ORIGINAL))
    expect(found).to_have_count(0)
    topic.press("Enter")
    expect(found).to_contain_text("观测记录 51")
    return found


@pytest.mark.parametrize("width", [1180, 320])
def test_real_map_links_to_exact_passage_and_restores_graph(atlas, reader_browser, width, tmp_path):
    base, page = reader_browser
    errors, requests = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("request", lambda req: requests.append(req.post_data_json) if req.url.endswith("/locations/resolve") else None)
    page.set_default_timeout(7000)
    result = prepare(page, base, width)
    mark = next(item for item in result["chapters"][1]["passages"] if item["label"] == ORIGINAL)
    graph_url = page.url
    hit = topic_hit(page)
    hit.focus()
    expect(page.locator("#map-graph svg path")).to_have_count(3)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path / f"map-{width}.png")
    # Both the chapter number and reader TOC have changed since the map was generated.
    catalog = atlas / "_state.json"
    data = json.loads(catalog.read_text())
    data["chapters"].insert(0, data["chapters"].pop(50))
    catalog.write_text(json.dumps(data, ensure_ascii=False))
    hit.press("Enter")
    expect(page).to_have_url(re.compile(r"/reader/estuary\?map_hit="))
    highlighted = page.locator("#paper mark")
    expect(highlighted).to_have_text(ORIGINAL)
    expect(highlighted).to_be_in_viewport()
    expect(highlighted.locator("..")).to_be_focused()
    assert highlighted.evaluate("m => [...m.parentNode.parentNode.children].indexOf(m.parentNode)") == mark["anchor"]["paragraph"]
    assert page.evaluate("displayedChapter.index") == 1
    assert requests == [dict(anchor=mark["anchor"], read=True)] * 2
    page.screenshot(path=tmp_path / f"passage-{width}.png")
    if width == 320:
        reveal_reader_tools(page)
        page.get_by_role("link", name="返回思维导图").click()
    else:
        page.go_back()
    expect(page).to_have_url(graph_url)
    expect(page.get_by_role("button", name="主题关联")).to_have_attribute("aria-pressed", "true")
    expect(page.get_by_role("button", name=re.compile(ORIGINAL))).to_be_visible()
    # Exercise restoration even when the browser has dropped the page from its back/forward cache.
    page.reload()
    expect(page.get_by_role("button", name=re.compile(ORIGINAL))).to_be_focused()
    expect(page.locator("#map-selection")).to_contain_text("3 / 24")
    page.locator("#map-settings summary").first.press("Enter")
    expect(page.get_by_label("筛选章节")).to_have_value("记录 53")
    expect(page.get_by_role("checkbox")).to_be_checked()
    assert not errors


@pytest.mark.parametrize("change", ["source", "text-at-arrival"])
def test_map_refuses_changed_version_or_paragraph(atlas, reader_browser, change):
    base, page = reader_browser
    result = prepare(page, base, 1180)
    hit = topic_hit(page)
    catalog = atlas / "_state.json"
    if change == "source":
        data = json.loads(catalog.read_text())
        data["book"]["source_uid"] = "different-edition"
        catalog.write_text(json.dumps(data))
    else:
        def edit_then_open(route):
            cache(atlas, URL, "替代段落\n" + ORIGINAL)
            route.continue_()
        page.route("**/reader/estuary?map_hit=*", edit_then_open)
    hit.click()
    if change == "source":
        expect(page.locator("#map-status")).to_contain_text("版本已变化")
        expect(page.locator("#map-result")).to_be_visible()
    else:
        expect(page.locator("#paper")).to_contain_text("变化")
        expect(page.locator("#paper mark, #paper h1")).to_have_count(0)
        page.go_back()
        expect(page.get_by_role("button", name=re.compile(ORIGINAL))).to_be_visible()
    assert result["edition"] and not (atlas.parent.parent / "progress.json").exists()


def test_chapter_limit_keywords_empty_catalog_and_missing_body(atlas, reader_browser):
    base, page = reader_browser
    page.goto(base + "/books/" + KEY + "/notes/mind-map")
    for number in range(1, 25):
        check(page, number)
    expect(page.locator("#map-selection")).to_contain_text("24 / 24")
    row = page.get_by_role("checkbox", name="25 · 观测记录 25")
    expect(row).to_be_disabled()
    page.locator("#map-chosen summary").click()
    page.get_by_role("button", name="移除观测记录 01").click()
    expect(row).to_be_enabled()
    field = page.get_by_role("textbox", name="关联关键词（可选）")
    field.fill(",".join(str(i) for i in range(9)))
    page.get_by_role("button", name="生成导图").click()
    expect(page.get_by_role("status").filter(has_text="最多填写")).to_be_visible()
    expect(field).to_be_focused()
    field.fill("")
    page.get_by_label("筛选章节").fill("不存在的章")
    page.get_by_label("筛选章节").press("Enter")
    expect(page.get_by_role("group", name="章节列表")).to_have_text("没有匹配的章节。")
    expect(page.locator("#map-selection")).to_contain_text("23 / 24")
    page.get_by_role("button", name="生成导图").click()
    expect(page.locator("#map-summary")).to_have_text("0 章 · 0 处原文")
    expect(page.locator("#map-unavailable li")).to_have_count(23)
    expect(page.locator("#map-branches button")).to_have_count(0)


def test_open_map_from_reader_notes_then_return_to_same_chapter(atlas, reader_browser):
    base, page = reader_browser
    page.set_viewport_size(dict(width=1180, height=770))
    page.goto(base + "/reader/estuary?ch=51&chapter_url=urn%3Aobservations%3A51")
    expect(page.locator("#paper h1")).to_have_text("观测记录 51")
    origin = page.url
    reveal_reader_tools(page)
    page.get_by_role("button", name="划线笔记", exact=True).click()
    notes = page.get_by_role("dialog", name="划线笔记")
    notes.get_by_role("link", name="读书思维导图").click()
    expect(page.locator("#map-page")).to_contain_text("1 / 2")
    back = page.get_by_role("link", name="返回阅读器")
    expect(back).to_have_attribute("href", origin)
    back.click()
    expect(page).to_have_url(origin)
    expect(page.locator("#paper h1")).to_have_text("观测记录 51")
