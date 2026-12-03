"""Source A/B/C via the normal retry endpoint, then read and restore with the publisher down."""
import runpy
from pathlib import Path

import pytest

from novel_detail_web_actions import open_novel_tools

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def publisher(reader_browser, tmp_path, monkeypatch):
    from engine import source_mgr
    from server import novel_api, state
    asset = Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets/recent_chapters/harbor.py"
    monkeypatch.setattr(source_mgr, "SOURCES_DIR", str(tmp_path / "sources"))
    for module in [state, novel_api]:
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    book = runpy.run_path(str(asset))["RevisingHarbor"](tmp_path / "books")
    try:
        yield (*reader_browser, book)
    finally:
        book.close()


@pytest.mark.parametrize("width", [320, 1280])
def test_offline_comparison_and_restore(publisher, width, tmp_path):
    base, page, book = publisher
    page.set_viewport_size(dict(width=width, height=780))
    before = {n: book.cache(n).read_bytes() for n in range(1, 42)}
    api = f"{base}/api/books/{book.key}"
    url = book.url + "40.html"
    def open_history(local):
        page.goto(f"{base}/novel_detail?key={book.key}&catalog=" + ("local" if local else "full"))
        open_novel_tools(page)
        page.get_by_role("link", name="来源修订").click()
        expect(page.locator("#chapter")).to_be_enabled()
        page.locator("#chapter").select_option(url)
    open_history(False)
    fetch = page.get_by_role("button", name="联网重新获取本章")
    for release in ("A", "B", "C", "C"):
        book.publish(release)
        with page.expect_response(lambda r: "/chapter/40?" in r.url and r.request.method == "POST") as r:
            fetch.click()
        assert r.value.ok, r.value.text()
        expect(page.get_by_role("status")).to_have_text("已重新获取本章。")
        if release == "B":
            chapter = page.request.get(api + "/chapter/40").json()
            item = page.request.post(api + "/annotations", data=dict(
                url=url, chapter_revision=chapter["revision"], start=dict(paragraph=0, offset=3),
                end=dict(paragraph=0, offset=5), quote="校准", color="blue", note="标尺记录")).json()["item"]
            assert page.request.post(api + "/progress", data=dict(idx=40, chapter_url=url, pct=37)).ok
    expect(page.locator("#version option")).to_have_count(3)
    book.disconnect()
    open_history(True)
    expect(fetch).to_be_hidden()
    page.locator("#version").select_option(index=2)
    page.locator("#other").select_option(index=1)
    expect(page.locator("#diff")).to_contain_text("-甲版：潮位三格。")
    expect(page.locator("#diff")).to_contain_text("+乙版：校准蓝色标尺。")
    page.get_by_role("button", name="阅读选中版全文").click()
    expect(page.locator("#diff")).to_have_text(book.name(40) + "\n\n甲版：潮位三格。")
    page.get_by_role("button", name="返回版本差异").click()
    expect(page.locator("#notes")).to_contain_text("批注出自 #2 · 需核对原文 · 校准")
    page.get_by_role("button", name="固定选中版", exact=True).click()
    page.get_by_role("button", name="恢复选中版…").click()
    page.get_by_role("button", name="取消", exact=True).click()
    assert "丙版" in book.cache(40).read_text()
    page.get_by_role("button", name="恢复选中版…").click()
    page.get_by_role("button", name="确认恢复本章").press("Enter")
    expect(page.get_by_role("status")).to_have_text("已恢复选中版本。")
    assert page.request.get(api + "/chapter/40").json()["content"].endswith("甲版：潮位三格。")
    assert before == {n: book.cache(n).read_bytes() for n in before}
    assert page.request.get(api + "/progress").json()["pct"] == 37
    assert page.request.get(api + "/annotations").json()["items"] == [item]
    assert page.request.post(api + "/annotations/" + item["id"] + "/resolve", data={}).status == 409
    page.get_by_text("本书保留与占用", exact=True).click()
    page.locator("#keep").fill("0")
    page.get_by_role("button", name="预览保留设置").click()
    expect(page.locator("#plan")).to_contain_text("将移除 2 个旧版")
    page.screenshot(path=tmp_path / f"source-history-{width}.png", full_page=True)
    page.get_by_role("button", name="确认保留设置").click()
    expect(page.locator("#version option")).to_have_count(1)
    assert book.requests == ["/40.html"] * 4
    assert not (book.directory / ".reclean-originals").exists()
    page.get_by_role("link", name="返回作品详情").click()
    assert "catalog=local" in page.url
    page.goto(f"{base}/reader/{book.key}?ch=40&catalog=local")
    expect(page.locator("#paper")).to_contain_text("甲版：潮位三格。")
