"""The native opt-in uses a real OS folder panel and a fresh Chrome profile."""
import hashlib
import os
import shutil
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from test_audiobooks import SAMPLES
from test_book_transfer import libraries as isolated_libraries
from test_cbz_import import archive, png
from test_epub_import import illustrated_epub

pw = pytest.importorskip("playwright.sync_api")
expect = pw.expect
libraries = isolated_libraries
SHELF = "/library?tab=downloaded#media-folder"
TEXT = "第一章 河口\n今天的水位是四米。"


def media_files(directory):
    for part in ["日志", "图像/航段", "音频", "副本"]:
        (directory / part).mkdir(parents=True)
    (directory / "日志/水位.txt").write_text(TEXT)
    (directory / "副本/水位.txt").write_text(TEXT)
    (directory / "图像/图文.epub").write_bytes(illustrated_epub())
    (directory / "图像/航段/画册.cbz").write_bytes(archive([("01/p.png", png("blue"))]))
    (directory / "图像/损坏.cbz").write_bytes(b"invalid")
    shutil.copyfile(SAMPLES / "harbour.mp3", directory / "音频/航线.mp3")
    shutil.copyfile(SAMPLES / "harbour.m4b", directory / "音频/港口.m4b")
    (directory / "不选.txt").write_text("这本书没有勾选。")
    (directory / "忽略.csv").write_text("忽略,文件")


def row(page, path):
    return page.locator("#mf-list li").filter(has_text=path)


