"""In-place EPUB updates on real Chrome OPFS handles and a temporary, disk-backed profile."""
import json
import os
from io import BytesIO
from zipfile import ZipFile

import pytest
import test_epub_update_web as updates

playwright = pytest.importorskip("playwright.sync_api")
expect = playwright.expect
book = updates.book


def preview_handle(book, tmp_path, width=1280):
    _, page, state_file = book
    old = tmp_path / "港湾日志.epub"
    dialog = updates.open_export(book, old, width=width, native=True)
    updates.change_book(state_file)
    # Substitute the OS chooser, observe native operations, and expose checkpoints
    # for tests that edit the original from a separate OS writer.
    page.evaluate("""async bytes => {
      const root = await navigator.storage.getDirectory();
      const h = await root.getFileHandle('港湾日志.epub', {create:true});
      const initial = await h.createWritable();
      await initial.write(new Uint8Array(bytes));
      await initial.close();
      window.handleEvents = [];
      const getFile = h.getFile.bind(h);
      h.getFile = () => { handleEvents.push('read'); return getFile(); };
      const permit = h.requestPermission.bind(h);
      h.requestPermission = opts => {
        handleEvents.push('permission:' + opts.mode + ':' + navigator.userActivation.isActive);
        return window.denyWrite ? Promise.resolve('denied') : permit(opts);
      };
      const open = h.createWritable.bind(h);
      h.createWritable = async opts => {
        handleEvents.push('open:' + opts.mode);
        const writer = await open(window.ignoreExclusive ? {} : opts);
        for (const method of ['write', 'close', 'abort']) {
          const native = writer[method].bind(writer);
          writer[method] = async (...args) => {
            handleEvents.push(method);
            await native(...args);
            if (window.afterNative) await window.afterNative(method);
          };
        }
        if (window.afterNative) await window.afterNative('open');
        return writer;
      };
      window.reopenHandle = () => root.getFileHandle('港湾日志.epub');
      window.showOpenFilePicker = async () => [h];
    }""", list(old.read_bytes()))
    dialog.get_by_role("button", name="选择已有 EPUB").press("Enter")
    expect(dialog.get_by_role("button", name="更新原文件")).to_be_enabled()
    page.evaluate("handleEvents.length = 0")
    return dialog, old.read_bytes()


def reread(page):
    return bytes(page.evaluate("async () => Array.from(new Uint8Array(await (await (await reopenHandle()).getFile()).arrayBuffer()))"))


def assert_updated(data):
    with ZipFile(BytesIO(data)) as archive:
        assert archive.testzip() is None
        assert "修订记录" in archive.read("EPUB/nav.xhtml").decode()
        edition = json.loads(archive.read("META-INF/webnovel-edition.json"))
        assert [r["name"] for r in edition["history"][-1]["added"]] == ["南湾"]


def test_explicit_in_place_backup_and_readback(book, tmp_path):
    _, page, _ = book
    dialog, before = preview_handle(book, tmp_path, width=320)
    go = dialog.get_by_role("button", name="更新原文件")
    expect(go).to_be_in_viewport(ratio=1)
    with page.expect_download() as saved:
        dialog.get_by_role("button", name="下载预览原件备份").click()
    assert saved.value.path().read_bytes() == before
    assert page.evaluate("handleEvents") == []
    page.screenshot(path=tmp_path / "in-place-320.png")
    go.press("Enter")
    expect(dialog.get_by_role("status")).to_contain_text("重新打开后的 SHA-256 核验通过")
    assert page.evaluate("handleEvents") == ["permission:readwrite:true", "read", "open:exclusive",
                                            "read", "write", "read", "close", "read"]
    result = reread(page)
    assert_updated(result)
    (tmp_path / "原句柄读回.epub").write_bytes(result)
    dialog.get_by_role("button", name="选择已有 EPUB").click()
    expect(dialog.get_by_role("status")).to_have_text("没有需要更新的内容。")


