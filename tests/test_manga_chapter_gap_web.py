"""Real Chrome, normal detail → reader, isolated survey comic and local image files."""
import json
import os
import time
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import expect
from test_book_transfer import libraries as libraries
from test_cbz_import import png


@pytest.fixture
def survey(libraries, monkeypatch):
    from server import manga_api, state

    _, use = libraries
    root = use("chapter-gap") / "manga"
    key = "survey-gap"
    upstream = []

    class Source:
        name = "自编测绘图册"

        def __getattr__(self, name):
            upstream.append(name)
            raise AssertionError(f"unexpected source access {name}")

    monkeypatch.setattr(manga_api, "_manga_adapter", lambda *_: Source())
    monkeypatch.setattr(state, "_manga_chapters_cache", {})
    monkeypatch.setattr(state, "_CHAPTER_IMAGES_CACHE", {})

    def seed(numbers, *, local=(), partial=False, groups=None):
        rows = [{"id": n, "name": "番外" if n == "extra" else f"第{n}话",
                 "group": (groups or {}).get(n, "第一卷")} for n in numbers]
        for row in rows:
            row["release"] = {"chapter": row["id"] if row["id"] != "extra" else "",
                              "volume": "1" if row["group"] == "第一卷" else "2",
                              "language": "zh", "groups": [], "published_at": ""}
        data = {"id": key, "comic_id": key, "source": "mangadex", "title": "海岸测量图册",
                "chapters": rows, "volumes": []}
        if partial:
            data["warning"] = "来源仅返回部分章节"
        cache = root / "_cache/mangadex" / key
        cache.mkdir(parents=True)
        (cache / "_info_full.json").write_text(json.dumps({"ts": time.time(), "data": data}))
        disk = root / "downloads/mangadex" / key
        if local:
            disk.mkdir(parents=True)
            (disk / "_info.json").write_text(json.dumps(data))
        for i, n in enumerate(numbers):
            if local and n not in local:
                continue
            pages = (disk if local else cache) / n
            pages.mkdir()
            (pages / "0000.png").write_bytes(png(("#264653", "#46978a", "#e9c46a")[i % 3]))
            if not local:
                state._chapter_images_disk_save("mangadex", key, n, ["https://survey.invalid/original"])
        return "/manga_detail?source=mangadex&id=" + key + ("&catalog=local" if local else "")

    def history():
        data = json.loads((root / "_history.json").read_text())
        return data["mangadex:" + key]

    yield seed, history
    assert upstream == []


def enter(reader_browser, path, n):
    base, page = reader_browser
    page.goto(base + path)
    page.locator(f'#chapters [data-chapter-id="{n}"]').click()
    at(page, n)
    return page


def at(page, n):
    expect(page.locator("#reader-chapter-label")).to_have_text("番外" if n == "extra" else f"第{n}话")
    page.wait_for_function("Array.from(document.querySelectorAll('#stage img')).some(i => i.naturalWidth > 0)")


def key_next(page):
    page.locator("#stage").focus()
    page.keyboard.press("End")


