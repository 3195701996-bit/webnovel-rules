"""Persistent Chrome uses real local novels and a sparse downloaded comic."""

import hashlib
import json
import os
import re
from contextlib import contextmanager
from pathlib import Path

import pytest
from novel_reader_controls import reveal_reader_tools
from test_book_transfer import libraries as isolated_libraries
from test_manga_reader_magnifier import survey_sheet
from test_novel_jump_history_web import GLYPH_BOX, LONG_PARAGRAPH, B, paper_page
from test_novel_jump_history_web import survey as isolated_survey

from engine.app_utils import cache_key_of

expect = pytest.importorskip("playwright.sync_api").expect
libraries = isolated_libraries
survey = isolated_survey


def evidence(page, name):
    if directory := os.getenv("WR_WORK_TABS_EVIDENCE"):
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=directory / (name + ".png"))


def manga_tools(page):
    if "hidden" in page.locator("#reader-top").get_attribute("class").split():
        page.mouse.click(
            page.viewport_size["width"] / 2, page.viewport_size["height"] / 2
        )
    expect(page.locator(".toc-btn")).to_be_visible()


def manager(page):
    if "/reader/" in page.url:
        if page.locator("#paper .reader-flow").count():
            reveal_reader_tools(page)
        toggle = page.locator("#toc-toggle")
        if toggle.is_visible() and toggle.get_attribute("aria-expanded") != "true":
            toggle.click()
    elif "/manga_reader" in page.url:
        if "show" not in page.locator("#toc-panel").get_attribute("class").split():
            manga_tools(page)
            page.locator(".toc-btn").click()
    page.get_by_role("button", name="作品页签", exact=True).click()
    return page.get_by_role("dialog", name="作品页签")


def tab(dialog, key, scope="本地目录"):
    return dialog.locator("li").filter(has_text=key[-12:]).filter(has_text=scope)


def enter(dialog, key, scope="本地目录"):
    tab(dialog, key, scope).get_by_role("button").first.click()


def shelf_pin(dialog, key, scope):
    option = dialog.locator("select[name=work] option").filter(has_text=key[-12:])
    expect(option).to_have_count(1)
    dialog.get_by_label("书架作品").select_option(value=option.get_attribute("value"))
    dialog.get_by_label("目录范围").select_option(label=scope)
    dialog.get_by_role("button", name="固定到页签").click()
    expect(tab(dialog, key, scope)).to_have_count(1)


def novel_bytes(edition):
    return (
        "第一章 出港\n"
        + edition
        + "从西岸出发。\n第二章 水准线\n"
        + "\n".join(f"{edition}测点 {i}。" + "向东复核读数。" * 30 for i in range(45))
        + "\n第三章 收工\n收回仪器。"
    ).encode()


@contextmanager
def profile(browser_type, directory, base, width, errors):
    context = browser_type.launch_persistent_context(
        directory, channel="chrome", viewport={"width": width, "height": 760}
    )
    try:
        context.route(
            "**/*",
            lambda r: (
                r.continue_() if r.request.url.startswith(base + "/") else r.abort()
            ),
        )
        page = context.pages[0]
        page.set_default_timeout(7000)
        page.on("pageerror", lambda exc: errors.append(str(exc)))
        yield page
        assert len(context.pages) == 1
    finally:
        context.close()


