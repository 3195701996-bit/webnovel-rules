"""Real annotation APIs and browser file handles. Only the directory chooser is supplied by the fixture."""
import hashlib
import re

from playwright.sync_api import expect
import pytest

from test_book_transfer import libraries as libraries
from test_novel_annotations import put, select

PRIVATE = "仅供我自己核对的潮汐意见"


@pytest.fixture
def books(libraries):
    client, use = libraries
    use("vault-books")
    rows = []
    for quote in ("沿岸留下三道潮痕🌊。", "南岸留下四道潮痕🧭。"):
        raw = ("第一章 序言\n港口集结。\n第二章 观察\n" + quote + "\n本日结束。").encode()
        key = client.post("/api/books/import?filename=同名.txt", data=raw).json["key"]
        base = "/api/books/" + key
        mark = put(client, base + "/annotations", dict(select(client, base, quote, index=2), note=PRIVATE))
        token = hashlib.sha256((key + "\0" + mark["id"]).encode()).hexdigest()
        rows.append((key, mark, "webnovel-" + token + ".md"))
    return client, rows


PICKER = """window.showDirectoryPicker = async () =>
    (await navigator.storage.getDirectory()).getDirectoryHandle('合成海图库', {create:true});"""
READ = """async name => {
 const dir = (await excerptVault.active()).handle;
 const h = await dir.getFileHandle(name);
 const f = await h.getFile();
 return [new TextDecoder('utf-8',{ignoreBOM:true}).decode(await f.arrayBuffer()), f.lastModified]; }"""
WRITE = """async ([name,text]) => {
 const dir = (await excerptVault.active()).handle;
 const writer = await (await dir.getFileHandle(name,{create:true})).createWritable();
 await writer.write(new TextEncoder().encode(text)); await writer.close(); }"""


def connect(page, base):
    page.goto(base + "/library?view=settings")
    page.get_by_role("link", name="摘录同步到 Obsidian").click()
    page.get_by_role("button", name="选择目录").click()
    expect(page.locator("#directory")).to_contain_text("合成海图库")


def choose(page, key, mark):
    page.get_by_label("作品版本").select_option(key)
    page.get_by_role("checkbox", name=re.compile(re.escape(mark["quote"]))).check()
    expect(page.locator("#records")).to_contain_text(mark["title"])


def sync(page, done, pending=0):
    page.get_by_role("button", name="同步与重试").click()
    expect(page.locator("#message")).to_have_text(f"已同步 {done} 条，需核对 {pending} 条")
    expect(page.locator("#sync")).to_be_enabled()


def test_real_export_editions_and_stable_backlinks(books, reader_browser, tmp_path):
    client, rows = books
    base, page = reader_browser
    page.add_init_script(PICKER)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    connect(page, base)
    for key, mark, _ in rows:
        choose(page, key, mark)
    sync(page, 2)
    assert len(page.evaluate("async () => Array.fromAsync((await excerptVault.active()).handle.keys())")) == 2
    for key, mark, name in rows:
        md, stamp = page.evaluate(READ, name)
        assert mark["quote"] in md and PRIVATE not in md
        href = re.search(r"\[回到原文\]\(<([^>]+)>\)", md)[1]
        assert href == f"{base}/reader/{key}?annotation={mark['id']}"
        (tmp_path / name).write_bytes(md.encode())
        sync(page, 2)
        assert page.evaluate(READ, name) == [md, stamp]
        with page.expect_response(lambda r: r.url.endswith("/resolve") and r.request.method == "POST") as resolved:
            page.goto(href)
        assert resolved.value.json()["location"]["quote"] == mark["quote"]
        expect(page.locator("#paper .body p").filter(has_text=mark["quote"])).to_be_focused()
        page.go_back()
        expect(page.locator("#records li")).to_have_count(2)
    key, mark, name = rows[0]
    original, _ = page.evaluate(READ, name)
    prefix, suffix = "\ufeff# 我的观测\r\n\r\n", "\r\n\r\n读者手写：⚓\r\n"
    page.evaluate(WRITE, [name, prefix + original.rstrip("\n") + suffix])
    page.get_by_label("包含个人想法").check()
    expect(page.locator("#message")).to_have_text("同步设置已保存")
    sync(page, 2)
    updated, _ = page.evaluate(READ, name)
    assert updated.startswith(prefix) and updated.endswith(suffix) and PRIVATE in updated
    changed = updated.replace(mark["quote"], "我在块内改写！")
    page.evaluate(WRITE, [name, changed])
    api = f"/api/books/{key}/annotations/{mark['id']}"
    fresh = put(client, api, {"revision": mark["revision"], "note":"校对后的私记", "color":"rose"})
    sync(page, 1, 1)
    assert page.evaluate(READ, name)[0] == changed
    expect(page.get_by_text("核对上次成功的标记块")).to_be_visible()
    page.reload()
    page.evaluate(WRITE, [name, updated])
    sync(page, 2)
    verified, _ = page.evaluate(READ, name)
    assert "校对后的私记" in verified and verified.startswith(prefix) and verified.endswith(suffix)
    assert client.delete(api, query_string={"revision": fresh["revision"]}).json["ok"]
    sync(page, 1, 1)
    expect(page.locator("#records")).to_contain_text("原摘录缺失")
    assert page.evaluate(READ, name)[0] == verified
    assert not errors


