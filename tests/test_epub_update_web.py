"""Exercise EPUB edition updates from the real Web export dialog in isolated Chrome."""
import hashlib
import json
from io import BytesIO
from pathlib import Path
from threading import Event
from urllib.parse import parse_qs, urlsplit
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from test_epub_import import illustrated_epub
from test_short_chapters_web import cache_key_of, write_book

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def book(tmp_path, monkeypatch, reader_browser):
    from server import novel_api, state

    base, page = reader_browser
    books = tmp_path / "books"
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
    state_file = write_book(books, "harbor", "港湾日志", [("北港", "潮水初涨。"), ("灯标", "红灯亮起。"), ("礁岸", "今日风平。")])
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.add_init_script("Object.defineProperty(window, 'showSaveFilePicker', {value:undefined})")
    page.set_default_timeout(6000)
    yield base, page, state_file
    assert not errors


def change_book(state_file):
    data = json.loads(state_file.read_text())
    north, light, _ = data["chapters"]
    new = {"name": "南湾", "url": "local:harbor?place=南湾#新增"}
    data["chapters"] = [light, new, north]
    data["completed"] = [chapter["url"] for chapter in data["chapters"]]
    data["book"]["author"] = "观测小组"
    (state_file.parent / (cache_key_of(new["url"]) + ".cache")).write_text("浪高一尺。")
    (state_file.parent / (cache_key_of(north["url"]) + ".cache")).write_text("潮水已退。")
    state_file.write_text(json.dumps(data))


def open_export(book, path, width=1280, native=False):
    base, page, _ = book
    if not native:
        page.add_init_script("Object.defineProperty(window, 'showOpenFilePicker', {value:undefined})")
    page.set_viewport_size({"width": width, "height": 785})
    page.goto(base + "/novel_detail?key=harbor")
    page.get_by_text("更多工具", exact=True).click()
    page.get_by_role("button", name="导出电子书").press("Enter")
    parent = page.get_by_role("dialog", name="导出电子书")
    parent.get_by_role("combobox").select_option("epub")
    parent.get_by_label("竖排阅读（从右向左翻页）").check()
    parent.get_by_role("button", name="生成预览").click()
    with page.expect_download() as event:
        parent.get_by_role("button", name="保存阅读版").click()
    event.value.save_as(path)
    parent.get_by_role("button", name="更新已有 EPUB").press("Enter")
    dialog = page.get_by_role("dialog", name="更新已有 EPUB")
    expect(dialog.get_by_role("button", name="选择已有 EPUB")).to_be_focused()
    expect(dialog.locator("[data-options]")).to_contain_text("竖排")
    return dialog


def choose(page, button, path):
    with page.expect_file_chooser() as chooser:
        button.press("Enter")
    chooser.value.set_files(path)


def download_copy(page, dialog, source, target):
    with page.expect_download() as done:
        choose(page, dialog.get_by_role("button", name="重选原件并下载更新副本"), source)
    assert done.value.suggested_filename != source.name
    done.value.save_as(target)
    expect(dialog.get_by_role("status")).to_contain_text("修订记录")


