"""Exercise the shelf entry and a later manual edit in another reader window."""
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from playwright.sync_api import expect

from test_book_transfer import libraries as libraries
from test_bulk_metadata import mixed as mixed, originals
from test_manga_personal_metadata_web import open_editor, submit


def test_three_versions_and_individual_field_undo(reader_browser, mixed, tmp_path):
    client, root, keys, comic, ids = mixed
    before = originals(root)
    for key, label in zip(keys, ("初版", "增订版", "影印版")):
        assert client.post("/api/edition-links", json=dict(action="label",revision="0",label=label,
                           work=dict(kind="novel",key=key,title="潮汐"))).status_code == 200
    base, page = reader_browser
    page.set_viewport_size({"width":390,"height":820})
    page.goto(base + "/library?tab=downloaded")
    page.get_by_role("link", name="批量改书目").click()
    for key in [keys[0],keys[1],comic]:
        page.locator("#editions label").filter(has_text=key).get_by_role("checkbox").check()
    for k,v in {"author":"林岚","series":"海港观测","description":"新编说明"}.items():
        page.locator("#use-"+k).check()
        page.locator("#"+k).fill(v)
    page.get_by_role("button",name="预览改动").click()
    expect(page.locator("#scope")).to_contain_text("3 个版本的 8 个字段")
    rows = page.locator("#rows article")
    expect(rows).to_have_count(3)
    expect(rows.filter(has_text=keys[0])).to_contain_text("初版")
    expect(rows.filter(has_text=keys[1])).to_contain_text("增订版")
    expect(rows.filter(has_text="影印版")).to_have_count(0)
    expect(rows.filter(has_text=comic)).to_contain_text("此类型不支持个人作者")
    expect(rows.filter(has_text=comic)).to_contain_text("沿岸旧集 → 海港观测")
    assert originals(root) == before
    page.locator("#review").screenshot(path=tmp_path/"preview.png")
    page.get_by_role("button",name="执行批次").click()
    expect(page.get_by_role("status")).to_have_text("批次已执行")
    batch = page.locator("#history").input_value()
    assert all(client.get("/api/books/"+key).json["author"] == "林岚" for key in keys[:2])
    assert not (root/"books"/keys[2]/"_metadata.json").exists()
    edition = "/api/manga/local_cbz/"+comic
    assert client.get(edition+"?catalog=local").json["series"] == "海港观测"
    exported = client.get(edition+"/metadata-cbz")
    assert exported.status_code == 200
    with ZipFile(BytesIO(exported.data)) as archive:
        assert ElementTree.fromstring(archive.read("ComicInfo.xml")).findtext("Series") == "海港观测"
    exported.close()
    second = page.context.browser.new_page()
    second.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
    try:
        second.goto(base + "/manga_detail?source=local_cbz&catalog=local&id="+comic)
        editor = open_editor(second)
        editor.get_by_label("简介").fill("个人后来补充")
        submit(editor,second,edition+"/personal-metadata")
    finally:
        second.close()
    page.reload()
    page.locator("#history").select_option(batch)
    page.get_by_role("button",name="打开记录").click()
    rows.filter(has_text=keys[0]).get_by_label("撤销作者").check()
    rows.filter(has_text=comic).get_by_label("撤销简介").check()
    rows.filter(has_text=comic).get_by_label("撤销系列").check()
    page.get_by_role("button",name="撤销所选字段").click()
    expect(page.get_by_role("status")).to_have_text("已核对所选字段")
    expect(rows.filter(has_text=comic)).to_contain_text("已保留后续编辑")
    expect(page.locator("#scope")).to_contain_text("5 个字段")
    assert client.get("/api/books/"+keys[0]).json["author"] != "林岚"
    assert client.get("/api/books/"+keys[1]).json["author"] == "林岚"
    personal = client.get(edition+"/personal-metadata").json
    assert personal["description"] == "个人后来补充" and not personal.get("series")
    assert originals(root) == before
    assert not (root/"books"/keys[2]/"_metadata.json").exists()
    page.locator("#review").screenshot(path=tmp_path/"undo.png")




def test_reopen_interrupted_batch_from_shelf(reader_browser, mixed, monkeypatch):
    from server import catalog_match
    client, root, keys, _, _ = mixed
    base, page = reader_browser
    before = originals(root)
    page.goto(base+"/library")
    page.get_by_role("link", name="批量改书目").click()
    for key in keys[:2]:
        page.locator("#editions label").filter(has_text=key).get_by_role("checkbox").check()
    page.locator("#use-author").check()
    page.locator("#author").fill("新署名")
    page.get_by_role("button",name="预览改动").click()
    write = catalog_match.Edition.write
    def fail_after_first(book, record):
        write(book,record)
        raise OSError("interrupted after the first metadata write")
    monkeypatch.setattr(catalog_match.Edition, "write", fail_after_first)
    page.get_by_role("button",name="执行批次").click()
    expect(page.get_by_role("status")).to_contain_text("中断")
    expect(page.locator("#rows input")).to_have_count(1)
    monkeypatch.setattr(catalog_match.Edition, "write", write)
    page.reload()
    page.get_by_role("button",name="打开记录").click()
    page.get_by_role("button",name="继续未完成批次").click()
    expect(page.get_by_role("status")).to_have_text("批次已执行")
    assert [client.get("/api/books/"+key).json["author"] for key in keys[:2]] == ["新署名"]*2
    assert not (root/"books"/keys[2]/"_metadata.json").exists()
    assert originals(root) == before
