from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from manga_detail_web_actions import open_manga_tools
from test_issue_coverage import issue_collection, chapter, mapped, read
from test_cbz_import import png

expect = pytest.importorskip("playwright.sync_api").expect


def test_pick_each_owned_copy_and_open_its_original_bookmarked_page(reader_browser, collection, tmp_path):
    base, page = reader_browser
    client, books, _ = collection
    single, omnibus = books[1], books[-1]
    page.set_viewport_size({"width": 390, "height": 800})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    detail = base + "/manga_detail?" + urlencode(dict(source="local_cbz", id=omnibus["key"], catalog="local"))
    page.goto(detail)

    def report():
        open_manga_tools(page)
        page.get_by_role("button", name="作品版本", exact=True).click()
        dialog = page.get_by_role("dialog", name="作品版本")
        dialog.get_by_role("button", name="收录期号", exact=True).click()
        return dialog

    dialog = report()
    dialog.get_by_role("button", name="编辑系列期号").click()
    dialog.get_by_label("系列期号").fill("1–6")
    dialog.get_by_role("button", name="保存系列期号").click()
    expect(dialog.get_by_text("缺期：1–6", exact=True)).to_be_visible()
    for work, issue in zip(books, (1, 2, 4)):
        mapped(client, work, issue, 1)
    page.reload()
    dialog = report()
    def edit(number, pg, basis):
        dialog.get_by_label("查看期号").select_option(str(number))
        dialog.get_by_role("button", name="编辑此期收录").click()
        dialog.get_by_label("本地章节").select_option(chapter(client, omnibus))
        dialog.get_by_label("起始原页").fill(str(pg))
        dialog.get_by_label("收录依据").select_option(basis)
        if basis == "publisher":
            dialog.get_by_label("目录出处").fill("岸线合订本 · 扉页目录")
        dialog.get_by_role("button", name="保存收录").click()
        expect(dialog.get_by_label("查看期号")).to_be_visible()
    edit(2, 1, "reader")
    edit(3, 3, "pending")
    expect(dialog.get_by_text("待核对：3", exact=True)).to_be_visible()
    expect(dialog.get_by_role("article").get_by_role("button")).to_have_count(0)
    edit(3, 3, "publisher")
    edit(4, 4, "reader")
    expect(dialog.get_by_text("缺期：5、6", exact=True)).to_be_visible()
    expect(dialog.get_by_text("待核对：无", exact=True)).to_be_visible()
    for gap in (5, 6):
        dialog.get_by_label("查看期号").select_option(str(gap))
        expect(dialog.get_by_role("article")).to_have_count(0)
        expect(dialog.get_by_text("没有登记收录此期的已持有副本。")).to_be_visible()
    before = {}
    for work, n in ((single, 2), (omnibus, 3)):
        marks = f"/api/manga/local_cbz/{work['key']}/bookmarks"
        added = client.post(marks, json=dict(chapter_id=chapter(client, work), label="航测", page=n))
        assert added.status_code == 200
        assert client.post(marks + "/" + added.json["id"], json=dict(note=work["title"])).status_code == 200
        before[marks] = client.get(marks).json["items"]
    for index, (number, work, pg, color) in enumerate(((2, single, 1, "green"), (2, omnibus, 1, "yellow"),
                                                       (3, omnibus, 3, "orange"))):
        dialog.get_by_label("查看期号").select_option(str(number))
        expect(dialog.get_by_role("article")).to_have_count(2 if number == 2 else 1)
        if index == 0:
            page.screenshot(path=tmp_path / "issue-2-choose-copy.png")
        row = dialog.get_by_role("article").filter(has=page.get_by_role("heading", name=work["title"], exact=True))
        row.get_by_role("button", name=f"打开原第 {pg} 页").click()
        page.wait_for_url("**/manga_reader?**")
        args = parse_qs(urlsplit(page.url).query)
        assert (args["cid"], args["catalog"], args["chapter_id"], args["pg"]) == (
            [work["key"]], ["local"], [chapter(client, work)], [str(pg)])
        image = page.locator(f"#stage img[src*='/img/{pg - 1}?']")
        image.first.wait_for()
        image.first.evaluate("el => el.decode()")
        assert page.request.get(image.first.evaluate("el => el.currentSrc")).body() == png(color)
        if index == 0:
            if page.locator(".toc-btn").evaluate("el => !!el.closest('.hidden')"):
                page.mouse.click(195, 400)
            page.locator(".toc-btn").click()
            page.locator("#open-page-marks").click()
            marks_panel = page.locator("#manga-page-marks")
            expect(marks_panel.locator("li")).to_have_count(1)
            marks_panel.locator("li").filter(has_text=single["title"]).get_by_text("从这里阅读").click()
            page.wait_for_function("() => new URLSearchParams(location.search).get('pg') === '2'")
            assert parse_qs(urlsplit(page.url).query)["cid"] == [single["key"]]
            bookmarked = page.locator("#stage img[src*='/img/1?']").first
            bookmarked.evaluate("el => el.decode()")
            assert page.request.get(bookmarked.evaluate("el => el.currentSrc")).body() == png("purple")
        if number == 3:
            page.screenshot(path=tmp_path / "issue-3-omnibus-original.png")
        if index == 0:
            page.goto(detail)
        else:
            page.go_back()
            page.wait_for_url("**/manga_detail?**")
        dialog = report()
    assert not errors
    for path, items in before.items():
        assert client.get(path).json["items"] == items
    assert read(client, single)["missing"] == [5, 6]
