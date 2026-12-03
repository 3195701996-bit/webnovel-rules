"""Chrome's directory store and the real book APIs, including the crash between the two commits."""
import test_excerpt_vault_web as vault
from playwright.sync_api import expect
from test_novel_annotations import put

books = vault.books
libraries = vault.libraries

PREFIX = "\ufeff手写题记  \r\n\r\n制表\t𠮷\r"
SUFFIX = "\r手写边界\r\n\r\n保留尾随空格  \r\n手写结尾，无末尾换行"


def setup(page, base, key, mark, notes=True):
    page.add_init_script(vault.PICKER)
    vault.connect(page, base)
    vault.choose(page, key, mark)
    if notes:
        page.get_by_label("包含个人想法").check()
    vault.sync(page, 1)
    return f"/api/books/{key}/annotations/{mark['id']}"


def test_independent_fields_conflict_and_journal_replay(books, reader_browser):
    client, rows = books
    key, mark, name = rows[0]
    base, page = reader_browser
    url = setup(page, base, key, mark)
    original = page.evaluate(vault.READ, name)[0]
    directory = PREFIX + original.rstrip("\n").replace("（无）", "- 低潮\n- 夜班") + SUFFIX
    page.evaluate(vault.WRITE, [name, directory])
    local = put(client, url, {"revision": mark["revision"], "color": "blue", "note": "本机的观测"})
    vault.sync(page, 0, 1)
    page.get_by_role("button", name="三方对照").click()
    expect(page.get_by_label("合并后的个人想法")).to_have_value(local["note"])
    expect(page.get_by_label("合并后的标签（每行一个）")).to_have_value("低潮\n夜班")
    page.get_by_role("button", name="确认逐字段合并").click()
    expect(page.get_by_role("button", name="另存本机摘录并继续投递")).to_have_count(0)
    expect(page.locator("#records")).to_contain_text("已同步")
    expected = directory.replace(vault.PRIVATE, local["note"])
    assert page.evaluate(vault.READ, name)[0].encode() == expected.encode()
    item = client.get(url).json["item"]
    assert item["id"] == mark["id"] and item["tags"] == ["低潮", "夜班"] and item["note"] == local["note"]
    put(client, url, {"revision": item["revision"], "color": "green", "note": "岸上手记"})
    changed = expected.replace(local["note"], "船上手记").replace(mark["quote"], "手写的引文")
    page.evaluate(vault.WRITE, [name, changed])
    page.get_by_role("button", name="三方对照").click()
    confirm = page.get_by_role("button", name="确认逐字段合并")
    expect(confirm).to_be_disabled()
    page.get_by_label("合并后的个人想法").fill("岸上与船上核对\n第二行 & []")
    expect(confirm).to_be_disabled()
    page.get_by_label("恢复本机只读引文").check()
    # Fail after a real write into Chrome's staging stream. The destination is still intact.
    page.evaluate("""() => { const write = FileSystemWritableFileStream.prototype.write;
        FileSystemWritableFileStream.prototype.write = async function(bytes) {
          FileSystemWritableFileStream.prototype.write = write;
          await write.call(this, bytes.slice(0, 42)); throw Error('模拟暂存截断'); }; }""")
    confirm.click()
    expect(page.locator("#records")).to_contain_text("模拟暂存截断")
    applied = client.get(url).json["item"]
    assert applied["note"] == "岸上与船上核对\n第二行 & []" and applied["quote"] == mark["quote"]
    assert page.evaluate(vault.READ, name)[0] == changed
    page.reload()
    vault.sync(page, 1)
    again = page.evaluate(vault.READ, name)[0]
    assert again.startswith(PREFIX) and again.endswith(SUFFIX) and "岸上与船上核对" in again
    assert "手写的引文" not in again and mark["quote"] in again
    assert client.get(url).json["item"] == applied
    assert len(client.get(url.rsplit("/", 1)[0]).json["items"]) == 1
    assert page.evaluate("async () => Array.fromAsync((await excerptVault.active()).handle.keys())") == [name]


def test_stale_review_then_copy_only_without_baseline(books, reader_browser):
    client, rows = books
    key, mark, name = rows[0]
    base, page = reader_browser
    url = setup(page, base, key, mark, notes=False)
    original = page.evaluate(vault.READ, name)[0]
    disk = PREFIX + original.replace("（无）", "- 海湾").rstrip("\n") + SUFFIX
    page.evaluate(vault.WRITE, [name, disk])
    review = page.get_by_role("button", name="三方对照")
    review.click()
    expect(page.get_by_label("合并后的标签（每行一个）")).to_have_value("海湾")
    expect(page.get_by_label("合并后的个人想法")).to_have_count(0)
    page.evaluate(vault.WRITE, [name, disk.replace("海湾", "新改")])
    page.get_by_role("button", name="确认逐字段合并").click()
    expect(page.locator("#records")).to_contain_text("重新对照")
    assert client.get(url).json["item"]["revision"] == mark["revision"]
    broken = disk.replace("<!-- webnovel:begin", "<!-- 无有效标记")
    page.evaluate(vault.WRITE, [name, broken])
    review.click()
    expect(page.get_by_role("button", name="确认逐字段合并")).to_have_count(0)
    page.get_by_role("button", name="另存本机摘录并继续投递").click()
    expect(page.get_by_role("button", name="另存本机摘录并继续投递")).to_have_count(0)
    expect(page.locator("#records")).to_contain_text("已同步")
    assert page.evaluate(vault.READ, name)[0].encode() == broken.encode()
    names = page.evaluate("async () => Array.fromAsync((await excerptVault.active()).handle.keys())")
    assert len(names) == 2 and name in names
    copy = next(n for n in names if n != name)
    assert page.evaluate(vault.READ, copy)[0] == original and vault.PRIVATE not in original
    vault.sync(page, 1)
    assert len(page.evaluate("async () => Array.fromAsync((await excerptVault.active()).handle.keys())")) == 2
    assert client.get(url).json["item"]["note"] == vault.PRIVATE