@pytest.mark.parametrize(("failure", "message"), [
    ("denied", "未取得原件写入权限"), ("locked", "原文件正被占用"), ("unsupported", "浏览器未提供独占写入"),
])
def test_permission_lock_and_unsupported_leave_copy(book, tmp_path, failure, message):
    _, page, _ = book
    dialog, original = preview_handle(book, tmp_path)
    if failure == "denied":
        page.evaluate("window.denyWrite = true")
    elif failure == "locked":
        page.evaluate("async () => window.otherWriter = await (await reopenHandle()).createWritable({mode:'exclusive'})")
    else:
        page.evaluate("window.ignoreExclusive = true")
    try:
        dialog.get_by_role("button", name="更新原文件").press("Enter")
        expect(dialog.get_by_role("status")).to_contain_text(message)
        events = page.evaluate("handleEvents")
        assert "write" not in events and "close" not in events
        if failure == "denied":
            assert events == ["permission:readwrite:true"]
        if failure == "unsupported":
            assert events[-1] == "abort"
        action = "按已核对的预览下载副本" if failure == "locked" else "确认并下载更新副本"
        with page.expect_download() as saved:
            dialog.get_by_role("button", name=action).press("Enter")
        assert_updated(saved.value.path().read_bytes())
        assert reread(page) == original
    finally:
        if failure == "locked":
            page.evaluate("() => otherWriter.abort()")


@pytest.mark.parametrize("checkpoint", ["open", "write", "close"])
def test_external_edit_on_disk_during_update(book, tmp_path, checkpoint):
    base, entry, state_file = book
    profile = tmp_path / "profile"
    # A private Playwright context is RAM-backed. A dedicated persistent profile lets
    # an actual second OS writer edit the original while Chrome holds its writer.
    chrome = entry.context.browser.browser_type
    with chrome.launch_persistent_context(str(profile), channel="chrome") as context:
        page = context.pages[0]
        page.add_init_script("Object.defineProperty(window, 'showSaveFilePicker', {value:undefined})")
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
        dialog, _ = preview_handle((base, page, state_file), tmp_path)
        storage = profile / "Default" / "File System"
        physical = changed = None

        def external_edit(bytes_from_handle):
            nonlocal physical, changed
            # OPFS can rename the underlying backing file on close. Resolve the bytes
            # currently visible through the original entry before doing the OS write.
            current = bytes(bytes_from_handle)
            matches = [p for p in storage.rglob("*") if p.is_file() and p.stat().st_size == len(current)
                       and p.read_bytes() == current]
            assert len(matches) == 1
            physical = matches[0]
            changed = current[:-1] + bytes([current[-1] ^ 1])
            timestamps = physical.stat()
            physical.write_bytes(changed)
            os.utime(physical, ns=(timestamps.st_atime_ns, timestamps.st_mtime_ns))
        page.expose_function("externalEdit", external_edit)
        page.evaluate("""when => window.afterNative = async phase => {
          if (when === phase) {
            const file = await (await reopenHandle()).getFile();
            await externalEdit(Array.from(new Uint8Array(await file.arrayBuffer())));
          }
        }""", checkpoint)
        dialog.get_by_role("button", name="更新原文件").press("Enter")
        expected = "读回核验失败" if checkpoint == "close" else "已停止覆盖"
        expect(dialog.get_by_role("status")).to_contain_text(expected)
        events = page.evaluate("handleEvents")
        if checkpoint == "close":
            assert "close" in events and events[-1] == "read"
        else:
            assert events[-1] == "abort" and "close" not in events
            assert ("write" in events) == (checkpoint == "write")
        assert physical.read_bytes() == reread(page) == changed
        with page.expect_download() as result:
            dialog.get_by_role("button", name="按已核对的预览下载副本").click()
        assert_updated(result.value.path().read_bytes())
        assert physical.read_bytes() == changed


def test_changed_book_identity_blocks_writer(book, tmp_path):
    _, page, state_file = book
    dialog, original = preview_handle(book, tmp_path)
    state = json.loads(state_file.read_text())
    state["book"]["book_url"] = "urn:harbor:replacement"
    state_file.write_text(json.dumps(state))
    dialog.get_by_role("button", name="更新原文件").press("Enter")
    expect(dialog.get_by_role("status")).to_contain_text("409")
    assert "open:exclusive" not in page.evaluate("handleEvents")
    assert reread(page) == original

def test_cancel_discards_staged_bytes(book, tmp_path):
    _, page, _ = book
    dialog, original = preview_handle(book, tmp_path)
    page.evaluate("""() => window.afterNative = async phase => {
      if (phase === 'write') await new Promise(resolve => { window.releaseWrite = resolve; });
    }""")
    dialog.get_by_role("button", name="更新原文件").press("Enter")
    page.wait_for_function("typeof window.releaseWrite === 'function'")
    try:
        page.keyboard.press("Escape")
        expect(dialog).to_be_hidden()
        page.wait_for_function("handleEvents.includes('abort')")
    finally:
        page.evaluate("() => releaseWrite()")
    assert "close" not in page.evaluate("handleEvents")
    assert reread(page) == original