@pytest.mark.parametrize("scope", ["catalog", "partial", "local"])
def test_gap_cancel_review_and_continue(reader_browser, survey, scope):
    seed, history = survey
    numbers = ["9", "10", "13", "13.5", "extra"]
    if scope == "local":
        numbers[2:2] = ["11", "12"]
    if scope == "local":
        reader_browser[1].set_viewport_size({"width": 390, "height": 820})
    page = enter(reader_browser, seed(numbers, local=["10", "13"] if scope == "local" else [],
                                     partial=scope == "partial"), "10")
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    requested = []
    page.on("request", lambda req: requested.append(urlsplit(req.url)))
    original_url = page.url
    page.locator("#btm-next").click()
    dialog = page.get_by_role("dialog", name="跨话前确认")
    expect(dialog).to_contain_text("可能缺少第 11–12 话")
    expect(dialog).to_contain_text({"catalog": "当前目录的话号不连续", "partial": "来源目录可能不完整",
                                    "local": "本地目录只列出可读章节"}[scope])
    if folder := os.environ.get("WR_GAP_SCREENSHOTS"):
        page.screenshot(path=str(Path(folder) / f"web-{scope}.png"))
    dialog.get_by_role("button", name="取消").click()
    at(page, "10")
    assert page.url == original_url
    assert "13" not in history().get("read_chapter_ids", [])
    page.locator("#next-unread").click()
    expect(dialog).to_contain_text("11–12")
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()
    assert "13" not in history().get("read_chapter_ids", [])
    if scope == "local":
        assert not any("/chapter/13/" in req.path or req.hostname != "127.0.0.1" for req in requested)
        key_next(page)
        dialog.get_by_role("button", name="查看完整目录").click()
        expect(page.locator('#chapters [data-chapter-id="11"]')).to_be_visible()
        expect(page.locator('#chapters [data-chapter-id="12"]')).to_be_visible()
        assert "13" not in history().get("read_chapter_ids", [])
        page.go_back()
        at(page, "10")
    key_next(page)
    dialog.get_by_role("button", name="继续阅读").click()
    at(page, "13")
    page.wait_for_function("fetch('/api/manga/history?source=mangadex&comic_id=survey-gap').then(r=>r.json()).then(j=>j.history[0]?.read_chapter_ids?.includes('13'))")
    assert history()["chapter_id"] == "13"
    if scope != "local":
        for n in ["13.5", "extra"]:
            key_next(page)
            at(page, n)
            expect(dialog).to_be_hidden()
    assert not errors


def test_filtered_list_and_volume_change(reader_browser, survey):
    seed, _ = survey
    page = enter(reader_browser, seed(["10", "11", "12", "13", "19"],
                                      groups={"19": "第二卷"}), "10")
    page.locator("#stage").focus()
    page.keyboard.press("Tab")
    page.locator(".toc-btn").press("Enter")
    page.locator("#toc-search").fill("第13话")
    expect(page.locator("#toc-list .toc-item")).to_have_count(1)
    expect(page.locator("#toc-count")).to_contain_text("翻话沿用原目录顺序")
    page.keyboard.press("Escape")
    for n in ["11", "12", "13", "19"]:
        key_next(page)
        at(page, n)
        expect(page.locator("#chapter-gap")).to_be_hidden()


def test_imported_volumes_restart_numbering_without_contacting_a_source(isolated_comic_library, reader_browser):
    from io import BytesIO
    from zipfile import ZipFile

    base, page = reader_browser
    labels = ["第1卷/第10话", "第1卷/第13话", "第2卷/第1话", "第2卷/第2话"]
    archive = BytesIO()
    with ZipFile(archive, "w") as book:
        for label in labels:
            book.writestr(label + "/0001.png", png("#385969"))
    page.goto(base + "/library?tab=downloaded")
    page.locator("#local-book-file").set_input_files(
        {"name": "河岸测绘.cbz", "mimeType": "application/vnd.comicbook+zip", "buffer": archive.getvalue()})
    page.get_by_role("link", name="打开作品", exact=True).click()
    page.locator("#chapters .chap-item").first.click()
    expect(page.locator("#reader-chapter-label")).to_have_text(labels[0])
    key_next(page)
    dialog = page.get_by_role("dialog", name="跨话前确认")
    expect(dialog).to_contain_text("11–12")
    dialog.get_by_role("button", name="查看完整目录").click()
    expect(page.locator("#toc-list .toc-item")).to_have_count(4)
    page.keyboard.press("Escape")
    key_next(page)
    dialog.get_by_role("button", name="继续阅读").click()
    for label in labels[1:]:
        expect(page.locator("#reader-chapter-label")).to_have_text(label)
        expect(dialog).to_be_hidden()
        if label != labels[-1]:
            key_next(page)