def test_two_updates_and_read_history(book, tmp_path):
    base, page, state_file = book
    first = tmp_path / "第一版.epub"
    dialog = open_export(book, first, width=320)
    requests = []
    page.on("request", lambda req: requests.append((req.url, req.headers["content-type"], req.post_data_buffer))
            if "/epub/update" in req.url else None)
    change_book(state_file)
    original_bytes = first.read_bytes()
    pick = dialog.get_by_role("button", name="选择已有 EPUB")
    choose(page, pick, first)
    expect(dialog.get_by_role("status")).to_contain_text("保存时需再选一次")
    for title, location in [("新增 1 章", "新目录第 2 章 · 南湾"), ("修订 1 章", "新目录第 3 章 · 北港"),
                            ("移除 1 章", "原目录第 3 章 · 礁岸")]:
        section = dialog.locator("details").filter(has=page.get_by_text(title, exact=True))
        expect(section).to_contain_text(location)
    expect(dialog).to_contain_text("章节顺序有调整 · 作品资料或导出设置有变更")
    expect(dialog).to_contain_text("原件已有 0 条修订记录")
    assert dialog.evaluate("d => d.scrollWidth <= d.clientWidth")
    expect(dialog.locator("[data-confirm]")).to_be_in_viewport(ratio=1)
    page.screenshot(path=tmp_path / "changes-320.png")
    second = tmp_path / "第二版.epub"
    download_copy(page, dialog, first, second)
    assert first.read_bytes() == original_bytes
    assert len(requests) == 2
    for url, mime, body in requests:
        options = parse_qs(urlsplit(url).query)
        assert options["clean"] == ["1"] and options["omit_promotions"] == ["0"] and options["vertical"] == ["1"]
        assert mime == "application/epub+zip" and body == original_bytes
    assert len(parse_qs(urlsplit(requests[1][0]).query)["revision"][0]) == 64
    choose(page, pick, second)
    expect(dialog.get_by_role("status")).to_have_text("没有需要更新的内容。")
    expect(dialog.locator("[data-confirm]")).to_be_disabled()
    next_row = json.loads(state_file.read_text())["chapters"][0]
    (state_file.parent / (cache_key_of(next_row["url"]) + ".cache")).write_text("改为白色信号灯。")
    choose(page, pick, second)
    expect(dialog).to_contain_text("原件已有 1 条修订记录")
    third = tmp_path / "第三版.epub"
    download_copy(page, dialog, second, third)
    # Follow both revision anchors in the actual downloaded XHTML with a browser.
    # The surviving chapters changed order. The removed chapter must not link to its old slot.
    with ZipFile(third) as archive:
        history = json.loads(archive.read("META-INF/webnovel-edition.json"))["history"]
        assert [change["parent_sha256"] for change in history] == [
            hashlib.sha256(path.read_bytes()).hexdigest() for path in (first, second)]
        members = {name: archive.read(name) for name in archive.namelist()
                   if name.startswith("EPUB/") and name.endswith((".xhtml", ".css"))}
    def serve_member(route):
        member = urlsplit(route.request.url).path.removeprefix("/test-book/")
        if member not in members:
            route.fulfill(status=404)
            return
        mime = "text/css" if member.endswith(".css") else "application/xhtml+xml"
        route.fulfill(content_type=mime, body=members[member])
    page.route("**/test-book/EPUB/**", serve_member)
    journal = base + "/test-book/EPUB/revisions.xhtml"
    for version, title, content in [(2, "当时目录第 1 章 · 灯标", "改为白色信号灯"),
                                    (1, "当时目录第 3 章 · 北港", "潮水已退")]:
        page.goto(journal + "#revision-" + str(version))
        expect(page.locator(":target")).to_contain_text(f"第 {version} 次更新")
        expect(page.get_by_role("link", name="原目录第 3 章 · 礁岸")).to_have_count(0)
        link = page.get_by_role("link", name=title)
        link.focus()
        link.press("Enter")
        expect(page.locator("body")).to_contain_text(content)
    # Re-import the downloaded artifact through the shelf and actually read its historical appendix.
    page.goto(base + "/library?tab=downloaded")
    page.locator("#local-book-file").set_input_files(third)
    page.get_by_role("link", name="打开作品", exact=True).click()
    page.locator("#chap-list a").filter(has_text="修订记录").click()
    expect(page.locator("#paper h1")).to_contain_text("修订记录")
    text = page.locator("#paper .body")
    for label in ["灯标", "新增", "南湾", "修订", "北港", "移除", "礁岸"]:
        expect(text).to_contain_text(label)


def test_original_and_book_conflicts(book, tmp_path):
    _, page, state_file = book
    original = tmp_path / "海图.epub"
    dialog = open_export(book, original)
    change_book(state_file)
    pick = dialog.get_by_role("button", name="选择已有 EPUB")
    valid = original.read_bytes()
    applied = []
    page.on("request", lambda req: applied.append(req.url) if urlsplit(req.url).path.endswith("/epub/update") else None)
    choose(page, pick, original)
    expect(dialog.locator("[data-confirm]")).to_be_enabled()
    original.write_bytes(valid[:-1] + bytes([valid[-1] ^ 1]))  # Identical length, different SHA.
    edited = original.read_bytes()
    choose(page, dialog.locator("[data-confirm]"), original)
    expect(dialog.get_by_role("status")).to_contain_text("原件与预览时的内容不同")
    assert not applied and original.read_bytes() == edited
    expect(dialog.locator("[data-confirm]")).to_be_disabled()
    original.write_bytes(valid)
    choose(page, pick, original)
    expect(dialog.locator("[data-confirm]")).to_be_enabled()
    row = json.loads(state_file.read_text())["chapters"][0]
    (state_file.parent / (cache_key_of(row["url"]) + ".cache")).write_text("停刊勘误。")
    choose(page, dialog.locator("[data-confirm]"), original)
    expect(dialog.get_by_role("status")).to_contain_text("409")
    expect(dialog.locator("[data-confirm]")).to_be_disabled()
    assert len(applied) == 1 and original.read_bytes() == valid
    dialog.press("Escape")
    expect(page.get_by_role("button", name="更新已有 EPUB")).to_be_focused()