def test_same_name_collision_pending_readback_and_missing_file(books, reader_browser):
    _, rows = books
    key, mark, name = rows[0]
    base, page = reader_browser
    page.add_init_script(PICKER)
    connect(page, base)
    choose(page, key, mark)
    page.evaluate(WRITE, [name, "已有手写文件\r\n"])
    sync(page, 0, 1)
    assert page.evaluate(READ, name)[0] == "已有手写文件\r\n"
    page.evaluate("async n => (await excerptVault.active()).handle.removeEntry(n)", name)
    # Commit real browser bytes, then fail readback. Reopening must acknowledge
    # the existing pending block without writing the file a second time.
    page.evaluate("""() => {
      const close = FileSystemWritableFileStream.prototype.close, read = FileSystemFileHandle.prototype.getFile;
      FileSystemWritableFileStream.prototype.close = async function() {
        await close.call(this);
        FileSystemFileHandle.prototype.getFile = function() {
          FileSystemFileHandle.prototype.getFile = read;
          throw Error('模拟读回中断');
        };
      };
    }""")
    sync(page, 0, 1)
    saved = page.evaluate(READ, name)
    expect(page.locator("#records")).to_contain_text("模拟读回中断")
    page.reload()
    sync(page, 1)
    assert page.evaluate(READ, name) == saved
    page.evaluate("async n => (await excerptVault.active()).handle.removeEntry(n)", name)
    sync(page, 0, 1)
    expect(page.locator("#records")).to_contain_text("文件已移动")
    assert page.evaluate("async () => Array.fromAsync((await excerptVault.active()).handle.keys())") == []


