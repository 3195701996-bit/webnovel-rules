"""Rendered edition matching in the normal Web detail tools; no external traffic by default."""
import io
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from engine import open_library as ol
from manga_detail_web_actions import open_manga_tools
from novel_detail_web_actions import open_novel_tools
import test_catalog_match as support

catalog_env = support.catalog

expect = pytest.importorskip("playwright.sync_api").expect
service_get = ol._get


@pytest.mark.parametrize("kind,width", [("novel", 1180), ("manga", 320)])
def test_select_fields_reopen_and_restore(kind, width, reader_browser, isolated_comic_library, catalog_env, monkeypatch):
    client, _ = catalog_env
    base, page = reader_browser
    evidence = os.environ.get("READER091_LIVE_QA")
    live = bool(evidence and kind == "novel")
    if live:
        root = Path(evidence)
        root.mkdir(exist_ok=True, parents=True)
        def record(url, limit):
            raw = service_get(url, limit)
            name = "search.json" if "/search.json?" in url else Path(urlsplit(url).path).name
            (root/name).write_bytes(raw)
            return raw
        monkeypatch.setattr(ol, "_get", record)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_viewport_size(dict(width=width, height=790))
    if kind == "novel":
        path = "/novel_detail?key=port-a&catalog=local"
        api = "/api/books/port-a"
        original = "港口校订本"
        tools = open_novel_tools
    else:
        stream = io.BytesIO()
        original = "港口画册"
        with ZipFile(stream, "w") as z:
            z.writestr("001.jpg",support.art())
            z.writestr("ComicInfo.xml",f"<ComicInfo><Title>{original}</Title></ComicInfo>")
        cid = client.post("/api/manga/import?filename=harbour.cbz",data=stream.getvalue()).json["key"]
        path = f"/manga_detail?source=local_cbz&id={cid}&catalog=local"
        api = f"/api/manga/local_cbz/{cid}"
        tools = open_manga_tools
    page.goto(base+path)
    expect(page.locator("#title")).to_have_text(original)
    tools(page)
    page.get_by_role("button",name="匹配外部书目").click()
    dlg = page.get_by_role("dialog",name="匹配外部书目")
    dlg.get_by_label("ISBN", exact=True).fill("123")
    dlg.get_by_text("搜索书目",exact=True).click()
    expect(dlg.get_by_role("status")).to_contain_text("校验失败")
    dlg.get_by_label("ISBN", exact=True).fill("9780141439518")
    dlg.get_by_text("搜索书目",exact=True).click()
    row = dlg.locator("[data-results] article").first
    expect(row).to_contain_text("2003",timeout=30000)
    row.get_by_role("button",name="预览此版").click()
    save = dlg.get_by_role("button",name="应用选中字段")
    expect(save).to_be_visible(timeout=45000)
    expect(save).to_be_disabled()
    expect(dlg.get_by_role("button", name="搜索书目")).to_be_hidden()
    expect(dlg.locator("[data-preview]")).to_contain_text("OL3700132M" if live else "OL102M")
    if live:
        expect(dlg.get_by_label("候选书名")).to_have_value("Pride and Prejudice")
        assert dlg.locator("img").evaluate("(img) => img.decode().then(() => img.naturalWidth > 0)")
        page.screenshot(path=str(root/"web-edition.png"))
    dlg.get_by_label("采用书名",exact=True).check()
    dlg.get_by_label("候选书名").fill("港区资料 · 读者校订")
    dlg.get_by_label("采用封面",exact=True).check()
    save.click()
    expect(dlg.get_by_role("status")).to_contain_text("已应用")
    dlg.get_by_role("button",name="关闭").click()
    page.reload()
    expect(page.locator("#title")).to_have_text("港区资料 · 读者校订")
    if kind == "novel":
        detail = client.get(api).json
        assert detail["author"] == "我的署名" and detail["intro"] == "旧简介"
        assert client.get(api + "/local-cover").status_code == 200
    tools(page)
    page.get_by_role("button",name="匹配外部书目").click()
    dlg.get_by_role("button",name="恢复匹配前资料").click()
    dlg.get_by_role("button",name="确认恢复").click()
    expect(dlg.get_by_role("status")).to_contain_text("已恢复")
    dlg.get_by_role("button",name="关闭").click()
    expect(page.locator("#title")).to_have_text(original)
    assert not errors

def test_title_author_choose_another_edition_and_cancel(reader_browser, catalog_env):
    base, page = reader_browser
    client, _ = catalog_env
    page.goto(base + "/novel_detail?key=port-a&catalog=local")
    open_novel_tools(page)
    page.get_by_role("button", name="匹配外部书目").click()
    dlg = page.get_by_role("dialog", name="匹配外部书目")
    dlg.get_by_label("书名", exact=True).fill("Harbour Charts")
    dlg.get_by_label("作者", exact=True).fill("Mariner")
    dlg.get_by_role("button", name="搜索书目").click()
    dlg.get_by_role("button", name="同作其他版本").first.click()
    row = dlg.locator("[data-results] article").filter(has_text="1950")
    row.get_by_role("button", name="预览此版").click()
    preview = dlg.locator("[data-preview]")
    expect(preview).to_contain_text("OL101M")
    dlg.get_by_label("采用书名", exact=True).check()
    dlg.get_by_role("button", name="返回候选版本").click()
    dlg.locator("[data-results] article").filter(has_text="2003").get_by_role("button", name="预览此版").click()
    expect(preview).to_contain_text("OL102M")
    expect(dlg.get_by_role("button", name="应用选中字段")).to_be_disabled()
    dlg.get_by_role("button", name="关闭").click()
    expect(page.locator("#title")).to_have_text("港口校订本")
    assert not client.get("/api/books/port-a/catalog-match").json["restorable"]
