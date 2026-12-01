from contextlib import contextmanager
from html import escape
from io import BytesIO
import os
from pathlib import Path

import pytest

from engine import opds
from test_book_transfer import libraries as libraries
from test_web_capture import URL

expect = pytest.importorskip("playwright.sync_api").expect
PASSAGE = "低潮越过了码头的第三道刻线🧭。"
NEIGHBOR = "午后要前往另一条航道。"


def screenshot(page, name):
    if directory := os.getenv("WR_CAPTURE_SCREENSHOTS"):
        page.screenshot(path=str(Path(directory) / (name + ".png")))


def test_bookmark_from_article_then_reopen_later_offline(libraries, reader_browser, monkeypatch):
    client, use = libraries
    use("browser")
    base, source = reader_browser
    source.goto(base + "/library?tab=favorites")
    source.get_by_role("link", name="收藏网页").click()
    source.get_by_text("从正在浏览的网页收藏", exact=True).click()
    code = source.get_by_role("link", name="存到阅读器").get_attribute("href")
    assert code.startswith("javascript:")
    # A toolbar stand-in on the synthetic origin uses the exact installable bookmark.
    # Keep article selection on mousedown, as browser chrome would.
    document = f"""<!DOCTYPE html><meta charset=utf-8><title>港湾手记</title>
    <a id="tool" href="{escape(code, quote=True)}" onmousedown="event.preventDefault()">存到阅读器</a>
    <article><p id="selection">{PASSAGE}</p><p>{NEIGHBOR}</p>
    <p id="blank" style="white-space:pre">&nbsp;&nbsp;&nbsp;</p><nav>上一篇导航</nav></article>"""
    source.route(URL, lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=document))
    source.goto(URL)
    with source.expect_popup() as full_page:
        source.locator("#tool").click()
    full = full_page.value
    expect(full.get_by_label("保存范围")).to_have_value("article")
    expect(full.get_by_label("保存的文字")).to_have_value(PASSAGE + "\n\n" + NEIGHBOR)
    full.get_by_role("button", name="预览收藏").click()
    expect(full.locator("#excerpt")).to_have_text(PASSAGE + "\n\n" + NEIGHBOR)
    screenshot(full, "article-desktop")
    full.close()
    # Even a real range containing only whitespace must not widen to the article.
    source.locator("#blank").click(click_count=3)
    assert source.evaluate("!getSelection().isCollapsed && !String(getSelection()).trim()")
    with source.expect_popup() as blank_page:
        source.locator("#tool").click()
    blank = blank_page.value
    expect(blank.get_by_label("保存范围")).to_have_value("selection")
    blank.get_by_role("button", name="预览收藏").click()
    expect(blank.get_by_role("status")).to_contain_text("没有可保存")
    blank.close()
    assert not client.get("/api/shelves/later").json["entries"]
    source.locator("#selection").click(click_count=3)
    assert source.evaluate("String(getSelection()).trim()") == PASSAGE
    def offline(*a, **kw):
        pytest.fail("此流程不应从书源获取内容")
    monkeypatch.setattr(opds, "resource", offline)
    with source.expect_popup() as opened:
        source.locator("#tool").click()
    capture = opened.value
    capture.set_viewport_size({"width": 320, "height": 740})
    errors = []
    capture.on("pageerror", lambda e: errors.append(str(e)))
    expect(capture.get_by_label("保存的文字")).to_have_value(PASSAGE)
    expect(capture.get_by_label("保存范围")).to_have_value("selection")
    expect(capture.get_by_label("来源网址")).to_have_value(URL)
    button = capture.get_by_role("button", name="预览收藏")
    expect(button).to_be_focused()
    button.press("Enter")
    heading = capture.get_by_role("heading", name="核对收藏内容")
    expect(heading).to_be_focused()
    expect(capture.locator("#excerpt")).to_have_text(PASSAGE)
    assert NEIGHBOR not in capture.locator("main").inner_text()
    assert capture.evaluate("document.documentElement.scrollWidth <= innerWidth")
    screenshot(capture, "selection-320")
    capture.keyboard.press("Tab")
    expect(capture.locator("#source")).to_be_focused()
    capture.keyboard.press("Tab")
    save = capture.get_by_role("button", name="存入稍后读")
    expect(save).to_be_focused()
    save.press("Enter")
    expect(capture.get_by_role("link", name="离线阅读")).to_be_focused()
    # Leave the external article and block its origin in the actual reader.
    capture.route(URL, lambda r: pytest.fail("离线阅读请求了来源网页"))
    source.goto("about:blank")
    capture.get_by_role("link", name="稍后读", exact=True).click()
    capture.get_by_role("link", name="港湾手记", exact=False).click()
    expect(capture.get_by_role("link", name="网页选段 · 打开来源网页")).to_have_attribute("href", URL)
    capture.locator("#read-btn").click()
    body = capture.locator("#paper .body")
    expect(body).to_contain_text(PASSAGE)
    expect(body).to_contain_text(URL)
    expect(body).not_to_contain_text(NEIGHBOR)
    capture.reload()
    expect(body).to_contain_text(PASSAGE)
    assert not errors