def test_switch_reorder_cold_start_and_close(
    libraries, reader_browser, tmp_path, monkeypatch
):
    from server import manga_api

    client, use = libraries
    root = use("shelf")
    base, fixture_page = reader_browser
    chrome = fixture_page.context.browser.browser_type
    directory = tmp_path / "chrome"
    errors = []
    novels = [
        client.post(
            "/api/books/import?filename=测绘日记.txt", data=novel_bytes(e)
        ).json["key"]
        for e in ("甲版", "乙版")
    ]
    first, second = novels
    state_file = root / "books" / first / "_state.json"
    state = json.loads(state_file.read_bytes())
    chapter = state["chapters"][1]
    comic = "survey-atlas"
    art = root / "manga/downloads/xkcd" / comic
    chapter_rows = [
        {"id": "intro", "name": "第1话 前言", "download_page_count": 1},
        {"id": "north", "name": "第2话 北线", "download_page_count": 8},
    ]
    info = art / "_info.json"
    for row in chapter_rows:
        (art / row["id"]).mkdir(parents=True)
        (art / row["id"] / "0000.png").write_bytes(survey_sheet(1))
    sixth = art / "north/0005.png"
    sixth.write_bytes(survey_sheet(3))
    info.write_text(json.dumps({"title": "踏勘图册", "chapters": chapter_rows}))
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda *_: None)
    api = "/api/manga/xkcd/" + comic
    assert client.get(api + "/chapter/north/urls?catalog=local").json[
        "page_numbers"
    ] == [1, 6]
    assert client.post(
        "/api/manga/favorites",
        json={"source": "xkcd", "comic_id": comic, "title": "踏勘图册"},
    ).json["ok"]

    with profile(chrome, directory, base, 1180, errors) as page:
        page.goto(
            base
            + "/reader/"
            + first
            + "?catalog=local&chapter_url="
            + chapter["url"]
            + "&ch=2"
        )
        expect(page.locator("#paper h1")).to_contain_text("水准线")
        reveal_reader_tools(page)
        para = page.locator("#paper .body > p").nth(17)
        delta = para.evaluate(GLYPH_BOX, 70)["y"]
        page.evaluate('d => window.scrollBy({top:d-2,behavior:"instant"})', delta)
        d = manager(page)
        d.get_by_role("button", name="固定当前作品").click()
        expect(tab(d, first)).to_contain_text("第 18 段")
        old_position = page.evaluate(
            "JSON.parse(localStorage.getItem('reader-work-position:v1:'+new URL(location).searchParams.get('work_tab')))"
        )
        assert (
            old_position["url"] == chapter["url"]
            and old_position["revision"]
            and old_position["offset"] > 0
        )
        d.get_by_role("link", name="去书架选作品").click()
        d = page.get_by_role("dialog", name="作品页签")
        shelf_pin(d, first, "完整目录")
        shelf_pin(d, second, "本地目录")
        shelf_pin(d, comic, "本地目录")
        expect(d.locator("li")).to_have_count(4)
        evidence(page, "01-desktop-four-tabs")
        enter(d, second)
        expect(page.locator("#paper .body")).to_contain_text("乙版从西岸出发")
        enter(manager(page), first, "完整目录")
        expect(page.locator("#paper h1")).to_be_visible()
        reveal_reader_tools(page)
        page.locator("#chapter-list .ch").filter(has_text="收工").click()
        expect(page.locator("#paper h1")).to_contain_text("收工")
        d = manager(page)
        expect(tab(d, first, "完整目录")).to_contain_text("收工")
        expect(tab(d, first)).to_contain_text("水准线")
        enter(d, comic)
        page.locator("#manga-page-0").evaluate("img => img.decode()")
        manga_tools(page)
        page.locator(".toc-btn").click()
        page.locator("#toc-list").get_by_text("北线", exact=False).click()
        expect(page.locator("#reader-page-label")).to_contain_text("1 / 2")
        # Choose the next available leaf through the normal page slider.
        slider = page.locator("#reader-progress")
        manga_tools(page)
        slider.focus()
        slider.press("End")
        expect(page.locator("#reader-page-label")).to_contain_text("原第 6 页")
        d = manager(page)
        expect(tab(d, comic)).to_contain_text("北线 · 原第 6 页")
        assert "work_tab=" in page.url
        # Change actual on-disk catalog order while both tabs are pinned.
        state["chapters"] = [state["chapters"][i] for i in (1, 0, 2)]
        state_file.write_text(json.dumps(state))
        chapter_rows[0]["name"] = "第3话 增订前言"
        info.write_text(
            json.dumps({"title": "踏勘图册", "chapters": chapter_rows[::-1]})
        )
        enter(d, first)
        expect(page.locator("#paper h1")).to_contain_text("水准线")
        expect(page.locator("#chapter-list .current")).to_have_attribute(
            "data-ch-idx", "1"
        )
        anchor = page.locator("#paper .body > p").nth(old_position["paragraph"])
        assert (
            abs(
                anchor.evaluate(GLYPH_BOX, old_position["offset"])["y"]
                - old_position["inset"]
            )
            <= 2
        )
        evidence(page, "02-desktop-restored-source")

    with profile(chrome, directory, base, 300, errors) as page:
        page.goto(base + "/library?tab=downloaded")
        d = manager(page)
        expect(d.locator("li")).to_have_count(4)
        for b in d.locator("li button").all():
            rect = b.bounding_box()
            assert rect["x"] >= 0 and rect["x"] + rect["width"] <= 300
        evidence(page, "03-narrow-cold-start")
        enter(d, comic)
        expect(page.locator("#reader-page-label")).to_contain_text("原第 6 页")
        expect(page.locator("#reader-chapter-label")).to_contain_text("北线")
        assert client.get(api + "?catalog=local").json["chapters"][0]["id"] == "north"
        leaf_hash = page.locator("#manga-page-1").evaluate("""async img => {
            await img.decode();
            const bytes = await (await fetch(img.currentSrc)).arrayBuffer();
            const hash = await crypto.subtle.digest('SHA-256', bytes);
            return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2,'0')).join('');
        }""")
        assert leaf_hash == hashlib.sha256(sixth.read_bytes()).hexdigest()
        evidence(page, "04-narrow-sparse-sixth")
        enter(manager(page), first)
        expect(page.locator("#paper h1")).to_contain_text("水准线")
        anchor = page.locator("#paper .body > p").nth(old_position["paragraph"])
        assert (
            abs(
                anchor.evaluate(GLYPH_BOX, old_position["offset"])["y"]
                - old_position["inset"]
            )
            <= 40
        )
        sixth.rename(art / "north/removed.png.bak")
        enter(manager(page), comic)
        expect(page.locator("#stage")).to_contain_text("原第 6 页当前不可读")
        expect(page.locator("#stage img")).to_have_count(0)
        evidence(page, "05-missing-original-page")
        d = manager(page)
        expect(tab(d, comic)).to_contain_text("原第 6 页")
        # Same chapter URL with a different revision must not reuse the old character.
        cache = root / "books" / first / (cache_key_of(chapter["url"]) + ".cache")
        cache.write_bytes(cache.read_bytes().replace("向东".encode(), "向西".encode()))
        enter(d, first)
        expect(page.locator("#paper")).to_contain_text("无法恢复页签位置")
        expect(page.locator("#paper .reader-flow")).to_have_count(0)
        evidence(page, "06-revision-mismatch")
        d = manager(page)
        enter(d, second)
        expect(page.locator("#paper .body")).to_contain_text("乙版从西岸出发")
        info.write_text(
            json.dumps({"title": "踏勘图册", "chapters": [chapter_rows[0]]})
        )
        (art / "north").rename(tmp_path / "withdrawn")
        enter(manager(page), comic)
        expect(page.locator("#stage")).to_contain_text("所选章节已不在当前目录中")
        d = manager(page)
        tab(d, comic).get_by_role("button", name="关闭", exact=False).click()
        expect(page).not_to_have_url(re.compile("/manga_reader"))
        page.goto(base + "/library?tab=downloaded")
        d = manager(page)
        expect(d.locator("li")).to_have_count(3)
        tab(d, first, "完整目录").get_by_role(
            "button", name="关闭", exact=False
        ).click()
        expect(d.locator("li")).to_have_count(2)
        assert client.get(api + "?catalog=local").json["title"] == "踏勘图册"
        for key, edition in zip(novels, ("甲版", "乙版")):
            assert client.get("/api/books/" + key + "/original").data == novel_bytes(
                edition
            )
        snapshot = page.evaluate(
            "Object.fromEntries(Object.entries(localStorage).filter(([k])=>k.startsWith('reader-work-')))"
        )
        page.add_init_script("""window.accessedWorkTabs = [];
          for (const field of ['getItem','setItem','removeItem']) {
            const original = Storage.prototype[field];
            Storage.prototype[field] = function(key, ...args) {
              if (key.startsWith('reader-work-')) window.accessedWorkTabs.push([field,key]);
              return original.call(this, key, ...args);
            };
          }""")
        token = next(
            json.loads(v)["id"]
            for k, v in snapshot.items()
            if k.startswith("reader-work-tab:") and first in k
        )
        paths = [
            "/reader/" + first + "?catalog=local&work_tab=" + token,
            "/manga_reader?source=xkcd&cid=survey-atlas&catalog=local",
            "/library?tab=downloaded&work_tabs=1",
        ]
        for path in paths:
            page.goto(base + path + "&private=1")
            assert not page.locator("[data-work-tabs-open], #work-tabs").count()
            assert page.evaluate("typeof window.readerWorkTabs") == "undefined"
            assert page.evaluate("window.accessedWorkTabs") == []
        assert snapshot == page.evaluate(
            "Object.fromEntries(Object.entries(localStorage).filter(([k])=>k.startsWith('reader-work-')))"
        )
    assert not errors


