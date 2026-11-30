"""Read private engineering bulletins through Chrome and the real Flask RSS routes."""
from contextlib import contextmanager
from io import BytesIO
from urllib.parse import urlsplit

import pytest

expect = pytest.importorskip("playwright.sync_api").expect

RSS_URL = "https://engineering.example/reliability.xml"
ATOM_URL = "https://engineering.example/metrology.atom"
ATOM_FINAL = "https://bulletins.example/plant/metrology.atom"
RSS_TITLE = "设备可靠性通报"
ATOM_TITLE = "计量工程通报"


def rss_document(count):
    items = "".join(f"""
      <item><guid isPermaLink="false">pump-{n}</guid><title>泵组巡检记录 {n:02d}</title>
        <author>可靠性工程组</author><link>https://engineering.example/reports/pump-{n}</link>
        <description><![CDATA[<p>联轴器已完成对中测量。</p><p>复核振动频谱后安排下次巡检。</p>
          <img src="https://metrics.example/pixel.gif">]]></description></item>""" for n in range(1, count + 1))
    return f'<rss version="2.0"><channel><title>{RSS_TITLE}</title>{items}</channel></rss>'.encode()


ATOM = f"""<feed xmlns="http://www.w3.org/2005/Atom"><title>{ATOM_TITLE}</title>
  <entry><id>urn:gauge:reference</id><title>压力计校准复核</title><updated>2026-11-17T10:00:00Z</updated>
    <author><name>仪表工程组</name></author><link href="reference/calibration"/>
    <content type="text">记录标志位 &lt;reference&gt;。

复核校准证书和不确定度。</content></entry></feed>""".encode()


@pytest.fixture
def bulletins(reader_browser, tmp_path, monkeypatch):
    from engine import rss
    from server import state

    base, page = reader_browser
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    documents = {
        RSS_URL: (RSS_URL, "application/rss+xml", rss_document(65)),
        ATOM_URL: (ATOM_FINAL, "application/atom+xml", ATOM),
    }
    upstream = []
    external = []
    errors = []

    @contextmanager
    def resource(url, limit, seconds):
        upstream.append(url)
        final_url, mime, body = documents[url]
        with BytesIO(body) as stream:
            yield final_url, mime, stream

    monkeypatch.setattr(rss, "resource", resource)
    page.on("request", lambda req: external.append(req.url)
            if not req.url.startswith(base + "/") else None)
    page.on("pageerror", lambda err: errors.append(str(err)))

    def console(message):
        if message.type not in ("error", "warning"):
            return
        if message.location["url"].endswith("/refresh") and "502" in message.text:
            return  # The mobile test explicitly exercises this HTTP response.
        errors.append(message.text)

    page.on("console", console)
    # Observe the DOM at the instant the app sends a read mark, before the
    # server can acknowledge it. No browser API response is substituted.
    page.add_init_script("""
        window.marks = [];
        const fetchResource = window.fetch;
        window.fetch = function(url, options) {
          if (String(url).endsWith('/read')) {
            const body = document.querySelector('article .body');
            window.marks.push({rendered: !!body?.getBoundingClientRect().height,
                               text: body?.innerText, read: JSON.parse(options.body).read});
          }
          return fetchResource.call(this, url, options);
        };
    """)
    yield base, page, documents, upstream
    assert not external
    assert not errors


def enter(base, page):
    page.goto(base + "/discovery-feed")
    page.get_by_role("link", name="RSS / Atom 订阅").click()
    expect(page).to_have_url(base + "/rss")
    expect(page).to_have_title("RSS / Atom 订阅 · 书架")
    expect(page.get_by_text("还没有订阅。", exact=False)).to_be_visible()


def subscribe(page, url, title):
    page.get_by_label("RSS / Atom 地址").fill(url)
    page.get_by_role("button", name="添加订阅").click()
    link = page.get_by_role("link", name=title)
    expect(link).to_be_visible()
    return link