def test_source_revision_checked_and_only_approved_fields_are_writable(books):
    client, rows = books
    key, mark, _ = rows[0]
    mark_url = f"/api/books/{key}/annotations/{mark['id']}"
    merge = mark_url + "/vault-merge"
    selection = {"revision": mark["revision"], "include_notes": False, "fields": {"tags": ["试验"]}}
    for fields in ({"tags": [], "note": "未授权"}, {"tags": [], "quote": "改写"}, {"tags": "标签"},
                   {"tags": ["\n"]}, {"id": "替换"}):
        assert client.post(merge, json={**selection, "fields": fields}).status_code == 400
    assert client.get(mark_url).json["item"] == mark
    first = client.post(merge, json=selection).json["revision"]
    assert client.post(merge, json=selection).json["revision"] == first
    updated = put(client, mark_url, {"revision": first, "color": "rose", "note": "新修订"})
    assert client.post(merge, json=selection).status_code == 409
    saved = client.get(mark_url).json["item"]
    assert saved == updated and saved["tags"] == ["试验"]
    assert all(saved[field] == mark[field] for field in ("id", "quote", "start", "end", "chapter_revision"))


def test_legacy_block_missing_tag_baseline_is_save_as_only(books, reader_browser):
    _, rows = books
    key, mark, name = rows[0]
    base, page = reader_browser
    setup(page, base, key, mark)
    original = page.evaluate(vault.READ, name)[0]
    legacy = original.replace("\n\n**标签**\n\n（无）", "")
    # Recreate the exact #094 record shape, including its valid matching digest.
    page.evaluate("""async block => {
      const vault=await excerptVault.active(), [job]=await excerptVault.jobs(vault.id);
      job.last.block=block; job.last.digest=await excerptVaultFile.hash(block);
      delete job.bound;
      await new Promise((resolve,reject) => {const op=indexedDB.open('reader-excerpt-vault-v1');
        op.onsuccess=()=>{const tx=op.result.transaction('jobs','readwrite');tx.objectStore('jobs').put(job);
          tx.oncomplete=()=>{op.result.close();resolve()};tx.onerror=()=>reject(tx.error)}});
    }""", legacy.rstrip("\n"))
    edited = PREFIX + legacy.replace(vault.PRIVATE, "目录独有").rstrip("\n") + SUFFIX
    page.evaluate(vault.WRITE, [name, edited])
    page.get_by_role("button", name="三方对照").click()
    copy = page.get_by_role("button", name="另存本机摘录并继续投递")
    expect(copy).to_be_visible()
    expect(page.get_by_role("button", name="确认逐字段合并")).to_have_count(0)
    copy.click()
    expect(copy).to_have_count(0)
    expect(page.locator("#records")).to_contain_text("另存文件")
    assert page.evaluate(vault.READ, name)[0] == edited


def test_each_conflicting_field_needs_a_choice_and_pause_drops_old_consent(books, reader_browser):
    client, rows = books
    key, mark, name = rows[0]
    base, page = reader_browser
    api = setup(page, base, key, mark)
    original = page.evaluate(vault.READ, name)[0]
    external = original.replace(vault.PRIVATE, "目录的想法").replace("（无）", "- 海侧")
    page.evaluate(vault.WRITE, [name, external])
    local = put(client, api, {"revision": mark["revision"], "color": "green", "note": "岸侧的想法"})
    put(client, api + "/tags", {"revision": local["revision"], "tags": ["岸侧"]})
    page.get_by_role("button", name="三方对照").click()
    confirm = page.get_by_role("button", name="确认逐字段合并")
    expect(confirm).to_be_disabled()
    page.get_by_role("button", name="采用本机个人想法").click()
    expect(confirm).to_be_disabled()
    page.get_by_label("合并后的标签（每行一个）").fill("海侧\n岸侧")
    page.evaluate("""() => { const create=FileSystemFileHandle.prototype.createWritable;
      FileSystemFileHandle.prototype.createWritable=function(){
        FileSystemFileHandle.prototype.createWritable=create; throw Error('模拟磁盘暂不可写'); }; }""")
    confirm.click()
    expect(page.locator("#records")).to_contain_text("本机字段已保存")
    assert page.evaluate(vault.READ, name)[0] == external
    page.get_by_label("包含个人想法").uncheck()
    expect(page.locator("#message")).to_have_text("同步设置已保存")
    vault.sync(page, 0, 1)
    assert page.evaluate(vault.READ, name)[0] == external
    page.get_by_role("button", name="三方对照").click()
    copy = page.get_by_role("button", name="另存本机摘录并继续投递")
    expect(copy).to_be_visible()
    expect(confirm).to_have_count(0)
    copy.click()
    expect(copy).to_have_count(0)
    names = page.evaluate("async () => Array.fromAsync((await excerptVault.active()).handle.keys())")
    copied = page.evaluate(vault.READ, next(n for n in names if n != name))[0]
    assert "岸侧的想法" not in copied and "目录的想法" not in copied and "**个人想法**" not in copied
    assert "- 海侧\n- 岸侧" in copied
    assert client.get(api).json["item"]["note"] == "岸侧的想法"
