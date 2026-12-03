from xml.etree import ElementTree

import pytest
from playwright.sync_api import expect

from engine import rss, rss_opml
from test_rss_api import RSS_URL, ATOM_URL, client as client, upstream as upstream, rss_document
from test_book_transfer import libraries as libraries


def outline(first=RSS_URL, second=ATOM_URL):
    return f"""<?xml version="1.0" encoding="UTF-8"?>
    <opml version="2.0"><body>
      <outline text="工程"><outline text="现场"><outline text="甲刊" xmlUrl="{first}"/></outline></outline>
      <outline text="存档"><outline text="甲刊副签" xmlUrl="{first}"/></outline>
      <outline text="乙刊" xmlUrl="{second}"/><outline text="过期地址" xmlUrl="bad://invalid"/>
    </body></opml>""".encode()


def test_import_only_selected_retry_failed_roundtrip(client, upstream):
    base = "/api/rss/opml"
    pre = client.post(base + "/preview", data=outline()).json
    assert pre["duplicates"] == 1 and len(pre["invalid"]) == 1
    one, two = pre["items"]
    assert client.get("/api/rss").json["feeds"] == []
    original = upstream[ATOM_URL]
    from requests.exceptions import Timeout
    upstream[ATOM_URL] = Timeout()
    assert client.post(base + "/import", json=two).status_code == 502
    assert client.get("/api/rss").json["feeds"] == []
    upstream[ATOM_URL] = original
    added = client.post(base + "/import", json=two)
    assert added.status_code == 201 and added.json["added"]
    saved = client.post(base + "/import", json=one)
    assert saved.status_code == 201
    assert not client.post(base + "/import", json=one).json["added"]
    exported = client.get(base + "/export")
    root = ElementTree.fromstring(exported.data)
    assert {(r.get("text"), r.get("xmlUrl")) for r in root.findall(".//outline[@xmlUrl]")} == {
        ("乙刊", ATOM_URL), ("甲刊副签", RSS_URL), ("甲刊", RSS_URL)}
    assert root.find("./body/outline[@text='工程']/outline[@text='现场']/outline").get("xmlUrl") == RSS_URL
    assert all(t["subscribed"] for t in client.post(base + "/preview", data=exported.data).json["items"])
    assert client.delete("/api/rss/" + saved.json["feed"]["id"]).status_code == 200
    assert RSS_URL.encode() not in client.get(base + "/export").data


def test_reject_invalid_outline_without_subscribing(client):
    for raw in [b"<?xml version='1.0'?><!DOCTYPE opml><opml><body/></opml>",
                b"<opml/>", b"bad", b"x" * (rss_opml.MAX_BYTES + 1)]:
        assert client.post("/api/rss/opml/preview", data=raw).status_code == 400
    fake = {"url":RSS_URL, "locations":[dict(folders=["bad\nfield"], title="x")]}
    assert client.post("/api/rss/opml/import", json=fake).status_code == 400
    assert client.get("/api/rss").json["feeds"] == []


@pytest.mark.parametrize("width", [375, 1180])
def test_opml_browser_select_retry_and_export(libraries, reader_browser, monkeypatch, width):
    _, use = libraries
    use("opml-browser")
    base, page = reader_browser
    calls = []
    def fetch(url):
        calls.append(url)
        if url == ATOM_URL and calls.count(url) == 1:
            raise rss.FeedUnavailable("订阅暂时不可用")
        return rss.parse(rss_document(1), url)
    monkeypatch.setattr(rss, "fetch", fetch)
    page.set_viewport_size(dict(width=width,height=770))
    page.goto(base + "/rss")
    page.get_by_role("link", name="迁移订阅").click()
    page.get_by_label("选择 OPML 文件").set_input_files(dict(name="source.opml", mimeType="text/xml", buffer=outline()))
    expect(page.locator("#count")).to_contain_text("重复 1 项，无效 1 项")
    assert not calls
    page.get_by_role("checkbox", name="甲刊", exact=True).uncheck()
    page.get_by_role("button", name="导入所选（1）").click()
    expect(page.locator("#count")).to_contain_text("失败 1 个")
    assert calls == [ATOM_URL]
    page.get_by_role("button", name="导入所选（1）").click()
    expect(page.locator("#count")).to_contain_text("完成 1 个，失败 0 个")
    with page.expect_download() as pending:
        page.get_by_role("link", name="导出我的 OPML").click()
    file = pending.value
    assert file.suggested_filename == "subscriptions.opml"
    entries = ElementTree.parse(file.path()).findall(".//outline[@xmlUrl]")
    assert [e.get("xmlUrl") for e in entries] == [ATOM_URL]