def test_export_conflict_refresh_background_delivery_and_pause(books, reader_browser):
    client, rows = books
    key, mark, name = rows[0]
    base, page = reader_browser
    page.set_viewport_size({"width":390,"height":844})
    page.add_init_script(PICKER)
    connect(page, base)
    choose(page, key, mark)
    page.get_by_label("包含个人想法").check()
    expect(page.locator("#message")).to_have_text("同步设置已保存")
    api = f"/api/books/{key}/annotations/{mark['id']}"
    updates = []
    def concurrent_edit(route):
        if not updates:
            updates.append(put(client, api, dict(revision=mark["revision"], note="同时修改", color="blue")))
        route.continue_()
    page.route("**/annotations/export", concurrent_edit)
    responses = []
    page.on("response", lambda r: responses.append(r.status) if r.url.endswith("/annotations/export") else None)
    sync(page, 1)
    assert responses == [409, 200] and "同时修改" in page.evaluate(READ, name)[0]
    page.unroute("**/annotations/export", concurrent_edit)
    page.get_by_label("持续同步").check()
    expect(page.locator("#message")).to_have_text("同步设置已保存")
    revised = put(client, api, dict(revision=updates[0]["revision"], note="书架自动更新", color="rose"))
    page.add_init_script("addEventListener('excerpt-vault-updated', () => {window.finishedVaultSync = true})")
    with page.expect_response(lambda r: r.url.endswith("/annotations/export") and r.status == 200):
        page.goto(base + "/library")
    page.wait_for_function("window.finishedVaultSync")
    assert "书架自动更新" in page.evaluate(READ, name)[0]
    page.goto(base + "/settings/excerpt-vault")
    expect(page.get_by_label("持续同步")).to_be_checked()
    page.get_by_label("持续同步").uncheck()
    expect(page.locator("#message")).to_have_text("同步设置已保存")
    saved = page.evaluate(READ, name)
    put(client, api, dict(revision=revised["revision"], note="停用后这里仅在源书", color="green"))
    page.reload()
    assert page.evaluate("excerptVault.sync(true)") is None
    assert page.evaluate(READ, name) == saved
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_permission_failure_and_same_named_vaults_remain_independent(books, reader_browser):
    _, rows = books
    key, mark, name = rows[0]
    base, page = reader_browser
    # Keep separate same-named directories under two parents.
    page.add_init_script("""window.showDirectoryPicker = async () => {
      const root = await navigator.storage.getDirectory();
      const parent = await root.getDirectoryHandle(sessionStorage.which || 'A', {create:true});
      return parent.getDirectoryHandle('合成海图库', {create:true});
    };""")
    connect(page, base)
    choose(page, key, mark)
    sync(page, 1)
    saved = page.evaluate(READ, name)
    page.evaluate("""() => { FileSystemDirectoryHandle.prototype.queryPermission = async () => 'denied'; }""")
    page.get_by_role("button", name="同步与重试").click()
    expect(page.locator("#message")).to_contain_text("目录授权失效")
    page.reload()
    page.evaluate("sessionStorage.which='B'")
    page.get_by_role("button", name="选择目录").click()
    expect(page.locator("#sync")).to_be_disabled()
    assert page.evaluate("async () => Array.fromAsync((await excerptVault.active()).handle.keys())") == []
    page.evaluate("sessionStorage.which='A'")
    page.get_by_role("button", name="选择目录").click()
    sync(page, 1)
    assert page.evaluate(READ, name) == saved


def test_two_tabs_and_invalid_markers_preserve_original_file(books, reader_browser):
    _, rows = books
    key, mark, name = rows[0]
    base, first = reader_browser
    with first.context.browser.new_context() as ctx:
        ctx.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        page = ctx.new_page()
        page.add_init_script(PICKER)
        connect(page, base)
        choose(page, key, mark)
        neighbor = page.context.new_page()
        neighbor.goto(base + "/settings/excerpt-vault")
        # A writer in the first tab holds the actual native stream while the
        # neighbor requests the same vault. The second must verify the first receipt.
        page.evaluate("""() => {
          const write = FileSystemWritableFileStream.prototype.write;
          let release;
          const gate = new Promise(resolve => {release = resolve});
          FileSystemWritableFileStream.prototype.write = async function (bytes) {
            window.releaseVaultWriter = release;
            await gate;
            return write.call(this, bytes);
          };
          window.firstRun = excerptVault.sync();
        }""")
        page.wait_for_function("!!window.releaseVaultWriter")
        neighbor.evaluate("""() => {
          window.extraWrites = 0;
          const open = FileSystemFileHandle.prototype.createWritable;
          FileSystemFileHandle.prototype.createWritable = function (...args) {
            window.extraWrites++;
            return open.apply(this, args);
          };
          window.secondRun = excerptVault.sync();
        }""")
        neighbor.wait_for_function("""async () => (await navigator.locks.query()).pending
            .some(lock => lock.name === 'excerpt-vault:write:v1')""")
        page.evaluate("window.releaseVaultWriter()")
        assert page.evaluate("window.firstRun")[0]["status"] == "已同步"
        assert neighbor.evaluate("window.secondRun")[0]["status"] == "已同步"
        assert neighbor.evaluate("window.extraWrites") == 0
        original, _ = page.evaluate(READ, name)
        lines = original.splitlines()
        for corrupt in (lines[0] + "\n" + original, lines[-1] + "\n" + "\n".join(lines[:-1]) + "\n"):
            page.evaluate(WRITE, [name, corrupt])
            before = page.evaluate(READ, name)
            sync(page, 0, 1)
            assert page.evaluate(READ, name) == before