def test_unread_paging_back_and_no_skipped_rows(bulletins, tmp_path):
    base, page, _, upstream = bulletins
    enter(base, page)
    assert upstream == []
    subscribe(page, RSS_URL, RSS_TITLE).click()
    unread = page.get_by_role("checkbox", name="仅看未读")
    unread.check()
    links = page.locator(".rows a")
    more = page.get_by_role("button", name="加载更多")
    expect(links).to_have_count(30)
    more.click()
    expect(links).to_have_count(60)
    assert page.evaluate("marks.length") == 0

    page.evaluate("window.scrollTo({top:0, behavior:'instant'})")
    page.screenshot(path=tmp_path / "desktop-entries.png")
    target = links.nth(44)
    target.evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
    before = page.evaluate("scrollY")
    read_title = target.inner_text()
    assert before > 1000
    target.click()
    expect(page.get_by_role("heading", name=read_title)).to_be_visible()
    expect(page.locator("article .body p")).to_have_text(["联轴器已完成对中测量。", "复核振动频谱后安排下次巡检。"])
    expect(page.get_by_role("button", name="标为未读")).to_be_enabled()
    assert page.evaluate("marks") == [{"rendered": True, "text": page.locator(".body").inner_text(), "read": True}]
    assert not page.locator("article img, article iframe").count()

    page.go_back()
    expect(unread).to_be_checked()
    expect(links).to_have_count(60)
    expect(page.locator(".summary")).to_have_text("64 篇未读 · 共 65 篇")
    assert abs(page.evaluate("scrollY") - before) <= 2
    expect(links.nth(44)).to_be_focused()
    more.click()
    expect(more).to_be_hidden()
    expected = {f"泵组巡检记录 {n:02d}" for n in range(1, 66)} - {read_title}
    assert sorted(links.all_text_contents()) == sorted(expected)
    assert upstream == [RSS_URL]


def test_atom_refresh_cache_toggle_and_delete_on_mobile(bulletins, tmp_path):
    base, page, documents, upstream = bulletins
    page.set_viewport_size({"width": 390, "height": 720})
    enter(base, page)
    subscribe(page, ATOM_URL, ATOM_TITLE)
    subscribe(page, ATOM_URL, ATOM_TITLE)
    expect(page.get_by_role("status")).to_have_text("已订阅此地址")
    page.get_by_role("link", name=ATOM_TITLE).click()
    expect(page.locator(".summary")).to_have_text("1 篇未读 · 共 1 篇")
    page.screenshot(path=tmp_path / "mobile-feed.png")

    refresh = page.get_by_role("button", name="刷新订阅")
    documents[ATOM_URL] = (ATOM_FINAL, "application/atom+xml", b"<feed>")
    with page.expect_response(lambda res: res.url.endswith("/refresh") and res.status == 502):
        refresh.click()
    expect(page.get_by_role("status")).to_contain_text("仍可阅读已缓存的文章")
    page.get_by_role("link", name="压力计校准复核").click()
    expect(page.locator("article .body p")).to_have_text(["记录标志位 <reference>。", "复核校准证书和不确定度。"])
    expect(page.locator("article .meta")).to_contain_text("仪表工程组")
    original = page.get_by_role("link", name="打开原文（新窗口）")
    expect(original).to_have_attribute("href", "https://bulletins.example/plant/reference/calibration")
    expect(original).to_have_attribute("rel", "noopener noreferrer")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    unread = page.get_by_role("button", name="标为未读")
    expect(unread).to_be_enabled()
    page.screenshot(path=tmp_path / "mobile-article.png")
    unread.click()
    expect(page.get_by_role("button", name="标为已读")).to_be_enabled()
    page.get_by_role("link", name="返回文章列表", exact=False).click()
    expect(page.locator(".summary")).to_have_text("1 篇未读 · 共 1 篇")
    documents[ATOM_URL] = (ATOM_FINAL, "application/atom+xml", ATOM)
    refresh.click()
    expect(page.get_by_role("status")).to_have_text("已刷新订阅")
    expect(page.locator(".error")).to_be_empty()

    remove = page.get_by_role("button", name="删除订阅")
    page.once("dialog", lambda dialog: dialog.dismiss())
    remove.click()
    expect(page.get_by_role("link", name="压力计校准复核")).to_be_visible()
    page.once("dialog", lambda dialog: dialog.accept())
    remove.click()
    expect(page.get_by_text("还没有订阅。", exact=False)).to_be_visible()
    page.reload()
    expect(page.get_by_text("还没有订阅。", exact=False)).to_be_visible()
    page.get_by_role("link", name="发现订阅", exact=False).click()
    expect(page).to_have_url(base + "/discovery-feed")
    assert upstream == [ATOM_URL, ATOM_URL, ATOM_URL]