def test_unrecognized_edited_and_oversize_can_retry(book, tmp_path):
    _, page, state_file = book
    original = tmp_path / "灯标.epub"
    dialog = open_export(book, original)
    change_book(state_file)
    pick = dialog.get_by_role("button", name="选择已有 EPUB")
    for name in ("第三方", "编辑过的章节"):
        target = tmp_path / (name + ".epub")
        if name == "第三方":
            target.write_bytes(illustrated_epub())
        else:
            with ZipFile(original) as old, ZipFile(target, "w") as out:
                for member in old.infolist():
                    body = old.read(member)
                    if member.filename.endswith("chapter-1.xhtml"):
                        body = body.replace("潮水初涨".encode(), "第三方勘误".encode())
                    out.writestr(member, body)
        digest = hashlib.sha256(target.read_bytes()).digest()
        choose(page, pick, target)
        expect(dialog.get_by_role("status")).to_contain_text("HTTP")
        expect(dialog.locator("[data-confirm]")).to_be_disabled()
        assert hashlib.sha256(target.read_bytes()).digest() == digest
    large = tmp_path / "超限.epub"
    with large.open("wb") as output:
        output.truncate((128 << 20) + 1)
    choose(page, pick, large)
    expect(dialog.get_by_role("status")).to_have_text("原件超过 128 MiB。")
    choose(page, pick, original)
    expect(dialog.locator("[data-confirm]")).to_be_enabled()


def test_live_handle_reread_and_copy(book, tmp_path):
    _, page, state_file = book
    original = tmp_path / "潮汐.epub"
    dialog = open_export(book, original, native=True)
    change_book(state_file)
    # Only replace the OS chooser. Chrome owns the file, reads, writes and download.
    page.evaluate("""async bytes => {
      const root = await navigator.storage.getDirectory();
      const handle = await root.getFileHandle('潮汐.epub', {create:true});
      window.editSource = async data => {
        const writer = await handle.createWritable(); await writer.write(new Uint8Array(data)); await writer.close();
      };
      await editSource(bytes);
      window.showOpenFilePicker = async () => {
        if (!navigator.userActivation.isActive) throw Error('missing file picker activation');
        return [handle];
      };
    }""", list(original.read_bytes()))
    pick = dialog.get_by_role("button", name="选择已有 EPUB")
    pick.press("Enter")
    go = dialog.get_by_role("button", name="确认并下载更新副本")
    expect(go).to_be_enabled()
    page.screenshot(path=tmp_path / "changes-1280.png")
    modified = bytearray(original.read_bytes())
    modified[0] ^= 1
    page.evaluate("bytes => editSource(bytes)", list(modified))
    go.press("Enter")
    expect(dialog.get_by_role("status")).to_contain_text("与预览时的内容不同")
    page.evaluate("bytes => editSource(bytes)", list(original.read_bytes()))
    pick.press("Enter")
    expect(go).to_be_enabled()
    with page.expect_download() as event:
        go.press("Enter")
    with ZipFile(BytesIO(event.value.path().read_bytes())) as result:
        assert result.testzip() is None

def test_previous_release_provable_prefix_only(book, tmp_path):
    _, page, state_file = book
    # Exercise the LAN-browser path without SubtleCrypto. This fixture was downloaded
    # from the normal /epub export at commit e3b9f8f2, before the edition manifest.
    page.add_init_script("Object.defineProperty(crypto, 'subtle', {value:undefined})")
    dialog = open_export(book, tmp_path / "当前版.epub")
    pick = dialog.get_by_role("button", name="选择已有 EPUB")
    legacy = Path(__file__).parent / "fixtures" / "epub" / "harbor-e3b9f8f2.epub"
    data = json.loads(state_file.read_text())
    new = {"name": "浮标", "url": "local:harbor/float"}
    data["chapters"].append(new)
    data["completed"].append(new["url"])
    (state_file.parent / (cache_key_of(new["url"]) + ".cache")).write_text("添置夜光浮标。")
    state_file.write_text(json.dumps(data))
    previews = []
    page.on("request", lambda req: previews.append(req.url) if "/epub/update/preview" in req.url else None)
    choose(page, pick, legacy)
    expect(dialog).to_contain_text("新目录第 4 章 · 浮标")
    download_copy(page, dialog, legacy, tmp_path / "接续版.epub")
    assert len(previews) == 2
    first = data["chapters"][0]
    (state_file.parent / (cache_key_of(first["url"]) + ".cache")).write_text("原有首章已重写。")
    choose(page, pick, legacy)
    expect(dialog.get_by_role("status")).to_contain_text("409")
    expect(dialog.locator("[data-confirm]")).to_be_disabled()

