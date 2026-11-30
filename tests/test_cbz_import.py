"""Offline import exercises the shelf, reader, history and original-file contracts."""
from io import BytesIO
from zipfile import ZipFile
import json

from PIL import Image
import pytest

from engine.manga.local_cbz import prepare_archive


def png(color):
    stream = BytesIO()
    Image.new("RGB", (16, 24), color).save(stream, format="PNG")
    return stream.getvalue()


def archive(entries):
    stream = BytesIO()
    with ZipFile(stream, "w") as book:
        for name, value in entries:
            book.writestr(name, value)
    return stream.getvalue()


@pytest.fixture
def environment(tmp_path, monkeypatch):
    from app import app
    from server import manga_api as api, state
    from engine.manga import download_manager as dm
    for module in (api, state):
        for name, path in dict(MANGA_DIR=tmp_path, MANGA_DOWNLOADS_DIR=tmp_path / "downloads",
                               MANGA_CACHE_DIR=tmp_path / "cache", MANGA_LIBRARY_FILE=tmp_path / "library.json",
                               MANGA_FAV_FILE=tmp_path / "favorites.json", MANGA_HISTORY_FILE=tmp_path / "history.json").items():
            if hasattr(module, name):
                monkeypatch.setattr(module, name, str(path))
    manager = dm.DownloadManager()
    manager._library_file = str(tmp_path / "library.json")
    monkeypatch.setattr(api, "_manga_dl", manager)
    monkeypatch.setattr(dm, "library_change_hook", None)
    def offline(*args, **kwargs):
        pytest.fail("imported comic contacted a source adapter")
    for name in ("_manga_adapter", "_manga_read_adapter"):
        monkeypatch.setattr(api, name, offline)
    return app.test_client(), tmp_path


def test_offline_comic_lifecycle(environment):
    client, root = environment
    a, b, c = (png(color) for color in ("red", "lime", "blue"))
    xml = '<ComicInfo><Title>合订本</Title><Writer>甲</Writer><Manga>YesAndRightToLeft</Manga><Pages><Page Image="1" Type="FrontCover" DoublePage="true"/></Pages></ComicInfo>'
    raw = archive([("第10话/page2.png", c), ("第2话/page10.png", b), ("第2话/page2.png", a),
                   ("ComicInfo.xml", xml), ("__MACOSX/._page1.png", b"ignore")])
    def upload(name):
        return client.post("/api/manga/import", query_string={"filename": name}, data=raw)
    imported = upload("book.cbz")
    assert imported.status_code == 201, imported.data
    key = imported.json["key"]
    path = "/api/manga/local_cbz/" + key
    detail = client.get(path).get_json()
    assert detail["title"] == "合订本" and detail["author"] == "甲"
    assert [row["name"] for row in detail["chapters"]] == ["第2话", "第10话"]
    ch1, ch2 = [r["id"] for r in detail["chapters"]]
    assert set(detail["downloaded"]) == {ch1, ch2}
    assert client.get(detail["cover_view"]).data == b
    def pages(chapter):
        return client.get(path + "/chapter/" + chapter + "/urls").get_json()
    p = pages(ch1)
    assert (p["count"], p["page_direction"], p["double_pages"]) == (2, "rtl", [1])
    assert [client.get(i["url"]).data for i in p["images"]] == [a, b]
    assert client.get(pages(ch2)["images"][0]["url"]).data == c
    assert client.post("/api/manga/history", json={"source": "local_cbz", "comic_id": key, "chapter_id": ch1,
                       "idx": 0, "pos": "2", "title": "合订本", "chapter_label": "第2话"}).status_code == 200
    assert client.delete("/api/manga/favorites/local_cbz/" + key).status_code == 200
    (root / "downloads" / "local_cbz" / key / ch1 / "0001.png").unlink()
    assert client.get(path + "/chapter/" + ch1 + "/urls").status_code == 404
    (root / "downloads" / "local_cbz" / key / "_info.json").write_text("{damaged")
    assert upload("renamed.cbz").status_code == 200
    assert client.get(p["images"][1]["url"]).data == b
    assert json.loads((root / "favorites.json").read_text()) == {}
    assert len(json.loads((root / "library.json").read_text())) == 1
    assert json.loads((root / "history.json").read_text())["local_cbz:" + key]["chapter_id"] == ch1
    assert client.get(path + "/original").data == raw
    different = client.post("/api/manga/import?filename=book.cbz", data=archive([("1.png", c)]))
    assert different.status_code == 201 and different.json["key"] != key
    (root / "downloads" / "local_cbz" / key / "original.cbz").write_bytes(b"changed")
    assert client.get(path + "/original").status_code == 409


