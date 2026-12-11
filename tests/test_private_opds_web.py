"""Browser plugin not available: normal shelf -> private OPDS -> local reader."""
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect
from test_private_opds import private_catalog as private_catalog
from test_private_opds_services import real_private_opds as real_private_opds


def editor(page, fixture, mode="basic", secret="synthetic-one"):
    page.get_by_role("button", name="添加私人书目", exact=True).click()
    expect(page.get_by_role("heading", name="公共书目", exact=True)).to_be_hidden()
    page.get_by_label("连接名称", exact=True).fill("私人测绘连接")
    page.get_by_label("私人 OPDS 地址", exact=True).fill(fixture["root"] + "/catalog")
    page.get_by_label("服务器认证", exact=True).select_option(mode)
    if mode == "basic":
        page.get_by_label("服务器用户名", exact=True).fill("owner")
    if mode != "none":
        page.locator("#private-editor input[name=secret]").fill(secret)


@pytest.mark.parametrize("width,scale", [(320,1),(1180,1),(320,2)])
def test_create_browse_import_remove_and_read_local(private_catalog, reader_browser, tmp_path, width, scale):
    f = private_catalog
    base,page = reader_browser
    page.set_default_timeout(5000)
    page.set_viewport_size(dict(width=width,height=820))
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    external=[]
    page.on("request",lambda r:external.append(r.url) if r.url.startswith(f["root"]) else None)
    page.goto(base+"/library?tab=downloaded")
    page.get_by_role("link",name="在线书目",exact=True).click()
    expect(page).to_have_title("在线书目 · 书架")
    page.evaluate("scale=>document.documentElement.style.fontSize=(scale*100)+'%'",scale)
    editor(page,f,secret="incorrect")
    page.get_by_role("button",name="保存并打开",exact=True).click()
    expect(page.locator("#private-status")).to_contain_text("拒绝访问")
    expect(page.locator("#private-editor")).to_be_visible()
    expect(page.locator("#private-editor input[name=secret]")).to_have_attribute("type","password")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path/f"private-editor-{width}-{scale}.png",full_page=True)
    page.locator("#private-editor input[name=secret]").fill("synthetic-one")
    page.get_by_role("button",name="保存并打开",exact=True).click()
    expect(page.locator("#title")).to_have_text("私人测绘资料")
    query=parse_qs(urlsplit(page.url).query)
    assert len(query["connection"][0])==32 and query["revision"]==["1"]
    assert "synthetic" not in page.url and "owner" not in page.url
    page.get_by_label("检索此书目",exact=True).fill("海港 & 潮位")
    page.get_by_role("button",name="搜索书目",exact=True).click()
    expect(page.locator("#title")).to_have_text("私人测绘资料")
    row=page.locator("article").filter(has=page.get_by_text("港口资料 cbz",exact=True))
    row.get_by_role("button",name="加入书架 · CBZ",exact=True).click()
    expect(row.get_by_role("status")).to_contain_text("已加入书架")
    local_url=row.get_by_role("link",name="打开作品",exact=True).get_attribute("href")
    page.goto(base+"/opds")
    page.get_by_role("button",name="移除连接",exact=True).click()
    page.get_by_role("button",name="取消",exact=True).click()
    expect(page.get_by_role("link",name="私人测绘连接",exact=True)).to_be_visible()
    page.get_by_role("button",name="移除连接",exact=True).click()
    page.get_by_role("button",name="确认移除",exact=True).click()
    expect(page.locator("#private-status")).to_contain_text("已取回的书继续保留")
    expect(page.get_by_role("link",name="私人测绘连接",exact=True)).to_have_count(0)
    calls=len(f["seen"])
    page.goto(base+local_url)
    page.locator("#continue-btn").click()
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    color=page.locator("#stage img").first.evaluate("el=>{let c=document.createElement('canvas');c.width=c.height=1;c.getContext('2d').drawImage(el,0,0);return [...c.getContext('2d').getImageData(0,0,1,1).data]}")
    assert color==[0,128,128,255]
    assert len(f["seen"])==calls
    assert not external and not errors
    storage=page.evaluate("JSON.stringify([localStorage,sessionStorage])")
    assert "synthetic-one" not in storage
    page.screenshot(path=tmp_path/f"private-local-{width}-{scale}.png")


