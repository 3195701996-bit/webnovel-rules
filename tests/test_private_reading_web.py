"""Real reader entry, private chapter turns, late saves and ordinary resume."""
import hashlib
import time
from uuid import uuid4
from io import BytesIO
from zipfile import ZipFile

from PIL import Image
from playwright.sync_api import expect

from novel_reader_controls import open_chapter_steps, reveal_reader_tools
from novel_detail_web_actions import open_novel_tools
from test_book_transfer import libraries as libraries
from test_manga_auto_read import chart


def manga_archive():
    raw = BytesIO()
    with ZipFile(raw, "w") as book:
        for index, chapter in enumerate(("01 Coast","02 Island","03 Strait")):
            for page in range(3):
                book.writestr(f"{chapter}/{page}.png", chart(index * 3 + page))
    return raw.getvalue()


def snapshots(root):
    # Include existing stores as bytes and catch creation of previously absent stores.
    names = {"_history.json", "book_progress.json", "_recap.sqlite3", "book-activity.sqlite3",
             "reading-stats.sqlite3", "_favorites.json"}
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.name in names}


def note_requests(page):
    posts, errors = [], []
    page.on("request", lambda req: posts.append(req.url) if req.method != "GET" and not req.url.endswith("/api/content-advisories/evaluate") else None)
    page.on("pageerror", lambda e: errors.append(str(e)))
    return posts, errors


def open_private(page, kind):
    if kind == "novel":
        open_novel_tools(page)
    else:
        page.get_by_role("button", name="更多操作", exact=True).click()
    page.get_by_role("link", name="无痕阅读", exact=True).click()
    expect(page.locator("#work-parent")).to_have_attribute("aria-label", "退出无痕阅读")


def reveal_manga(page):
    if "hidden" in page.locator("#reader-top").get_attribute("class").split():
        size = page.viewport_size
        page.mouse.click(size["width"] / 2, size["height"] / 2)
    expect(page.locator("#reader-top")).not_to_have_class("reader-top hidden")


def novel_fixture(client):
    text = "\n".join(f"第{i}章 航段{i}\n" + "\n".join(f"海图第{p}段，记录连续可见的灯标。" * 4 for p in range(60))
                     for i in (1,2,3))
    key = client.post("/api/books/import?filename=航路.txt", data=text.encode()).json["key"]
    url = "/api/books/" + key
    chapters = client.get(url).json["chapters"]
    def save(index, pct):
        row = chapters[index-1]
        assert client.post(url+"/progress", json=dict(idx=index,pct=pct,chapter_url=row["url"],name=row["name"])).json["ok"]
    save(1, 38)
    current = client.get(url + "/chapter/1").json
    assert client.post(url + "/recap/passages", json=dict(chapter_url=current["url"], revision=current["revision"],
                       passages=[dict(paragraph=0, start=0, end=4)])).json["ok"]
    now = int(time.time() * 1000)
    assert client.post("/api/book-activity/sessions", json=dict(kind="novel", key=key, session_id=str(uuid4()),
                       mode="read", at_ms=now)).json["ok"]
    assert client.post("/api/reading-stats/intervals", json={"intervals":[dict(id="ordinary",kind="novel",
                       start_ms=now-60000,end_ms=now-2000)]}).json["ok"]
    return key, chapters