def test_link_share_explicit_article_error_and_retry(libraries, reader_browser, monkeypatch):
    _, use = libraries
    use("link")
    base, page = reader_browser
    page.goto(base + "/web-capture?url=https%3A%2F%2Ffield.example%2Fserial%3Fid%3D2")
    expect(page.get_by_label("保存范围")).to_have_value("link")
    calls = []
    state = ["offline"]
    @contextmanager
    def resource(url, limit, seconds, *, include_charset):
        calls.append(url)
        if state[0] == "offline":
            raise opds.CatalogUnavailable("离线")
        markup = "<html><head><title>港湾记录</title></head><body><nav>网站导航</nav>"
        if state[0] == "article":
            markup += "<article><p>" + PASSAGE + "</p><p>" + NEIGHBOR + "</p></article>"
        yield url, "text/html; charset=utf-8", BytesIO((markup + "</body></html>").encode())
    monkeypatch.setattr(opds, "resource", resource)
    preview = page.get_by_role("button", name="预览收藏")
    preview.click()
    expect(page.locator("#range")).to_contain_text("仅链接 · 未保存正文")
    assert not calls
    link_form = page.url
    page.get_by_role("button", name="存入稍后读").click()
    page.get_by_role("link", name="离线阅读").click()
    body = page.locator("#paper .body")
    expect(body).to_contain_text("仅链接")
    expect(body).to_contain_text(URL)
    expect(body).not_to_contain_text(PASSAGE)
    assert not calls
    page.goto(link_form)
    preview.click()
    page.get_by_role("button", name="返回编辑").click()
    mode = page.get_by_label("保存范围")
    expect(mode).to_be_focused()
    mode.select_option("article")
    preview.click()
    expect(page.get_by_role("status")).to_contain_text("网络")
    state[0] = "empty"
    preview.click()
    expect(page.get_by_role("status")).to_contain_text("没有可保存")
    expect(page.get_by_label("来源网址")).to_have_value(URL)
    state[0] = "article"
    preview.click()
    expect(page.locator("#excerpt")).to_have_text(PASSAGE + "\n\n" + NEIGHBOR)
    assert "网站导航" not in page.locator("#preview").inner_text()
    state[0] = "offline"
    page.get_by_role("button", name="存入稍后读").click()
    page.get_by_role("link", name="离线阅读").click()
    expect(page.locator("#paper .body")).to_contain_text(NEIGHBOR)
    assert calls == [URL] * 3


def test_same_url_changed_article_preserves_both_in_ui(libraries, reader_browser):
    _, use = libraries
    use("versions")
    base, page = reader_browser
    keys = []
    for text, version_message in [(PASSAGE, ""), (PASSAGE, "复用已有版本"), (NEIGHBOR, "另存为新版本")]:
        page.goto(base + "/web-capture")
        page.get_by_label("来源网址").fill(URL)
        page.get_by_label("标题（可选）").fill("连载实录")
        page.get_by_label("保存范围").select_option("selection")
        page.get_by_label("保存的文字").fill(text)
        page.get_by_role("button", name="预览收藏").click()
        expect(page.locator("#excerpt")).to_have_text(text)
        if version_message:
            expect(page.locator("#versions")).to_contain_text(version_message)
        page.get_by_role("button", name="存入稍后读").click()
        read = page.get_by_role("link", name="离线阅读")
        expect(read).to_be_visible()
        keys.append(read.get_attribute("href"))
    assert keys[0] == keys[1] and keys[0] != keys[2]
    for href, yes, no in [(keys[0], PASSAGE, NEIGHBOR), (keys[2], NEIGHBOR, PASSAGE)]:
        page.goto(base + href)
        expect(page.locator("#paper .body")).to_contain_text(yes)
        expect(page.locator("#paper .body")).not_to_contain_text(no)


def test_bookmark_and_url_preserve_verse_and_preformatted_text(libraries, reader_browser, monkeypatch):
    client, use = libraries
    use("formatted")
    base, source = reader_browser
    source.goto(base + "/web-capture")
    code = source.locator("#bookmark").get_attribute("href")
    body = """<article><h1>潮位表<a class="headerlink" href="#t">¶</a></h1>
    <p>河道<strong>现场</strong>记录。</p><p>潮起<br>潮落</p>
    <pre>早潮
  <span>09:15</span>  +0.6 m

晚潮<br>  19:20  −0.4 m</pre></article><article><p>次日复测。</p></article>"""
    expected = "潮位表\n\n河道现场记录。\n\n潮起\n潮落\n\n早潮\n  09:15  +0.6 m\n\n晚潮\n  19:20  −0.4 m\n\n次日复测。"
    document = (f'<meta charset="utf-8"><a id="tool" href="{escape(code, quote=True)}">存到阅读器</a>'
                + body)
    source.route(URL, lambda route: route.fulfill(content_type="text/html; charset=utf-8", body=document))
    source.goto(URL)
    with source.expect_popup() as opened:
        source.locator("#tool").click()
    capture = opened.value
    expect(capture.get_by_label("保存的文字")).to_have_value(expected)
    capture.get_by_role("button", name="预览收藏").click()
    expect(capture.locator("#excerpt")).to_have_text(expected, use_inner_text=False)

    @contextmanager
    def publisher(*args, **kwargs):
        yield URL, "text/html; charset=utf-8", BytesIO(("<html>" + body + "</html>").encode())
    monkeypatch.setattr(opds, "resource", publisher)
    fetched = client.post("/api/web-captures/preview", json={"scope": "article", "url": URL})
    assert fetched.status_code == 200 and fetched.json["text"] == expected
    capture.close()