def test_reader_switch_ends_audio_and_only_selected_work_accrues_time(
    libraries, reader_browser
):
    from test_epub_narration import narrated_epub
    from test_private_reading_web import manga_archive
    from test_publication_narration_web import enter as open_narration

    client, use = libraries
    use("lifecycle")
    raw, _ = narrated_epub()
    novel = client.post("/api/books/import?filename=潮汐旁白.epub", data=raw).json[
        "key"
    ]
    manga = client.post(
        "/api/manga/import?filename=海峡.cbz", data=manga_archive()
    ).json["key"]
    base, page = reader_browser
    intervals = []

    def posted(request):
        if request.method == "POST" and request.url.endswith(
            "/api/reading-stats/intervals"
        ):
            intervals.extend(request.post_data_json["intervals"])

    page.on("request", posted)
    page.goto(base + "/manga_reader?source=local_cbz&cid=" + manga)
    page.locator("#manga-page-0").evaluate("img => img.decode()")
    d = manager(page)
    d.get_by_role("button", name="固定当前作品").click()
    d.get_by_role("link", name="去书架选作品").click()
    d = page.get_by_role("dialog", name="作品页签")
    shelf_pin(d, novel, "本地目录")
    enter(d, novel)
    open_narration(page)
    audio = page.locator("#publication-narration audio")
    page.get_by_role("button", name="播放旁白", exact=True).click()
    page.wait_for_function(
        "document.querySelector('#publication-narration audio').currentTime > 0.12"
    )
    audio.evaluate("""a => addEventListener('pagehide', () => {
        sessionStorage.setItem('test-departed-audio', String(a.paused));
    }, {once:true})""")
    page.locator("#publisher-layout [data-close]").click()
    enter(manager(page), manga)
    page.locator("#manga-page-0").evaluate("img => img.decode()")
    assert page.evaluate("sessionStorage.getItem('test-departed-audio')") == "true"
    manga_tools(page)
    page.get_by_role("button", name="自动阅读", exact=True).click()
    expect(page.locator("#auto-read-toggle")).to_have_attribute("aria-pressed", "true")
    d = manager(page)
    expect(page.locator("#auto-read-toggle")).to_have_attribute("aria-pressed", "false")
    enter(d, novel)
    expect(page.locator("#paper .body")).to_contain_text("潮水上涨")
    assert page.evaluate("document.querySelectorAll('audio, #stage').length") == 0
    switched = page.evaluate("Date.now()")
    page.expose_function(
        "novelMeterSaved",
        lambda: any(
            r["kind"] == "novel" and r["end_ms"] > switched + 4500 for r in intervals
        ),
    )
    page.wait_for_function("window.novelMeterSaved()", timeout=18000)
    assert any(r["kind"] == "manga" for r in intervals)
    assert all(r["end_ms"] <= switched for r in intervals if r["kind"] == "manga")
    assert len(page.context.pages) == 1
    enter(manager(page), manga)
    page.locator("#manga-page-0").evaluate("img => img.decode()")
    expect(page.locator("#auto-read-toggle")).to_have_attribute("aria-pressed", "false")


