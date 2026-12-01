"""Real Chrome through Settings, file import and both edition detail pages."""

import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import expect

from novel_detail_web_actions import open_novel_tools
from test_import_tags import labels, ref
import test_book_transfer
from test_manga_read_lists import comic

tag_libraries = test_book_transfer.libraries


def settings(base, page):
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="自动标签", exact=True).press("Enter")
    expect(page.locator("#message")).to_have_text("已读取保存的规则")


def review(page, source, fmt, tags):
    page.get_by_label("来源标识").fill(source)
    page.get_by_label("导入类型").select_option(fmt)
    page.get_by_label("标签（每行一个）").fill("\n".join(tags))
    page.get_by_role("button", name="预览规则").press("Enter")
    expect(page.locator("#review-title")).to_be_focused()


def upload(base, page, path, route, status):
    page.goto(base + "/library?tab=downloaded")
    with page.expect_response(lambda r: route + "?" in r.url) as uploaded:
        page.locator("#local-book-file").set_input_files(path)
    assert uploaded.value.status == status, uploaded.value.text()
    link = page.get_by_role("link", name="打开作品", exact=True)
    expect(link).to_be_visible()
    params = parse_qs(urlsplit(link.get_attribute("href")).query)
    return params["id" if route == "/api/manga/import" else "key"][0]


def shot(page, name):
    evidence = os.environ.get("WR_TAG_EVIDENCE")
    if evidence:
        page.screenshot(path=Path(evidence) / name, full_page=True)


def test_selective_backfill_manual_pin_and_duplicate(tag_libraries, reader_browser, tmp_path):
    c, use = tag_libraries
    use("tags-chrome")
    base, page = reader_browser
    page.set_viewport_size({"width": 360, "height": 800})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    route = "/api/books/import"
    book = tmp_path / "海图.txt"
    book.write_text("第一章 潮汐\n海图甲版。", encoding="utf-8")
    first = ref("novel", upload(base, page, book, route, 201))
    book.write_text("第一章 潮汐\n海图乙版。", encoding="utf-8")
    second = ref("novel", upload(base, page, book, route, 201))
    settings(base, page)
    review(page, "local", "txt", ["航海", "待整理"])
    expect(page.locator("#count")).to_have_text("涉及 2 部作品，已选回填 0 部")
    row = page.locator("#items li").filter(has_text=first["key"])
    row.get_by_text("作品标识").click()
    row.get_by_role("checkbox").check()
    expect(page.locator("#count")).to_contain_text("已选回填 1 部")
    assert labels(c, first)["tags"] == labels(c, second)["tags"] == []
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    shot(page, "preview-360.png")
    page.get_by_role("button", name="保存规则").press("Enter")
    expect(page.locator("#message")).to_have_text("变更已保存")
    assert labels(c, first)["automatic"] == ["待整理", "航海"]
    assert upload(base, page, book, route, 200) == second["key"]
    assert labels(c, second)["tags"] == []
    book.write_text("第一章 风向\n第三版，记录今日风向。", encoding="utf-8")
    new = ref("novel", upload(base, page, book, route, 201))
    page.get_by_role("link", name="打开作品", exact=True).click()
    open_novel_tools(page)
    page.get_by_role("link", name="作品标签", exact=True).press("Enter")
    page.get_by_role("button", name="手工保留“航海”").press("Enter")
    expect(page.locator("#labels")).to_contain_text("航海 · 手工、规则")
    page.get_by_role("button", name="移除“待整理”").click()
    expect(page.locator("#labels")).not_to_contain_text("待整理")
    page.get_by_label("手工标签", exact=True).fill("我的资料")
    page.get_by_role("button", name="添加手工标签").press("Enter")
    expect(page.locator("#labels")).to_contain_text("我的资料 · 手工")
    page.reload()
    expect(page.locator("#labels")).to_contain_text("航海 · 手工、规则")
    shot(page, "edition-tags-360.png")
    assert upload(base, page, book, route, 200) == new["key"]
    assert labels(c, new)["tags"] == ["我的资料", "航海"]
    settings(base, page)
    page.get_by_role("button", name="编辑", exact=True).click()
    page.get_by_role("button", name="预览删除").click()
    expect(page.locator("#items li")).to_have_count(2)
    expect(page.locator("#items").get_by_role("checkbox")).to_have_count(0)
    page.get_by_role("button", name="确认删除规则").click()
    expect(page.locator("#rules")).to_have_text("暂无规则")
    assert labels(c, first)["tags"] == []
    assert labels(c, new)["manual"] == ["我的资料", "航海"]
    assert labels(c, new)["automatic"] == []
    assert not errors


def test_comic_detail_and_failed_save(tag_libraries, reader_browser, tmp_path):
    c, use = tag_libraries
    use("comic-tags")
    base, page = reader_browser
    settings(base, page)
    review(page, "local_cbz", "cbz", ["图册"])
    page.route("**/api/import-tag-rules/apply", lambda r: r.abort())
    page.get_by_role("button", name="保存规则").click()
    expect(page.locator("#review")).to_be_hidden()
    expect(page.locator("#message")).not_to_have_text("变更已保存")
    assert c.get("/api/import-tag-rules").json["rules"] == []
    page.unroute("**/api/import-tag-rules/apply")
    review(page, "local_cbz", "cbz", ["图册"])
    page.get_by_role("button", name="保存规则").press("Enter")
    expect(page.locator("#message")).to_have_text("变更已保存")
    archive = tmp_path / "潮汐.cbz"
    archive.write_bytes(comic({"Series": "沿岸测绘", "Number": "1"}, "潮汐", (92, 133, 181)))
    key = upload(base, page, archive, "/api/manga/import", 201)
    page.get_by_role("link", name="打开作品", exact=True).click()
    more = page.get_by_role("button", name="更多操作")
    expect(more).to_be_enabled()
    more.press("Enter")
    page.get_by_role("link", name="作品标签", exact=True).press("Enter")
    expect(page.locator("#labels")).to_contain_text("图册 · 规则")
    page.get_by_role("button", name="手工保留“图册”").click()
    expect(page.locator("#labels")).to_contain_text("图册 · 手工、规则")
    page.reload()
    expect(page.locator("#labels")).to_contain_text("图册 · 手工、规则")
    shot(page, "comic-tags-wide.png")
    page.get_by_role("link", name="返回作品详情").click()
    expect(page.get_by_role("button", name="更多操作")).to_be_enabled()
    assert labels(c, ref("manga", key, "local_cbz"))["tags"] == ["图册"]