@pytest.mark.parametrize("entries", [[("only.txt", b"hello")], [("page1.png", png("white")), ("page2.png", b"bad")],
                                     [("../page.png", png("white"))], [("ComicInfo.xml", "<bad>"), ("p.png", png("blue"))]])
def test_invalid_archive_never_creates_a_library_entry(tmp_path, entries):
    with pytest.raises(ValueError), prepare_archive(tmp_path / "downloads", "book.cbz", BytesIO(archive(entries))):
        pytest.fail("invalid CBZ accepted")
    assert list((tmp_path / "downloads").iterdir()) == []
    assert not list(tmp_path.glob(".cbz-*"))


def test_unnumbered_folder_labels_keep_natural_order_in_detail_and_history(environment):
    from server.state import _manga_cached_chapters
    client, _ = environment
    data = png("white")
    folders = ["合订本/第1卷", "Part10", "Part2"]
    raw = archive([(folder + "/1.png", data) for folder in folders])
    cid = client.post("/api/manga/import?filename=collected.cbz", data=raw).json["key"]
    detail = client.get("/api/manga/local_cbz/" + cid).json
    expected = ["合订本/第1卷", "Part2", "Part10"]
    assert [c["name"] for c in detail["volumes"] + detail["chapters"]] == expected
    assert [c["name"] for c in _manga_cached_chapters("local_cbz", cid)] == expected


def test_named_pages_open_correct_chapter_in_old_and_new_archive(environment, reader_browser):
    from playwright.sync_api import expect
    client, root = environment
    base, page = reader_browser
    xml = ('<ComicInfo><Manga>YesAndRightToLeft</Manga><Pages>'
           '<Page Image="1" Bookmark="跨页转场" DoublePage="true"/>'
           '<Page Image="2" Bookmark="后记"/></Pages></ComicInfo>')
    raw = archive([("第10话/1.png", png("blue")), ("第2话/10.png", png("lime")),
                   ("第2话/2.png", png("red")), ("ComicInfo.xml", xml)])
    cid = client.post("/api/manga/import?filename=marks.cbz", data=raw).json["key"]
    api = "/api/manga/local_cbz/" + cid
    one, two = (ch["id"] for ch in client.get(api).json["chapters"])
    path = api + "/bookmarks"
    marks = client.get(path).json
    assert not marks["items"]
    assert [(m["name"], m["chapter_id"], m["page"]) for m in marks["embedded"]] == [
        ("跨页转场", one, 2), ("后记", two, 1)]
    info = root / "downloads" / "local_cbz" / cid / "_info.json"
    old = json.loads(info.read_text())
    del old["embedded_bookmarks"]
    info.write_text(json.dumps(old))
    assert client.get(path).json == marks
    page.add_init_script("""localStorage.setItem('manga_reader_settings', '{"mode":"double"}')""")
    page.goto(base + f"/manga_reader?source=local_cbz&cid={cid}&catalog=local&ch=0&chapter_id={one}&pg=1")
    page.wait_for_function("() => document.querySelector('#stage img')?.naturalWidth > 0")
    def open_marks():
        if page.locator(".toc-btn").evaluate("b => !!b.closest('.hidden')"):
            page.mouse.click(590, 385)
        page.locator(".toc-btn").click()
        page.locator("#open-page-marks").click()
    open_marks()
    panel = page.locator("#manga-page-marks")
    for name, target, number in (("跨页转场", one, 2), ("后记", two, 1)):
        row = panel.locator("li").filter(has_text=name)
        expect(row.get_by_text("移除")).to_have_count(0)
        row.get_by_text("从这里阅读").click()
        expect(panel).not_to_be_visible()
        page.wait_for_function("target => [...document.querySelectorAll('#stage img')].some(i => i.src.includes(target) && i.naturalWidth > 0)",
                               arg=f"/{target}/img/{number-1}")
        assert f"chapter_id={target}" in page.url
        if name == "跨页转场":
            open_marks()
    assert not client.get(path).json["items"]


