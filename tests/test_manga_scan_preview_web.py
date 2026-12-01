"""Real Chrome and a temporary, genuinely imported scan archive."""
import json
import threading
from io import BytesIO
from zipfile import ZipFile

import pytest

from test_manga_scan_enhancement import ENDPOINT, encoded, scan_sheet
from test_manga_reader_magnifier import settings

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def scans(isolated_comic_library, reader_browser):
    client, root = isolated_comic_library
    base, page = reader_browser
    photos = [encoded(scan_sheet(i)) for i in (1, 2, 3)]
    file = BytesIO()
    with ZipFile(file, "w") as archive:
        for i, photo in enumerate(photos):
            archive.writestr(f"扫描样张/{i + 1}.png", photo)
    original = file.getvalue()
    imported = client.post("/api/manga/import?filename=印刷样张.cbz", data=original)
    assert imported.status_code == 201
    book = imported.json["key"]
    url = "/api/manga/local_cbz/" + book
    chapter = client.get(url).json["chapters"][0]["id"]
    art = url + "/chapter/" + chapter + "/img/"
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    yield page, base, book, art, photos
    assert not errors
    # Re-open both the retained archive and each original through production media routes.
    assert client.get(url + "/original").data == original
    for i, photo in enumerate(photos):
        assert client.get(art + str(i) + "?catalog=local").data == photo
    assert (root / "downloads" / "local_cbz" / book / "original.cbz").read_bytes() == original


def open_scan(scans, width, mode):
    page, base, book, *_ = scans
    page.set_viewport_size({"width":width, "height":720})
    page.add_init_script(f"localStorage.manga_reader_settings ??= JSON.stringify({{mode:'{mode}',prefetchPages:0}})")
    page.goto(base + "/manga_detail?source=local_cbz&id=" + book + "&catalog=local")
    page.get_by_text("从头开始", exact=True).click()
    expect(page).to_have_title("印刷样张 · 漫画阅读")
    page.locator("#manga-page-0").evaluate("i => i.decode()")
    settings(page)
    page.get_by_role("button", name="图像显示").click()
    page.get_by_role("button", name="扫描页增强").click()
    return page.get_by_role("dialog", name="扫描页增强")


def pixels(img):
    return img.evaluate("""async img => {
      await img.decode();
      const c = document.createElement('canvas'); c.width=256; c.height=320;
      const ctx = c.getContext('2d'); ctx.drawImage(img,0,0);
      return Array.from(ctx.getImageData(100,100,2,1).data).filter((_,i) => i % 4 === 0);
    }""")


def test_narrow_read_compare_apply_restore(scans, tmp_path):
    page = scans[0]
    errors = []
    page.on("console", lambda msg: errors.append(msg.text) if msg.type in ("error", "warning") else None)
    touch = page.context.new_cdp_session(page)
    touch.send("Emulation.setTouchEmulationEnabled", {"enabled":True, "maxTouchPoints":5})
    dialog = open_scan(scans, 320, "paged")
    expect(dialog.get_by_role("button", name="去网纹")).to_have_attribute("aria-pressed", "true")
    expect(dialog).to_contain_text("原第 1 页")
    actual = dialog.get_by_role("button", name="实际大小")
    box = actual.bounding_box()
    touch.send("Input.dispatchTouchEvent", {"type":"touchStart", "touchPoints":[{
        "x":box["x"] + box["width"]/2, "y":box["y"] + box["height"]/2}]})
    touch.send("Input.dispatchTouchEvent", {"type":"touchEnd", "touchPoints":[]})
    expect(actual).to_have_attribute("aria-pressed", "true")
    preview = dialog.locator("img")
    assert pixels(preview) == [128,128]
    page.screenshot(path=tmp_path / "enhanced-320.png")
    dialog.get_by_role("button", name="原图", exact=True).press("Enter")
    assert pixels(preview) == [48,208]
    page.screenshot(path=tmp_path / "original-320.png")
    for button in dialog.get_by_role("button").all():
        box = button.bounding_box()
        assert 0 <= box["x"] and box["x"] + box["width"] <= 320.5
    dialog.get_by_role("button", name="去网纹").click()
    dialog.get_by_role("button", name="用此图阅读").click()
    expect(dialog).not_to_be_visible()
    expect(page.locator("#settings-panel")).to_be_hidden()
    assert pixels(page.locator("#manga-page-0")) == [128,128]
    page.locator("#reader-bottom").get_by_role("button", name="下一页", exact=True).click()
    assert pixels(page.locator("#manga-page-1")) == [48,208]
    page.locator("#reader-bottom").get_by_role("button", name="上一页", exact=True).click()
    assert pixels(page.locator("#manga-page-0")) == [128,128]
    settings(page)
    page.get_by_role("button", name="图像显示").click()
    page.get_by_role("button", name="扫描页增强").click()
    dialog.get_by_role("button", name="原图", exact=True).click()
    dialog.get_by_role("button", name="用此图阅读").click()
    assert pixels(page.locator("#manga-page-0")) == [48,208]
    assert not errors