def originals(directory):
    return {str(p.relative_to(directory)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in directory.rglob("*") if p.is_file()}


def test_one_time_directory_review_and_paging(libraries, reader_browser, tmp_path):
    libraries[1]("one-time")
    base, page = reader_browser
    directory = tmp_path / "单次目录"
    directory.mkdir()
    for i in range(45):
        (directory / f"{i:03d}.txt").write_text(f"观测记录 {i}")
    (directory / "坏书.epub").write_text("损坏")
    page.add_init_script("window.showDirectoryPicker = undefined")
    page.set_viewport_size({"width": 280, "height": 700})
    uploads = []
    page.on("request", lambda r: uploads.append(r.url) if r.url.startswith(base + "/api/books/import?") else None)
    page.goto(base + SHELF)
    expect(page.locator("#mf-status")).to_contain_text("单次选择")
    with page.expect_file_chooser() as picker:
        page.locator("#mf-once input").click()
    picker.value.set_files(directory)
    expect(page.locator("#mf-list li")).to_have_count(40)
    assert not uploads and not page.locator("#mf-list :checked").count()
    page.locator("#mf-page-select").click()
    expect(page.locator("#mf-import")).to_contain_text("40")
    page.locator("#mf-clear").click()
    page.locator("#mf-next").click()
    expect(page.locator("#mf-list li")).to_have_count(6)
    # Find the two named files regardless of filesystem enumeration order.
    for name in ("001.txt", "坏书.epub"):
        if not row(page, name).count():
            (page.locator("#mf-prev") if page.locator("#mf-prev").is_enabled() else page.locator("#mf-next")).click()
        row(page, name).get_by_role("checkbox").check()
    page.locator("#mf-import").click()
    expect(page.locator("#mf-status")).to_contain_text("新增 1 个，书架已有 0 个，失败 1 个")
    assert len(uploads) == 2
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.skipif(not os.getenv("WR_NATIVE_MEDIA_FOLDER"), reason="需桌面 Chrome 系统目录选择和授权")
def test_native_directory_permission_restart_and_readback(libraries, reader_browser, tmp_path):
    libraries[1]("native")
    base, browser_page = reader_browser
    evidence = Path(os.environ["WR_NATIVE_MEDIA_FOLDER"])
    evidence.mkdir(parents=True, exist_ok=True)
    directory = tmp_path / "河口媒体"
    media_files(directory)
    before = originals(directory)
    profile = tmp_path / "native-chrome"
    print(f"目录 {directory}\n独立 Chrome 配置 {profile}", flush=True)
    def launch():
        ctx = browser_page.context.browser.browser_type.launch_persistent_context(
            profile, channel="chrome", headless=False, viewport={"width": 1120, "height": 820},
            args=["--force-renderer-accessibility", "--window-position=20,50", "--window-size=1200,940"])
        page = ctx.pages[0]
        page.set_default_timeout(12000)
        return ctx, page
    def restore(page):
        # The browser may offer a one-time permission or a persistent one.
        page.wait_for_function("""document.querySelector('#mf-grant:not([hidden])') ||
            document.querySelector('#mf-review:not([hidden])')""", timeout=20000)
        if page.locator("#mf-grant").is_visible():
            page.locator("#mf-grant").click()
        expect(page.locator("#mf-status")).to_contain_text("扫描完成", timeout=180000)
    ctx, page = launch()
    try:
        uploads = []
        page.on("request", lambda req: uploads.append(req.url) if req.method == "POST" and
                any(v in req.url for v in ("/books/import", "/manga/import", "/audiobooks/preview", "/audiobooks/import")) else None)
        page.goto(base + "/library?tab=downloaded")
        page.get_by_role("link", name="从本机文件夹导入").click()
        page.locator("#mf-pick").click()
        print("等待系统选择所列目录及 Chrome 读取授权", flush=True)
        expect(page.locator("#mf-status")).to_contain_text("扫描完成", timeout=180000)
        expect(page.locator("#mf-list li")).to_have_count(8)
        assert not uploads and not page.locator("#mf-list :checked").count()
        page.locator("#media-folder").screenshot(path=evidence/"01-首次扫描.png")
        for path in before:
            if path not in {"不选.txt", "忽略.csv"}:
                row(page, path).get_by_role("checkbox").check()
        page.locator("#mf-import").click()
        expect(page.locator("#mf-status")).to_contain_text("新增 5 个，书架已有 1 个，失败 1 个")
        assert len(uploads) == 9
        assert originals(directory) == before
        page.locator("#media-folder").screenshot(path=evidence/"02-审核入库.png")
        # Read bytes back from the shelf's actual edition, image and audio routes.
        keys = {}
        for path in ["日志/水位.txt", "图像/图文.epub", "图像/航段/画册.cbz", "音频/航线.mp3", "音频/港口.m4b"]:
            href = row(page, path).get_by_role("link").get_attribute("href")
            parsed = urlsplit(href)
            args = parse_qs(parsed.query)
            if "key" in args:
                key = args["key"][0]
                keys[path] = "/api/books/" + key + "/original"
            elif "id" in args:
                comic = "/api/manga/local_cbz/" + args["id"][0]
                chapter = page.request.get(base+comic).json()["chapters"][0]["id"]
                image = page.request.get(base+comic+"/chapter/"+chapter+"/urls").json()["images"][0]["url"]
                assert page.request.get(base+image).body() == png("blue")
                continue
            else:
                keys[path] = "/api/audiobooks/" + parsed.path.split("/")[-1] + "/audio"
            assert page.request.get(base + keys[path]).body() == (directory/path).read_bytes()
        assert row(page, "不选.txt").get_by_role("link").count() == 0
        row(page, "日志/水位.txt").get_by_role("link").click()
        page.locator("#read-btn").click()
        expect(page.locator("#paper .body")).to_contain_text("今天的水位是四米。")
        page.screenshot(path=evidence/"02b-从书架回读正文.png")
    finally:
        ctx.close()

    # Replace bytes while keeping the original size and mtime, then cold-start Chrome.
    changed = directory / "日志/水位.txt"
    stamp = changed.stat()
    changed.write_text(TEXT.replace("四米", "八米"))
    os.utime(changed, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    (directory / "不选.txt").write_text("尚未勾选的文件也可以在两次扫描之间更新。")
    (directory / "新增.txt").write_text("另一份记录。")
    after = originals(directory)
    ctx, page = launch()
    try:
        posts = []
        page.on("request", lambda req: posts.append(req.url) if req.method == "POST" and
                ("/import" in req.url or "/audiobooks/preview" in req.url) else None)
        page.goto(base + SHELF)
        expect(page.locator("#mf-root")).to_contain_text("河口媒体")
        restore(page)
        expect(row(page, "日志/水位.txt")).to_contain_text("已变更")
        expect(row(page, "不选.txt")).to_contain_text("已变更")
        expect(row(page, "新增.txt")).to_contain_text("新增")
        assert not posts and not page.locator("#mf-list :checked").count()
        page.locator("#media-folder").screenshot(path=evidence/"03-冷启动变更.png")
        row(page, "日志/水位.txt").get_by_role("checkbox").check()
        page.locator("#mf-import").click()
        expect(page.locator("#mf-status")).to_contain_text("新增 1 个，书架已有 0 个，失败 0 个")
        new_key = parse_qs(urlsplit(row(page, "日志/水位.txt").get_by_role("link").get_attribute("href")).query)["key"][0]
        assert page.request.get(base + "/api/books/" + new_key + "/original").body() == changed.read_bytes()
        assert page.request.get(base + keys["日志/水位.txt"]).body() == TEXT.encode()
    finally:
        ctx.close()

    # With "allow on every visit", a later browser launch scans before the user
    # opens the disclosure. Review remains empty even for a much larger tree.
    large = directory / "规模核验"
    large.mkdir()
    for i in range(1001):
        (large / f"{i:04d}.txt").write_text(f"只扫描 {i}")
    ctx, page = launch()
    try:
        uploads = []
        page.on("request", lambda r: uploads.append(r.url) if r.method == "POST" and "/import" in r.url else None)
        page.goto(base + "/library?tab=downloaded")
        expect(page.locator("#mf-badge")).to_contain_text("待审核 1004", timeout=30000)
        assert page.locator("#media-folder").get_attribute("open") is None
        page.locator("#media-folder summary").click()
        expect(page.locator("#mf-list li")).to_have_count(40)
        page.locator("#mf-page-select").click()
        expect(page.locator("#mf-import")).to_contain_text("40")
        page.locator("#mf-clear").click()
        assert not uploads
        page.locator("#media-folder").screenshot(path=evidence/"04-大目录审核.png")
        # Move only synthetic fixtures aside to exercise an empty rescan.
        holding = tmp_path / "暂存测试文件"
        holding.mkdir()
        for src in directory.iterdir():
            src.rename(holding / src.name)
        page.locator("#mf-refresh").click()
        expect(page.locator("#mf-status")).to_contain_text("没有支持的媒体文件")
        expect(page.locator("#mf-list li")).to_have_count(0)
        for src in holding.iterdir():
            src.rename(directory / src.name)
        large.rename(tmp_path / "保留的规模核验文件")
        (directory / "再新增.txt").write_text("刷新时发现。")
        after = originals(directory)
        page.locator("#mf-refresh").click()
        expect(row(page, "再新增.txt")).to_contain_text("新增")
        page.once("dialog", lambda dialog: dialog.dismiss())
        page.locator("#mf-remove").click()
        expect(page.locator("#mf-root")).to_contain_text("河口媒体")
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#mf-remove").click()
        expect(page.locator("#mf-status")).to_contain_text("绑定已移除")
        page.reload()
        expect(page.locator("#mf-pick")).to_be_enabled()
        expect(page.locator("#mf-root")).to_be_empty()
        assert originals(directory) == after
        assert page.request.get(base + "/api/books/" + new_key + "/original").body() == changed.read_bytes()
        page.locator("#media-folder").screenshot(path=evidence/"05-解除绑定.png")
    finally:
        ctx.close()
