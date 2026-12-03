import hashlib
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from novel_reader_controls import reveal_reader_tools
from test_book_transfer import libraries as libraries
from server.translation_models import manifest

TRAIN = "On Tuesday the train carried seventeen red bicycles across the river."
LIBRARY = "On Wednesday morning, the librarian put three red umbrellas by the window."


@pytest.fixture
def book(libraries):
    client, use = libraries
    root = use("personal")
    body = "\n".join(["第一章 渡河", *([TRAIN, LIBRARY] * 24), "第二章 雨天", LIBRARY])
    added = client.post("/api/books/import", query_string={"filename": "跨河日志.txt"}, data=body.encode())
    assert added.status_code == 201, added.json
    return client, root, added.json["key"]


def open_view(page):
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置", exact=True).click()
    page.get_by_role("button", name="原译对照", exact=True).click()
    return page.frame_locator("#paragraph-translation iframe")


def test_no_automatic_install_or_translation_writes_in_private_reader(reader_browser, book):
    client, root, key = book
    base, page = reader_browser
    page.goto(f"{base}/reader/{key}?private=1&ch=1")
    expect(page.locator("#paper")).to_contain_text(TRAIN)
    frame = open_view(page)
    expect(frame.get_by_role("button", name="下载语言包并翻译", exact=False)).to_be_visible()
    assert not (root / "translation-models").exists()
    assert page.evaluate("localStorage.getItem('paragraph-translation:'+" + repr(key) + ")") is None
    page.get_by_role("button", name="返回原文", exact=True).click()
    expect(page.locator("#paper")).to_contain_text(TRAIN)


def test_real_model_alignment_chapter_switch_and_return(reader_browser, book, tmp_path):
    installed = os.environ.get("WR_TRANSLATION_MODEL_DIR")
    if not installed:
        pytest.skip("需要已安装的校验语言包目录")
    client, root, key = book
    before = {p:hashlib.sha256(p.read_bytes()).hexdigest() for p in (root / "books" / key).iterdir()
              if p.suffix in (".cache", ".txt")}
    assert any(p.name == "original.txt" for p in before)
    destination = root / "translation-models"
    destination.mkdir()
    for pair in ("enzh", "enfr"):
        for item in manifest()[pair].values():
            target = destination / item["hash"]
            target.hardlink_to(Path(installed) / item["hash"])
    base, page = reader_browser
    page.goto(f"{base}/reader/{key}?ch=1")
    expect(page.locator("#paper")).to_contain_text(TRAIN)
    page.evaluate("readerLayout.place({paragraph:16,offset:0,inset:0})")
    reveal_reader_tools(page)
    page.wait_for_function("readerLayout.capture()?.paragraph > 2 && !document.body.hasAttribute('data-novel-tools-hidden')")
    page.evaluate("new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
    anchor = page.evaluate("readerLayout.capture()")
    assert anchor["paragraph"] > 2
    frame = open_view(page)
    at = anchor["paragraph"]
    original = frame.locator(f'section[data-paragraph="{at}"] p').first
    expect(original).to_have_text([TRAIN, LIBRARY][at % 2])
    frame.get_by_label("译文语言").select_option("zh")
    frame.get_by_role("button", name="翻译本章").click()
    first = frame.locator("section p:nth-child(2)").first
    expect(first).to_contain_text("自行车" if at % 2 == 0 else "伞", timeout=60000)
    frame.get_by_label("章节", exact=True).select_option(index=1)
    expect(first).to_contain_text("伞")
    frame.get_by_label("译文语言").select_option("fr")
    frame.get_by_role("button", name="翻译本章").click()
    expect(first).to_contain_text("parapluies", timeout=60000)
    frame.get_by_label("章节", exact=True).select_option(index=0)
    expect(original).to_have_text([TRAIN, LIBRARY][at % 2])
    expect(first).to_contain_text("vélos" if at % 2 == 0 else "parapluies")
    page.screenshot(path=tmp_path / "bilingual.png")
    page.get_by_role("button", name="返回原文", exact=True).click()
    returned = page.evaluate("readerLayout.capture()")
    assert (returned["paragraph"], returned.get("offset")) == (anchor["paragraph"], anchor.get("offset"))
    assert all(hashlib.sha256(p.read_bytes()).hexdigest() == digest for p,digest in before.items())


def test_changed_revision_refuses_to_reuse_the_original_paragraph(reader_browser, book):
    from urllib.parse import urlencode
    client, _, key = book
    chapter = client.get(f"/api/books/{key}/chapter/1").json
    base, page = reader_browser
    anchor = dict(key=key, url=chapter["url"], revision="0" * 64, paragraph=12)
    page.goto(base + "/paragraph-translation#" + urlencode(anchor))
    expect(page.get_by_role("status")).to_contain_text("章节已修订")
    expect(page.locator("main section")).to_have_count(0)
    expect(page.locator("#start")).to_be_disabled()