def test_link_only_article_requires_explicit_read_mark(bulletins):
    base, page, documents, _ = bulletins
    feed = f"""<feed xmlns="http://www.w3.org/2005/Atom"><title>{ATOM_TITLE}</title>
      <entry><title>仪表校准证书</title><link href="certificates/gauge"/></entry></feed>"""
    documents[ATOM_URL] = (ATOM_FINAL, "application/atom+xml", feed.encode())
    enter(base, page)
    subscribe(page, ATOM_URL, ATOM_TITLE).click()
    page.get_by_role("link", name="仪表校准证书").click()
    expect(page.get_by_text("此条目没有正文", exact=True)).to_be_visible()
    expect(page.get_by_role("link", name="打开原文（新窗口）")).to_be_visible()
    page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    assert page.evaluate("marks") == []

    page.get_by_role("button", name="标为已读").click()
    expect(page.get_by_role("button", name="标为未读")).to_be_enabled()
    assert page.evaluate("marks.map(mark => mark.read)") == [True]
    page.go_back()
    expect(page.locator(".summary")).to_have_text("0 篇未读 · 共 1 篇")


def test_leaving_before_detail_load_does_not_mark_read(bulletins):
    base, page, _, _ = bulletins
    enter(base, page)
    subscribe(page, ATOM_URL, ATOM_TITLE).click()
    target = page.get_by_role("link", name="压力计校准复核")
    expect(target).to_be_visible()
    held = []
    page.route("**/api/rss/*/entries/*", lambda route: held.append(route))
    with page.expect_request(lambda req: "/entries/" in urlsplit(req.url).path):
        target.click()
    page.get_by_role("link", name="返回文章列表", exact=False).click()
    expect(target).to_be_visible()
    with page.expect_request_finished(lambda req: "/entries/" in urlsplit(req.url).path):
        held[0].continue_()
    expect(page.locator(".summary")).to_have_text("1 篇未读 · 共 1 篇")
    assert page.evaluate("marks") == []


def test_another_reader_marks_a_loaded_row_before_unread_pagination(bulletins):
    base, page, _, _ = bulletins
    enter(base, page)
    subscribe(page, RSS_URL, RSS_TITLE).click()
    page.get_by_role("checkbox", name="仅看未读").check()
    links = page.locator(".rows a")
    expect(links).to_have_count(30)
    first = links.first.inner_text()
    feed, = page.request.get(base + "/api/rss").json()["feeds"]
    entries = f"{base}/api/rss/{feed['id']}/entries"
    item = page.request.get(entries + "?unread=1").json()["items"][0]
    assert item["title"] == first
    assert page.request.post(f"{entries}/{item['id']}/read", data={"read": True}).ok
    more = page.get_by_role("button", name="加载更多")
    more.click()
    expect(links).to_have_count(60)
    more.click()
    expect(links).to_have_count(64)
    assert sorted(links.all_text_contents()) == sorted(
        {f"泵组巡检记录 {n:02d}" for n in range(1, 66)} - {first}
    )
