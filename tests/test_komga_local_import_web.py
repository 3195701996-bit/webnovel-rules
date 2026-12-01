"""Exercise the local copy importer without an available Komga connection."""
import json
from urllib.parse import parse_qs, urlsplit

from PIL import Image

from manga_detail_web_actions import open_manga_tools


def test_partial_download_recheck_and_replay(isolated_comic_library, reader_browser):
    from playwright.sync_api import expect

    _, root = isolated_comic_library
    base, page = reader_browser
    page.set_viewport_size({"width": 320, "height": 740})
    work = "a" * 32 + "~series"
    source = root / "downloads" / "komga" / work
    book = source / "volume"
    book.mkdir(parents=True)
    (source / "_info.json").write_text(json.dumps({
        "title": "海岸图录", "chapters": [{"id": "volume", "name": "上册", "download_page_count": 2}],
    }), encoding="utf-8")
    Image.new("RGB", (32, 32), "orange").save(book / "0000.png")
    last_page = book / "0001.png"

    def complete_download():
        Image.new("RGB", (32, 32), "blue").save(last_page)

    source_detail = base + "/manga_detail?source=komga&catalog=local&id=" + work
    page.goto(base + "/manga_download?source=komga&cid=" + work)
    importer = page.get_by_role("region", name="独立本地漫画")
    submit = importer.get_by_role("button", name="导入为独立 CBZ")
    refresh = importer.get_by_role("button", name="重新检查下载")
    open_copy = importer.get_by_role("link", name="打开独立本地漫画")
    status = importer.get_by_role("status")
    expect(status).to_have_text("请先完整下载至少一册。")
    expect(submit).to_be_disabled()
    expect(open_copy).to_be_hidden()
    complete_download()
    refresh.click()
    expect(status).to_contain_text("1 册")
    assert not (root / "downloads" / "local_cbz").exists()

    # Another window removes a page after eligibility was displayed.
    last_page.unlink()
    submit.press("Enter")
    expect(status).to_contain_text("未能确认导入结果")
    expect(open_copy).to_be_hidden()
    expect(submit).to_be_disabled()
    refresh.click()
    expect(status).to_have_text("请先完整下载至少一册。")
    complete_download()
    refresh.click()
    expect(submit).to_be_enabled()
    submit.press("Enter")
    expect(status).to_have_text("已导入书架。")
    target = open_copy.get_attribute("href")
    params = parse_qs(urlsplit(target).query)
    assert params["source"] == ["local_cbz"] and params["catalog"] == ["local"]
    assert [entry.name for entry in (root / "downloads" / "local_cbz").iterdir()] == params["id"]

    page.goto(source_detail)
    open_manga_tools(page)
    page.get_by_role("button", name="管理本地内容").click()
    expect(status).to_contain_text("1 册")
    submit.press("Enter")
    expect(status).to_have_text("书架中已有相同的独立漫画。")
    expect(open_copy).to_have_attribute("href", target)
    expect(open_copy).to_be_focused()
    open_copy.press("Enter")
    expect(page).to_have_url(base + target)
    expect(page.locator("#catalog-heading")).to_have_text("本地目录")
    expect(page.locator("#komga-import")).to_have_count(0)
    page.locator("#continue-btn").click()
    page.wait_for_function("() => document.querySelector('#stage img')?.naturalWidth === 32")