def test_cancel_pending_update_and_reopen(book, tmp_path, monkeypatch):
    from app import app

    _, page, state_file = book
    source = tmp_path / "候潮.epub"
    dialog = open_export(book, source)
    change_book(state_file)
    pick = dialog.get_by_role("button", name="选择已有 EPUB")
    choose(page, pick, source)
    expect(dialog.locator("[data-confirm]")).to_be_enabled()
    initial = source.read_bytes()
    entered, release, finished = Event(), Event(), Event()
    endpoint = "novel.api_apply_epub_update"
    original = app.view_functions[endpoint]

    def delayed(**kwargs):
        # Delay delivery of an actual completed edition. Chrome can cancel the upload
        # socket when the dialog closes, so consume the body before parking the response.
        response = original(**kwargs)
        entered.set()
        try:
            assert release.wait(10)
            return response
        finally:
            finished.set()

    monkeypatch.setitem(app.view_functions, endpoint, delayed)
    page.expose_function("updateEntered", entered.is_set)
    downloads = []
    page.on("download", lambda item: downloads.append(item.suggested_filename))
    try:
        choose(page, dialog.locator("[data-confirm]"), source)
        # Keep Playwright dispatching the routed upload while waiting for the
        # server thread. The exposed Python callback returns a JavaScript Promise.
        assert page.evaluate("""async () => {
            const until = performance.now() + 8000;
            while (performance.now() < until) {
                if (await window.updateEntered()) return true;
                await new Promise(resolve => setTimeout(resolve, 25));
            }
            return false;
        }"""), "更新端点应已经读完原件并生成副本"
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        page.get_by_role("button", name="更新已有 EPUB").press("Enter")
        expect(pick).to_be_focused()
        expect(dialog.locator("[data-confirm]")).to_be_disabled()
    finally:
        release.set()
    assert finished.wait(3)
    choose(page, pick, source)
    expect(dialog.locator("[data-confirm]")).to_be_enabled()
    assert not downloads and source.read_bytes() == initial

def test_same_title_chapters_swap_without_content_changes(book, tmp_path):
    _, page, state_file = book
    data = json.loads(state_file.read_text())
    north, light, shore = data["chapters"]
    north["name"] = light["name"] = "值班"
    state_file.write_text(json.dumps(data))
    source = tmp_path / "航次.epub"
    dialog = open_export(book, source)
    data["chapters"] = [light, north, shore]
    state_file.write_text(json.dumps(data))
    choose(page, dialog.get_by_role("button", name="选择已有 EPUB"), source)
    expect(dialog).to_contain_text("章节顺序有调整 · 作品资料及导出设置一致")
    for group in ["新增", "修订", "移除"]:
        expect(dialog).to_contain_text(group + " 0 章")
    updated = tmp_path / "换序.epub"
    download_copy(page, dialog, source, updated)
    with ZipFile(updated) as archive:
        package = ElementTree.fromstring(archive.read("EPUB/package.opf"))
        manifest = {item.get("id"): item.get("href") for item in package.findall("{*}manifest/{*}item")}
        spine = [manifest[item.get("idref")] for item in package.findall("{*}spine/{*}itemref")]
        assert "红灯亮起。" in archive.read("EPUB/" + spine[0]).decode()
        assert "潮水初涨。" in archive.read("EPUB/" + spine[1]).decode()
    dialog.get_by_role("button", name="返回导出").click()
    parent = page.get_by_role("dialog", name="导出电子书")
    parent.get_by_label("竖排阅读（从右向左翻页）").uncheck()
    parent.get_by_role("button", name="更新已有 EPUB").click()
    choose(page, dialog.get_by_role("button", name="选择已有 EPUB"), updated)
    expect(dialog).to_contain_text("章节顺序一致 · 作品资料或导出设置有变更")
    expect(dialog).to_contain_text("修订 0 章")
    expect(dialog.locator("[data-confirm]")).to_be_enabled()