def test_browser_shelves_reopen_imported_manga_offline(environment, reader_browser, monkeypatch):
    from server import state
    client, root = environment
    monkeypatch.setattr(state, "DATA_DIR", str(root))
    raw = archive([("第一话/1.png", png("red"))])
    comic = client.post("/api/manga/import?filename=小街.cbz", data=raw).json["key"]
    base, page = reader_browser
    page.goto(base + "/manga_detail?catalog=local&source=local_cbz&id=" + comic)
    page.get_by_role("link", name="书架分组").click()
    page.get_by_role("button", name="稍后读，加入").click()
    page.get_by_role("button", name="稍后读，已加入").wait_for()
    page.goto(base + "/shelves?group=later")
    page.get_by_role("link", name="小街").click()
    page.wait_for_url("**/manga_detail?*")
    assert "catalog=local" in page.url and comic in page.url
    chapter, = client.get("/api/manga/local_cbz/" + comic).json["chapters"]
    page.locator("#chapters .chap-item").filter(has_text=chapter["name"]).wait_for()
    page.get_by_role("link", name="书架分组").click()
    page.get_by_role("button", name="稍后读，已加入").click()
    page.get_by_role("button", name="稍后读，加入").wait_for()
    assert client.get("/api/shelves/later").json["total"] == 0
    assert client.get("/api/manga/local_cbz/" + comic).json["downloaded"]


def test_browser_inspect_duplicate_cover_and_return(environment, reader_browser):
    client, root = environment
    image = png("red")
    raw = archive([("01/1.png", image), ("01/2.png", png("blue")), ("02/1.png", image)])
    key = client.post("/api/manga/import?filename=扉页.cbz", data=raw).json["key"]
    manifest = root / "downloads" / "local_cbz" / key / "_info.json"
    book = json.loads(manifest.read_text())
    for chapter in book["chapters"]:
        chapter["name"] = "第41話"
    manifest.write_text(json.dumps(book))
    history = root / "history.json"
    saved = client.post("/api/manga/history", json={
        "source":"local_cbz", "comic_id":key, "chapter_id":book["chapters"][0]["id"],
        "idx":0, "pos":"2", "title":"扉页", "chapter_label":"第41話"})
    assert saved.status_code == 200
    before = history.read_bytes()
    base, page = reader_browser
    page.set_viewport_size(dict(width=390,height=760))
    page.goto(base + "/manga_detail?catalog=local&source=local_cbz&id=" + key)
    page.get_by_role("button", name="更多操作").click()
    page.get_by_role("button", name="核对本地重复页").click()
    dialog = page.get_by_role("dialog", name="核对本地重复页")
    dialog.get_by_text("共 3 页，发现 1 组内容相同的图片。").wait_for()
    for chapter in book["chapters"]:
        button = dialog.get_by_role("button", name=f"第41話 · 第 1 页（章节 ID {chapter['id']}）")
        button.click()
        assert button.get_attribute("aria-pressed") == "true"
        assert chapter["id"] in dialog.locator("img").get_attribute("src")
    page.wait_for_function("document.querySelector('.duplicates-results img')?.naturalWidth > 0")
    dialog.get_by_role("button",name="重新核对").click()
    dialog.get_by_text("共 3 页，发现 1 组内容相同的图片。").wait_for()
    dialog.get_by_role("button",name="关闭").click()
    assert not dialog.is_visible()
    assert history.read_bytes() == before
    assert client.get("/api/manga/local_cbz/" + key).json["title"] == "扉页"