def test_novel_private_exact_exit_resume_and_parallel_update(libraries, reader_browser, tmp_path):
    client, use = libraries
    root = use("novel")
    base, page = reader_browser
    page.set_default_timeout(7000)
    page.set_viewport_size({"width":390,"height":844})
    key, chapters = novel_fixture(client)
    before = snapshots(root)
    detail = base + "/novel_detail?catalog=local&key=" + key + "&from=downloaded#catalog-label"
    page.goto(detail)
    stale = '{"idx":3,"pct":91}'
    storage_key = "reader:" + key
    page.evaluate("([key,value]) => localStorage.setItem(key,value)", [storage_key,stale])
    posts, errors = note_requests(page)
    open_private(page, "novel")
    expect(page.locator("#paper h1")).to_have_text(chapters[0]["name"])
    page.wait_for_function("Math.abs(readerLayout.progress()-38)<3")
    open_chapter_steps(page)
    page.locator("#m-next").click()
    expect(page.locator("#paper h1")).to_have_text(chapters[1]["name"])
    page.evaluate("scrollTo(0, document.documentElement.scrollHeight)")
    page.wait_for_timeout(1800)  # exceed ordinary progress debounce and recap dwell
    reveal_reader_tools(page)
    page.screenshot(path=tmp_path/"novel-private.png")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.reload()
    expect(page.locator("#work-parent")).to_have_attribute("aria-label", "退出无痕阅读")
    expect(page.locator("#paper h1")).to_have_text(chapters[0]["name"])
    reveal_reader_tools(page)
    page.get_by_role("link", name="退出无痕阅读").click()
    expect(page).to_have_url(detail)
    assert snapshots(root) == before
    assert page.evaluate("key => localStorage.getItem(key)", storage_key) == stale
    assert not posts and not errors, (posts, errors)
    # A normal writer advances while a second private session is open.
    open_private(page, "novel")
    expect(page.locator("#paper h1")).to_have_text(chapters[0]["name"])
    with page.expect_popup() as popup:
        page.evaluate("window.open('about:blank') !== null")
    normal = popup.value
    normal.set_default_timeout(7000)
    try:
        normal.goto(base + "/reader/" + key + "?catalog=local&ch=3")
        expect(normal.locator("#paper h1")).to_have_text(chapters[2]["name"])
        def advanced_position(response):
            return (response.url.endswith("/progress") and response.request.method == "POST" and
                    response.request.post_data_json["idx"] == 3 and response.request.post_data_json["pct"] == 63)
        with normal.expect_response(advanced_position) as saved:
            normal.evaluate("readerLayout.seek(63)")
        assert saved.value.json()["ok"]
        advanced = (root / "book_progress.json").read_bytes()
        page.go_back()
        expect(page).to_have_url(detail)
        assert (root / "book_progress.json").read_bytes() == advanced and not posts
    finally:
        normal.close()
    page.locator("#read-btn").click()
    expect(page.locator("#paper h1")).to_have_text(chapters[2]["name"])
    page.wait_for_function("Math.abs(readerLayout.progress()-63)<3")
    assert not page.locator(".private-indicator").count()
    open_chapter_steps(page)
    with page.expect_response(lambda r: r.url.endswith("/progress") and r.request.method=="POST" and
                              r.request.post_data_json["idx"] == 2) as response:
        page.locator("#m-prev").click()
    assert response.value.ok and not errors
    print("novel private exit SHA256", before, "ordinary resume", chapters[2]["name"], "63%")