def test_paged_novel_character_after_reflow_and_removed_chapter(survey):
    page, book = survey
    page.set_viewport_size({"width": 390, "height": 780})
    page.goto(book.reader)
    reveal_reader_tools(page)
    page.get_by_role("button", name="阅读设置").click()
    page.get_by_label("阅读方式").select_option("paged")
    page.keyboard.press("Escape")
    paper_page(page, B)
    for _ in range(3):
        page.get_by_role("navigation", name="屏幕翻页").get_by_role(
            "button", name="下一屏"
        ).click()
    d = manager(page)
    d.get_by_role("button", name="固定当前作品").click()
    pos = page.evaluate(
        "JSON.parse(localStorage.getItem('reader-work-position:v1:'+new URL(location).searchParams.get('work_tab')))"
    )
    assert pos["paragraph"] == LONG_PARAGRAPH and pos["offset"] > 100
    url = page.url
    d.get_by_role("link", name="去书架选作品").click()
    page.set_viewport_size({"width": 720, "height": 480})
    enter(page.get_by_role("dialog", name="作品页签"), book.key, "完整目录")
    paragraph = page.locator("#paper .body > p").nth(pos["paragraph"])
    assert paragraph.evaluate(GLYPH_BOX, pos["offset"])["onPage"]
    page.reload()
    assert paragraph.evaluate(GLYPH_BOX, pos["offset"])["onPage"]
    path = book.directory / "_state.json"
    state = json.loads(path.read_bytes())
    state["chapters"] = [c for c in state["chapters"] if c["url"] != pos["url"]]
    path.write_text(json.dumps(state))
    page.goto(url)
    expect(page.locator("#paper")).to_contain_text("无法恢复页签位置")
    expect(page.locator("#paper .reader-flow")).to_have_count(0)
    expect(tab(manager(page), book.key, "完整目录")).to_contain_text(B)