def test_double_only_chosen_leaf_retry_and_close(scans, tmp_path):
    page = scans[0]
    dialog = open_scan(scans, 1024, "double")
    expect(dialog.get_by_role("button", name="去网纹")).to_have_attribute("aria-pressed", "true")
    # Submit a damaged input via the real engine for the second page.
    def damaged(route):
        result = route.fetch(post_data=b"damaged scan")
        assert result.status == 422
        route.fulfill(response=result)
    page.route("**" + ENDPOINT, damaged, times=1)
    dialog.get_by_label("选择本屏原页").select_option(label="原第 2 页")
    expect(dialog.get_by_role("status")).to_contain_text("无法解码")
    assert pixels(dialog.locator("img")) == [48,208]
    dialog.get_by_role("button", name="重试去网纹").click()
    expect(dialog.get_by_role("button", name="去网纹")).to_have_attribute("aria-pressed", "true")
    dialog.get_by_role("button", name="用此图阅读").click()
    assert pixels(page.locator("#manga-page-0")) == [48,208]
    assert pixels(page.locator("#manga-page-1")) == [128,128]
    page.screenshot(path=tmp_path / "enhanced-spread-1024.png")
    settings(page)
    page.get_by_role("button", name="图像显示").click()
    opener = page.get_by_role("button", name="扫描页增强")
    opener.click()
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    expect(opener).to_be_focused()
    opener.click()
    expect(dialog.get_by_role("button", name="去网纹")).to_have_attribute("aria-pressed", "true")
    dialog.get_by_role("button", name="用此图阅读").click()
    assert pixels(page.locator("#manga-page-0")) == [128,128]
    assert pixels(page.locator("#manga-page-1")) == [48,208]
    page.reload()
    assert pixels(page.locator("#manga-page-0")) == [48,208]
    assert pixels(page.locator("#manga-page-1")) == [48,208]


def test_sparse_scroll_compares_original_third_page_and_discards_late_response(
    isolated_comic_library, reader_browser, monkeypatch
):
    from engine.manga import scan_enhancement
    from server import manga_api

    client, root = isolated_comic_library
    base, page = reader_browser
    directory = root / "downloads/xkcd/print-study/vol1"
    directory.mkdir(parents=True)
    chapter = {"id":"vol1", "name":"纸样", "download_page_count":3}
    (directory.parent / "_info.json").write_text(json.dumps({"title":"印刷版", "chapters":[chapter]}))
    for i in (0, 2):
        raw = encoded(scan_sheet(i + 1).resize((256, 1200)))
        (directory / f"{i:04}.png").write_bytes(raw)
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda *_: None)
    endpoint = "/api/manga/xkcd/print-study/chapter/vol1"
    assert client.get(endpoint + "/urls?catalog=local").json["page_numbers"] == [1, 3]
    page.set_viewport_size({"width":320, "height":680})
    page.goto(base + "/manga_reader?source=xkcd&cid=print-study&catalog=local&chapter_id=vol1&pg=3")
    expect(page.locator("#reader-page-label")).to_contain_text("原第 3 页")
    settings(page)
    page.get_by_role("button", name="图像显示").click()
    opener = page.get_by_role("button", name="扫描页增强")
    started, resume = threading.Event(), threading.Event()
    enhance = scan_enhancement.enhance_scan_page

    def slow(data):
        assert data == raw
        started.set()
        assert resume.wait(10)
        return enhance(data)

    page.expose_function("engineStarted", started.is_set)
    monkeypatch.setattr(scan_enhancement, "enhance_scan_page", slow)
    with page.expect_request(lambda r: r.url.endswith(ENDPOINT)) as sent:
        opener.click()
    assert sent.value.post_data_buffer == raw
    page.wait_for_function("window.engineStarted()")
    dialog = page.get_by_role("dialog", name="扫描页增强")
    try:
        expect(dialog).to_contain_text("原第 3 页")
        dialog.get_by_role("button", name="关闭").click()
        expect(opener).to_be_focused()
    finally:
        resume.set()
    with page.expect_response(lambda r: r.url.endswith(ENDPOINT) and r.status == 200):
        opener.click()
    expect(dialog.get_by_role("button", name="去网纹")).to_have_attribute("aria-pressed", "true")
    dialog.get_by_role("button", name="用此图阅读").click()
    assert page.locator("#manga-page-1").get_attribute("src").startswith("blob:")
    assert (directory / "0002.png").read_bytes() == raw
    assert not (directory / "0001.png").exists()


def test_direct_cdn_uses_exact_manifest_art_and_compares_the_same_bytes(
    reader_browser, isolated_comic_library, monkeypatch
):
    from types import SimpleNamespace
    from engine.manga import downloader
    from server import manga_api

    base, page = reader_browser
    art = encoded(scan_sheet(4))
    remote = "https://print.example.org/issue-4/revision-b.png"
    api = "/api/manga/xkcd/print-study"
    page.route("**" + api, lambda r: r.fulfill(json={
        "title":"校样", "chapters":[{"id":"leaf", "name":"清样"}]}))
    page.route("**" + api + "/chapter/leaf/urls?*", lambda r: r.fulfill(json={
        "chapter_id":"leaf", "images":[{"local":False, "url":remote}]}))
    page.route(remote, lambda r: r.fulfill(body=art, content_type="image/png"))
    fetched = []
    def fetch(url, *args, **kwargs):
        fetched.append(url)
        assert url == remote
        return SimpleNamespace(status_code=200, content=art)
    monkeypatch.setattr(downloader, "fetch_image_checked", fetch)
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda src: SimpleNamespace(image_headers=lambda url: {}))
    page.goto(base + "/manga_reader?source=xkcd&cid=print-study&chapter_id=leaf")
    page.locator("#manga-page-0").evaluate("i => i.decode()")
    settings(page)
    page.get_by_role("button", name="图像显示").click()
    with page.expect_request(lambda r: r.url.endswith(ENDPOINT)) as sent:
        page.get_by_role("button", name="扫描页增强").click()
    assert sent.value.post_data_buffer == art
    dialog = page.get_by_role("dialog", name="扫描页增强")
    expect(dialog.get_by_role("button", name="去网纹")).to_have_attribute("aria-pressed", "true")
    assert pixels(dialog.locator("img")) == [128,128] and fetched == [remote]