def test_manga_private_read_set_refresh_and_ordinary_page(libraries, reader_browser, tmp_path):
    client, use = libraries
    root = use("manga")
    base, page = reader_browser
    page.set_default_timeout(7000)
    page.set_viewport_size({"width":1160,"height":820})
    key = client.post("/api/manga/import?filename=海图.cbz", data=manga_archive()).json["key"]
    source = "local_cbz"
    catalog = client.get(f"/api/manga/{source}/{key}?catalog=local").json
    chapters = catalog["chapters"]
    assert len(chapters) == 3
    def save(index, pg):
        row = chapters[index]
        body = dict(source=source, comic_id=key, chapter_id=row["id"],chapter_label=row["name"],
                    pos=row["name"]+" P"+str(pg),idx=index,title="海图")
        assert client.post("/api/manga/history", json=body).json["ok"]
    save(0,2)
    before = snapshots(root)
    detail = base + f"/manga_detail?source={source}&id={key}&catalog=local&from=downloaded#chapters"
    page.goto(detail)
    posts, errors = note_requests(page)
    open_private(page, "manga")
    page.wait_for_function("window._curImgs?.length === 3 && [...document.querySelectorAll('#stage img')].some(i=>i.naturalWidth)")
    page.get_by_role("button", name="下一话", exact=False).click()
    expect(page.locator("#reader-chapter-label")).to_have_text(chapters[1]["name"])
    page.reload()
    expect(page.locator("#work-parent")).to_have_attribute("aria-label", "退出无痕阅读")
    expect(page.locator("#reader-chapter-label")).to_have_text(chapters[1]["name"])
    page.wait_for_function("[...document.querySelectorAll('#stage img')].some(i=>i.naturalWidth)")
    first_image = page.locator("#stage img").first
    first_image.scroll_into_view_if_needed()
    first_image.evaluate("image => image.decode()")
    page.context.set_offline(True)
    try:
        first_image.evaluate("image => image.scrollIntoView({block: 'center'})")
        page.wait_for_function("!navigator.onLine")
    finally:
        page.context.set_offline(False)
    page.wait_for_function("navigator.onLine")
    reveal_manga(page)
    page.wait_for_function("document.querySelector('#reader-top').getBoundingClientRect().top >= -0.5")
    capture = tmp_path / "manga-private.png"
    page.screenshot(path=capture)
    with Image.open(capture) as shot:
        paper = (231, 238, 234)  # background of the synthetic survey chart
        colors = shot.convert("RGB").getcolors(shot.width * shot.height)
        assert any(color == paper and count > shot.width * shot.height // 20 for count, color in colors)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.get_by_role("link", name="退出无痕阅读").click()
    expect(page).to_have_url(detail)
    assert snapshots(root) == before and not posts and not errors, (posts,errors)
    entry = client.get("/api/manga/history").json["history"][0]
    assert entry["pos"].endswith(" P2") and entry["read_chapter_ids"] == [chapters[0]["id"]]
    if page.locator("#detail-more").is_visible():
        page.locator("#detail-more").get_by_role("button",name="关闭",exact=True).click()
    page.locator("#continue-btn").click()
    expect(page.locator("#reader-chapter-label")).to_have_text(chapters[0]["name"])
    page.wait_for_function("window._curImgs?.length === 3 && (settings.mode === 'scroll' ? currentPage() : _pageIdx+1) === 2")
    with page.expect_response(lambda r: r.url.endswith("/api/manga/history") and r.request.method=="POST"
                              and r.request.post_data_json["chapter_id"]==chapters[1]["id"]) as response:
        page.get_by_role("button",name="下一话",exact=False).click()
    assert response.value.ok and not errors
    entry = client.get("/api/manga/history").json["history"][0]
    assert set(entry["read_chapter_ids"]) == {row["id"] for row in chapters[:2]}
    print("manga private exit SHA256",before,"restored P2; second chapter recorded only on ordinary entry")


def test_private_direct_entry_without_history_ignores_another_edition(libraries, reader_browser):
    client, use = libraries
    root = use("new")
    base, page = reader_browser
    key = client.post("/api/books/import?filename=新航段.txt", data="第1章 出发\n清晨离港。".encode()).json["key"]
    before = snapshots(root)
    posts, errors = note_requests(page)
    page.goto(f"{base}/reader/{key}?private=1&catalog=local#from=%2Fnovel_detail%3Fkey%3Dother")
    expect(page.locator("#paper h1")).to_contain_text("出发")
    reveal_reader_tools(page)
    exit_link = page.get_by_role("link", name="退出无痕阅读")
    expect(exit_link).to_have_attribute("href", f"{base}/novel_detail?key={key}&catalog=local")
    exit_link.click()
    expect(page).to_have_url(f"{base}/novel_detail?key={key}&catalog=local")
    assert snapshots(root) == before and not posts and not errors
    assert page.evaluate("key => localStorage.getItem('reader:' + key)", key) is None
