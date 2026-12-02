"""Review real chapter-edge matches in Chrome and verify both exported editions."""
from io import BytesIO
from zipfile import ZipFile
from xml.etree import ElementTree

import pytest

from novel_detail_web_actions import open_novel_tools
from test_novel_cleaning_rules_web import button, files
from test_short_chapters_web import write_book

expect = pytest.importorskip("playwright.sync_api").expect
KEY = "coastal-log"
FOOTER = "潮汐抄本寄存于南岸驿亭。"
OATH = "我愿为每一盏归航的灯守夜。"


@pytest.fixture
def chapters(tmp_path, monkeypatch):
    from server import novel_api, state

    root = tmp_path / "books"
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(root))
    rows = []
    for n in range(1, 101):
        lines = [f"晨间，第{n}份航道记录送到了观测台。", f"本次水位刻度为{n}格。"]
        if n <= 12:
            lines.insert(0, OATH)
        if n <= 80:
            lines.append(FOOTER)
        rows.append((f"港口记录{n:03}", "\n".join(lines)))
    write_book(root, KEY, "潮汐值班簿", rows)
    return files(root, KEY)


def start(page, base):
    page.set_default_timeout(10000)
    page.goto(f"{base}/novel_detail?key={KEY}")
    expect(page).to_have_title("潮汐值班簿")
    open_novel_tools(page)
    button(page, "清洗预览").press("Enter")
    preview = page.get_by_role("dialog", name="清洗已下载正文")
    button(preview, "查找重复页脚").press("Enter")
    review = page.locator("#repeated-footers")
    expect(review.locator("[data-summary]")).to_have_text("已扫描 100 章 · 2 条候选")
    return preview, review


def choose(review, text):
    review.get_by_role("button").filter(has_text=text).press("Enter")
    expect(review.get_by_role("button", name="确认清洗（0 处）")).to_be_disabled()


def exported_files(page, tmp_path, phase, footers):
    button(page, "导出电子书").click()
    export = page.get_by_role("dialog", name="导出电子书", exact=True)
    button(export, "按卷与格式导出").click()
    volumes = page.locator("#novel-volume-export")
    volumes.get_by_label("EPUB 电子书", exact=True).check()
    button(volumes, "核对分卷预览").click()
    with page.expect_download() as download:
        button(volumes, "下载组合包（ZIP）").click()
    archive = tmp_path / f"{phase}.zip"
    download.value.save_as(archive)
    with ZipFile(archive) as bundle:
        txt, = [bundle.read(n) for n in bundle.namelist() if n.endswith(".txt")]
        epub, = [bundle.read(n) for n in bundle.namelist() if n.endswith(".epub")]
    text = txt.decode("utf-8-sig")
    with ZipFile(BytesIO(epub)) as book:
        pages = [ElementTree.fromstring(book.read(f"EPUB/chapter-{n}.xhtml")) for n in range(1, 101)]
        bodies = ["".join(ch.itertext()) for ch in pages]
    assert text.count(OATH) == 12 and text.count(FOOTER) == footers
    for n, body in enumerate(bodies, 1):
        assert f"本次水位刻度为{n}格。" in body and f"本次水位刻度为{n}格。" in text
        assert body.count(OATH) == int(n <= 12)
        assert body.count(FOOTER) == int(n <= footers)
    button(volumes, "返回").click()
    button(export, "取消").click()


