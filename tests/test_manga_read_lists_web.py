"""Real Chrome, uploaded CBL bytes and two imported image archives."""
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree as ET

from PIL import Image
from playwright.sync_api import expect

from test_manga_read_lists import cbl, comic


def test_cbl_across_editions(isolated_comic_library, reader_browser, monkeypatch, tmp_path):
    from server import state
    client, folder = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(folder))
    base, page = reader_browser
    page.set_viewport_size({"width":360, "height":800})
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    # The optional acceptance input is the unmodified community CBL. The checked-in
    # regression also runs offline with an independent three-issue ComicRack list.
    source = os.environ.get("WR_TEST_CBL_FILE")
    raw = Path(source).read_bytes() if source else cbl("岸线交接", *[
        {"Series":s,"Number":n,"Volume":"2020","Year":"2022"}
        for s, n in [("沿岸测量","28"),("潮汐日志","1"),("沿岸测量","31")]])
    sample = tmp_path / "阅读次序.cbl"
    sample.write_bytes(raw)
    refs = ET.fromstring(raw).findall("./Books/Book")
    colors = [(25,130,117),(195,83,26)]
    ids = []
    page.goto(base+"/library?tab=downloaded")
    for num in range(2):
        archive = comic(refs[num].attrib, "测绘样本" + str(num+1), colors[num])
        file = tmp_path / f"样本{num+1}.cbz"
        file.write_bytes(archive)
        with page.expect_response(lambda res: "/api/manga/import?" in res.url and res.status == 201):
            page.locator("#local-book-file").set_input_files(file)
        ids.append(sha256(archive).hexdigest())
    page.get_by_role("link",name="收藏",exact=True).click()
    page.get_by_role("link",name="阅读清单",exact=True).click()
    page.get_by_label("CBL 文件").set_input_files(sample)
    page.get_by_role("button",name="导入清单").click()
    rows = page.locator("#entries li")
    expect(rows).to_have_count(len(refs))
    expect(page.locator("#summary")).to_contain_text(f"缺册 {len(refs)-2}")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    rid = parse_qs(urlsplit(page.url).query)["id"][0]
    route = "/api/read-lists/"+rid
    initial = client.get(route).json["list"]
    assert [e["book"]["target"]["comic_id"] for e in initial["entries"][:2]] == ids

    def verify_image(n):
        page.wait_for_function("() => document.querySelector('#stage img')?.naturalWidth === 48")
        url = page.locator("#stage img").first.evaluate("node => node.currentSrc")
        assert "/"+ids[n]+"/chapter/" in url
        pixel = Image.open(BytesIO(page.request.get(url).body())).convert("RGB").getpixel((0,0))
        assert pixel == colors[n]

    def toc():
        if page.locator(".toc-btn").evaluate("b => !!b.closest('.hidden')"):
            page.mouse.click(180,400)
        page.locator(".toc-btn").click()

    with page.expect_response(lambda res: res.url.endswith("/position") and res.ok):
        rows.nth(0).get_by_role("link").click()
    verify_image(0)
    toc()
    with page.expect_response(lambda res: res.url.endswith("/position") and res.ok):
        page.get_by_role("button",name="清单下一册").click()
    verify_image(1)
    toc()
    page.get_by_role("button",name="清单下一册").click()
    expect(page.locator("#list-status")).to_contain_text("缺册")
    page.get_by_role("navigation",name="阅读清单").get_by_role("link",name="返回阅读清单").click()
    expect(rows.nth(1)).to_contain_text("上次读到")
    page.get_by_role("button",name="编辑清单").press("Enter")
    rows.nth(1).get_by_role("button",name="上移").press("Enter")
    page.get_by_role("button",name="保存清单").press("Enter")
    expect(page.locator("#notice")).to_have_text("清单已保存。")
    page.reload()
    expect(rows.nth(0)).to_contain_text("上次读到")
    again = client.get(route).json["list"]
    assert [r["id"] for r in again["entries"][:2]] == [r["id"] for r in initial["entries"][1::-1]]
    assert again["position"] == again["entries"][0]["id"]
    page.get_by_role("link",name="← 阅读清单").click()
    page.get_by_label("CBL 文件").set_input_files(sample)
    page.get_by_role("button",name="导入清单").click()
    expect(page.locator("#notice")).to_contain_text("这份清单已导入")
    assert parse_qs(urlsplit(page.url).query)["id"] == [rid]
    screenshots = os.environ.get("WR_TEST_CBL_SCREENSHOTS")
    if screenshots:
        page.screenshot(path=Path(screenshots)/"saved-360.png", full_page=True)
        page.set_viewport_size({"width":1180,"height":780})
        page.screenshot(path=Path(screenshots)/"saved-1180.png", full_page=True)
    page.get_by_role("link",name="继续上次卷册").click()
    verify_image(1)
    assert not errors