def test_two_windows_keep_their_connection_revision(private_catalog, reader_browser):
    f=private_catalog
    base,page=reader_browser
    page.set_default_timeout(5000)
    page.goto(base+"/opds")
    editor(page,f)
    page.get_by_role("button",name="保存并打开",exact=True).click()
    expect(page.locator("#title")).to_have_text("私人测绘资料")
    context=page.context.browser.new_context(storage_state=page.context.storage_state())
    other=context.new_page()
    other.set_default_timeout(5000)
    try:
        other.goto(base+"/opds")
        other.get_by_role("button",name="修改连接",exact=True).click()
        other.get_by_label("连接名称",exact=True).fill("另一窗口改名")
        expect(other.locator("#private-editor input[name=secret]")).to_have_value("")
        other.get_by_role("button",name="保存并打开",exact=True).click()
        expect(other.locator("#title")).to_have_text("私人测绘资料")
        assert parse_qs(urlsplit(other.url).query)["revision"]==["2"]
        row=page.locator("article").filter(has=page.get_by_text("港口资料 cbz",exact=True))
        row.get_by_role("button",name="加入书架 · CBZ",exact=True).click()
        expect(row.get_by_role("status")).to_contain_text("连接已修改")
        expect(row.get_by_role("link",name="打开作品",exact=True)).to_have_count(0)
        assert f["client"].get("/api/manga/library").json["comics"] == []
    finally:context.close()


@pytest.mark.parametrize("width,mode", [(320,"basic"),(1180,"api_key")])
def test_real_https_provider_through_shelf_and_readers(real_private_opds, reader_browser, tmp_path, width, mode):
    f=real_private_opds
    base,page=reader_browser
    page.set_default_timeout(8000)
    page.set_viewport_size(dict(width=width,height=820))
    errors=[]
    page.on("pageerror",lambda error:errors.append(str(error)))
    page.goto(base+"/library?tab=downloaded")
    page.get_by_role("link",name="在线书目",exact=True).click()
    page.get_by_role("button",name="添加私人书目",exact=True).click()
    page.get_by_label("连接名称",exact=True).fill("独立 HTTPS 测绘资料")
    page.get_by_label("私人 OPDS 地址",exact=True).fill(f["url"])
    page.get_by_label("服务器认证",exact=True).select_option(mode)
    if mode=="basic":page.get_by_label("服务器用户名",exact=True).fill(f["username"])
    page.locator("#private-editor input[name=secret]").fill(f["secret"] if mode=="basic" else f["first"])
    page.get_by_role("button",name="保存并打开",exact=True).click()
    page.get_by_role("link",name="Latest books",exact=True).click()
    feed=page.url
    assert "connection=" in feed
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path/f"real-tls-feed-{width}.png",full_page=True)
    for label,fmt in [("海岸交班簿 1: 海岸交班簿 第1卷","CBZ"),("航道测量手记 1: 航道测量手记","EPUB")]:
        page.goto(feed)
        row=page.locator("article").filter(has=page.get_by_text(label,exact=True))
        row.get_by_role("button",name="加入书架 · "+fmt,exact=True).click()
        expect(row.get_by_role("status")).to_contain_text("已加入书架")
        row.get_by_role("link",name="打开作品",exact=True).click()
        if fmt=="CBZ":
            page.locator("#continue-btn").click()
            page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
            color=page.locator("#stage img").first.evaluate("el=>{let c=document.createElement('canvas');c.width=c.height=1;c.getContext('2d').drawImage(el,0,0);return [...c.getContext('2d').getImageData(0,0,1,1).data]}")
            assert color==[0,128,128,255]
        else:
            page.get_by_text("第2章 水深",exact=True).click()
            expect(page.locator("body")).to_contain_text("水深数据逐项核对")
        page.screenshot(path=tmp_path/f"real-tls-{fmt}-{width}.png")
    assert not errors