@pytest.mark.parametrize("width", [320, 1280])
def test_one_group_exports_and_batch_restore(reader_browser, chapters, tmp_path, width):
    base, page = reader_browser
    page.set_viewport_size({"width": width, "height": 640 if width == 320 else 800})
    originals = [p.read_bytes() for p in chapters]
    errors, writes = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    page.on("request", lambda req: writes.append(req.post_data_json) if req.method == "POST"
            and req.url.endswith("/reclean/repeated") else None)
    preview, review = start(page, base)
    choose(review, OATH)
    expect(review.locator(".hit").first).to_contain_text("章首")
    expect(review.locator(".context").first).to_contain_text("第1份航道记录")
    review.get_by_role("checkbox").first.press("Space")
    page.keyboard.press("Escape")
    expect(review.get_by_role("button").filter(has_text=OATH)).to_be_focused()
    choose(review, FOOTER)
    expect(review.locator("input:checked")).to_have_count(0)
    button(review, "末处").press("Enter")
    last = review.get_by_role("checkbox", name="清洗此处 · 目录第 80 项 · 港口记录080 · 章末", exact=True)
    expect(last).to_be_focused()
    expect(review.locator(".context").last).to_have_text("本次水位刻度为80格。" + FOOTER)
    last.press("Space")
    expect(button(review, "确认清洗（1 处）")).to_be_enabled()
    button(review, "首处").press("Enter")
    expect(review.get_by_role("checkbox").first).to_be_focused()
    expect(review.locator("[data-summary]")).to_have_text(FOOTER)
    assert review.locator("[data-summary]").bounding_box()["height"] >= 14
    assert not writes and [p.read_bytes() for p in chapters] == originals
    button(review, "选中本组全部").click()
    first = review.get_by_role("checkbox").first
    first.uncheck()
    expect(button(review, "确认清洗（79 处）")).to_be_enabled()
    button(review, "下页").press("Enter")
    button(review, "上页").press("Enter")
    expect(first).not_to_be_checked()
    first.press("Space")
    expect(button(review, "确认清洗（80 处）")).to_be_enabled()
    assert review.evaluate("""e => e.scrollWidth <= e.clientWidth &&
        e.querySelector('[data-content]').scrollWidth <= e.querySelector('[data-content]').clientWidth""")
    page.screenshot(path=tmp_path / f"review-{width}.png")
    confirm = button(review, "确认清洗（80 处）")
    if width == 320:
        touch = page.context.new_cdp_session(page)
        touch.send("Emulation.setTouchEmulationEnabled", {"enabled": True})
        box = confirm.bounding_box()
        touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [
            {"x": box["x"] + box["width"]/2, "y": box["y"] + box["height"]/2}]})
        touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    else:
        confirm.press("Enter")
    expect(review.locator("[data-summary]")).to_have_text("已清洗 80 章，移除 80 处。")
    expect(review.get_by_role("status")).to_have_text("全文 TXT 已重建。")
    assert len(writes) == 1 and writes[0]["exclude"] == []
    assert all(p.read_bytes() == (raw.removesuffix(("\n" + FOOTER).encode()) + b"\n"
               if i < 80 else raw) for i, (p, raw) in enumerate(zip(chapters, originals)))
    button(review, "查看本次清洗批次").press("Enter")
    batch = page.locator("#clean-batches")
    expect(button(batch, "确认恢复（80 章）")).to_be_enabled()
    button(batch, "关闭").press("Enter")
    button(review, "关闭").press("Enter")
    button(preview, "取消").press("Enter")
    exported_files(page, tmp_path, "cleaned", 0)
    button(page, "清洗批次").click()
    batch.locator(".batch-item").first.click()
    button(batch, "确认恢复（80 章）").click()
    expect(batch.get_by_role("status")).to_contain_text("本次恢复 80 章")
    page.screenshot(path=tmp_path / f"restored-{width}.png")
    button(batch, "关闭").click()
    assert [p.read_bytes() for p in chapters] == originals
    exported_files(page, tmp_path, "restored", 80)
    assert not errors


def test_edited_while_reviewing_and_one_hit_only(reader_browser, chapters, tmp_path):
    base, page = reader_browser
    _, review = start(page, base)
    choose(review, FOOTER)
    button(review, "选中本组全部").click()
    chapters[0].write_text(chapters[0].read_text().replace("水位刻度", "重新校准的水位刻度"))
    originals = [p.read_bytes() for p in chapters]
    with page.expect_response(lambda r: r.url.endswith("/reclean/repeated") and r.request.method == "POST") as attempt:
        button(review, "确认清洗（80 处）").click()
    assert attempt.value.status == 409
    expect(review.get_by_role("status")).to_contain_text("旧选择已清空")
    assert [p.read_bytes() for p in chapters] == originals
    assert not page.request.get(f"{base}/api/books/{KEY}/reclean/batches").json()["items"]
    page.screenshot(path=tmp_path / "expired.png")
    button(review, "重新扫描").press("Enter")
    choose(review, FOOTER)
    expect(review.locator(".context").first).to_contain_text("重新校准")
    button(review, "末处").press("Enter")
    review.get_by_role("checkbox").last.check()
    with page.expect_response(lambda r: r.url.endswith("/reclean/repeated") and r.request.method == "POST") as applied:
        button(review, "确认清洗（1 处）").press("Enter")
    assert len(applied.value.request.post_data_json["exclude"]) == 79
    expect(review.locator("[data-summary]")).to_have_text("已清洗 1 章，移除 1 处。")
    assert all(p.read_bytes() == raw for i, (p, raw) in enumerate(zip(chapters, originals)) if i != 79)
    assert FOOTER not in chapters[79].read_text()
    button(review, "重新扫描").click()
    choose(review, FOOTER)
    button(review, "选中本组全部").click()
    review.get_by_role("checkbox").first.uncheck()
    button(review, "末处").click()
    with page.expect_response(lambda r: r.url.endswith("/reclean/repeated") and r.request.method == "POST") as rest:
        button(review, "确认清洗（78 处）").click()
    assert len(rest.value.request.post_data_json["exclude"]) == 1
    expect(review.locator("[data-summary]")).to_have_text("已清洗 78 章，移除 78 处。")
    assert chapters[0].read_bytes() == originals[0]
    assert sum(p.read_text().count(FOOTER) for p in chapters) == 1
    assert sum(p.read_text().count(OATH) for p in chapters) == 12


def test_changed_revision_when_paging_and_cancel(reader_browser, chapters):
    base, page = reader_browser
    preview, review = start(page, base)
    choose(review, FOOTER)
    review.get_by_role("checkbox").first.check()
    chapters[-1].write_text(chapters[-1].read_text() + "\n复核人已签字。")
    originals = [p.read_bytes() for p in chapters]
    with page.expect_response(lambda r: "/reclean/repeated/" in r.url) as next_page:
        button(review, "下页").press("Enter")
    assert next_page.value.status == 409
    button(review, "重新扫描").press("Enter")
    choose(review, FOOTER)
    button(review, "选中本组全部").click()
    button(review, "关闭").press("Enter")
    expect(button(preview, "查找重复页脚")).to_be_focused()
    assert [p.read_bytes() for p in chapters] == originals
    assert not page.request.get(f"{base}/api/books/{KEY}/reclean/batches").json()["items"]