def test_full_panorama_contains_both_edges_and_returns_to_cover(environment, reader_browser):
    from PIL import Image, ImageDraw
    from playwright.sync_api import expect
    client, _ = environment
    base, page = reader_browser
    original = Image.new('RGB', (400, 90), 'lime')
    draw = ImageDraw.Draw(original)
    draw.rectangle((0, 0, 79, 89), fill='red')
    draw.rectangle((320, 0, 399, 89), fill='blue')
    data = BytesIO()
    original.save(data, format='PNG')
    cid = client.post('/api/manga/import?filename=panorama.cbz', data=archive([('cover.png',data.getvalue())])).json['key']
    page.goto(base + '/manga_detail?source=local_cbz&catalog=local&id=' + cid)
    button = page.get_by_role('button',name='查看完整封面')
    for width, height in [(390, 800), (980, 460)]:
        page.set_viewport_size(dict(width=width, height=height))
        button.focus()
        page.keyboard.press('Enter')
        dialog = page.get_by_role('dialog',name='完整封面')
        preview = dialog.get_by_role('img',name='完整封面')
        preview.evaluate('img => img.decode()')
        with Image.open(BytesIO(preview.screenshot())) as rendered:
            left = rendered.getpixel((rendered.width // 10, rendered.height // 2))
            right = rendered.getpixel((rendered.width * 9 // 10, rendered.height // 2))
            assert left[:3] == (255,0,0) and right[:3] == (0,0,255)
        if width < height:
            page.keyboard.press('Escape')
        else:
            dialog.get_by_role('button',name='关闭完整封面').click()
        expect(button).to_be_focused()
        expect(dialog).to_have_count(0)


def test_paused_comic_can_reread_local_chapter_without_rejoining_current(environment, reader_browser, monkeypatch):
    from playwright.sync_api import expect
    from server import state

    client, root = environment
    monkeypatch.setattr(state, "DATA_DIR", str(root))
    raw = archive([(f"第{i}话/1.png", png(c)) for i,c in enumerate(("red","green","blue"),1)])
    key = client.post("/api/manga/import?filename=海峡.cbz",data=raw).json["key"]
    path = "/api/manga/local_cbz/" + key
    chapters = client.get(path).json["chapters"]
    for index in (0,2):
        client.post("/api/manga/history",json=dict(source="local_cbz",comic_id=key,
            title="海峡",chapter_id=chapters[index]["id"],idx=index,pos="1"))
    base, page = reader_browser
    page.goto(base + "/manga_detail?catalog=local&source=local_cbz&id=" + key)
    page.get_by_role("link",name="阅读状态").click()
    page.get_by_role("button",name="暂停",exact=True).click()
    expect(page.get_by_role("status")).to_have_text("当前状态 · 暂停")
    page.goto(base + "/reading-status?status=paused")
    page.get_by_role("link",name="海峡").click()
    page.locator("#chapters .chap-item").filter(has_text=chapters[0]["name"]).click()
    page.wait_for_function("key => [...document.querySelectorAll('#stage img')].some(i => i.src.includes(key) && i.naturalWidth)",arg=chapters[0]["id"])
    page.goto(base + "/reading-status?status=paused")
    expect(page.get_by_role("link",name="海峡")).to_be_visible()
    rec = client.get("/api/manga/history",query_string=dict(source="local_cbz",comic_id=key)).json["history"][0]
    assert rec["chapter_id"] == chapters[0]["id"]
    assert set(rec["read_chapter_ids"]) == {chapters[i]["id"] for i in (0,2)}
    assert client.get(path+"/original").data == raw