def test_choose_an_edition_and_keep_draft_on_conflict(isolated_comic_library, reader_browser, monkeypatch):
    from server import state
    client, folder = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(folder))
    base, page = reader_browser
    spec = {"Series":"潮汐", "Number":"1", "Volume":"2020"}
    second = None
    for color, filename in [((15,45,65),"第一版.cbz"), ((69,22,16),"修订版.cbz")]:
        data = comic(spec,"潮汐",color)
        second = client.post("/api/manga/import",query_string={"filename":filename},data=data).json["key"]
    doc = client.post("/api/read-lists/import",data=cbl("版本核对",spec)).json["list"]
    route = "/api/read-lists/"+doc["id"]
    page.goto(base+"/read-lists?id="+doc["id"])
    row = page.locator("#entries li")
    expect(row).to_contain_text("同名歧义")
    expect(row.get_by_role("link")).to_have_count(0)
    page.get_by_role("button",name="编辑清单").click()
    row.get_by_role("button",name="选择版本").click()
    pick = page.locator("#books li").filter(has_text="修订版.cbz")
    pick.get_by_role("button",name="选用此版本").press("Enter")
    expect(row).to_contain_text("修订版.cbz")
    # A sibling saves first. Chrome must retain the local choice as an unsaved draft.
    assert client.put(route,json=dict(revision=doc["revision"],name="并发更新",
                      entries=[{"id":doc["entries"][0]["id"]}])).status_code == 200
    page.get_by_role("button",name="保存清单").click()
    expect(page.locator("#notice")).to_contain_text("清单已改变")
    expect(row).to_contain_text("修订版.cbz")
    page.get_by_role("button",name="放弃更改并重新读取").click()
    expect(row).to_contain_text("同名歧义")
    page.get_by_role("button",name="编辑清单").click()
    row.get_by_role("button",name="选择版本").click()
    pick.get_by_role("button",name="选用此版本").click()
    page.get_by_role("button",name="保存清单").click()
    expect(page.locator("#notice")).to_have_text("清单已保存。")
    assert client.get(route).json["list"]["entries"][0]["target"]["comic_id"] == second


def test_build_list_from_a_downloaded_series(isolated_comic_library, reader_browser, monkeypatch):
    import json
    from unittest.mock import Mock
    from engine.komga_client import KomgaClient
    from server import manga_api, state

    _, folder = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(folder))
    # The local reader checks the transport processing version. Constructing its
    # adapter is legitimate here; any actual Komga request would be a regression.
    monkeypatch.setattr(manga_api, "_manga_read_adapter", state._manga_read_adapter)
    upstream = Mock(side_effect=AssertionError("local reading contacted Komga"))
    monkeypatch.setattr(KomgaClient, "_request", upstream)
    cid = 'a'*32 + '~harbor'
    work = folder / 'downloads' / 'komga' / cid
    chapter = work / 'book-002'
    chapter.mkdir(parents=True)
    Image.new("RGB",(36,60),"purple").save(chapter/"0000.png")
    (work/"_info.json").write_text(json.dumps({"title":"港口图册","chapters":[
        {"id":"book-001","name":"卷一","number":"1","download_page_count":2},
        {"id":"book-002","name":"卷二","number":"2","download_page_count":1}]}))
    base, page = reader_browser
    page.goto(base+"/library?tab=favorites")
    page.get_by_role("link",name="阅读清单",exact=True).click()
    page.get_by_label("清单名称").fill("现场卷册")
    page.get_by_role("button",name="新建清单").click()
    page.get_by_role("button",name="添加卷册").click()
    page.get_by_role("searchbox").fill("港口图册")
    page.get_by_role("button",name="查找",exact=True).click()
    expect(page.locator("#books li")).to_have_count(1)
    page.get_by_role("button",name="选用此版本").click()
    page.get_by_role("button",name="保存清单").click()
    expect(page.locator("#notice")).to_have_text("清单已保存。")
    with page.expect_response(lambda res: res.url.endswith("/position") and res.ok):
        page.locator("#entries a").click()
    assert parse_qs(urlsplit(page.url).query)["chapter_id"] == ["book-002"]
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth === 36")
    upstream.assert_not_called()
