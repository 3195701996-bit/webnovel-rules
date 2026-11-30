"""Cross-work duplicate review using browser automation and an isolated on-disk survey library."""

import hashlib
import json
import re
from contextlib import contextmanager
from io import BytesIO
from threading import Event
from urllib.parse import parse_qs, urlsplit
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw

from engine.app_utils import book_key_of, cache_key_of

expect = pytest.importorskip("playwright.sync_api").expect

API = "/api/library/duplicates"
CHAPTER = "第一章 测站复核"
TEXT = (CHAPTER + "\n沿海堤布设三个测站，复核高程与闭合差。\n").encode()


def downloaded_edition(books, source, title):
    """A completed download with its chapter cache and an already-merged TXT."""
    url = f"https://survey.example/{source}/baseline"
    folder = books / book_key_of(source, url)
    folder.mkdir(parents=True)
    state = {
        "book": {"name": title, "source_uid": source, "book_url": url},
        "chapters": [{"name": CHAPTER, "url": url}],
        "completed": [url],
    }
    (folder / "_state.json").write_text(json.dumps(state), encoding="utf-8")
    (folder / (cache_key_of(url) + ".cache")).write_bytes(TEXT)
    (folder / "book.txt").write_bytes(TEXT)
    return folder / "book.txt"


def chart(station):
    image = Image.new("RGB", (284, 128), "#faf9ee")
    draw = ImageDraw.Draw(image)
    for x in range(10, 284, 20):
        draw.line((x, 18, x, 118), fill="#c8d9cb")
    draw.line(
        [(10, 99), (62, 66), (140, 40 + station * 10), (240, 88)],
        fill="#285f73",
        width=3,
    )
    draw.text((12, 5), f"Coastal traverse / station {station}", fill="#21444f")
    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def import_atlas(client, title, chapter, pages):
    buffer = BytesIO()
    with ZipFile(buffer, "w") as archive:
        for number, image in enumerate(pages, 1):
            archive.writestr(f"{chapter}/{number:03d}.png", image)
    response = client.post(
        "/api/manga/import",
        query_string={"filename": title + ".cbz"},
        data=buffer.getvalue(),
    )
    assert response.status_code == 201, response.data
    return response.json["key"]


@pytest.fixture
def library(isolated_comic_library, reader_browser, monkeypatch):
    from server import novel_api, state

    client, root = isolated_comic_library
    for module in (state, novel_api):
        monkeypatch.setattr(module, "BOOKS_DIR", str(root / "books"))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(root / "progress.json"))
    base, page = reader_browser
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on(
        "console", lambda msg: errors.append(msg.text) if msg.type == "error" else None
    )
    scans = []
    page.on(
        "request",
        lambda req: (
            scans.append((req.method, parse_qs(urlsplit(req.url).query)))
            if urlsplit(req.url).path == API
            else None
        ),
    )
    page.set_default_timeout(5000)
    yield client, root, base, page, scans
    assert not errors


def open_scanner(base, page):
    page.goto(base + "/library")
    page.get_by_role("link", name="跨作品查重").click()
    expect(page).to_have_title("跨作品查重 · 我的书架")
    expect(page.get_by_role("heading", level=1)).to_have_text("跨作品查重")


def scan(page, label="开始扫描"):
    page.get_by_role("button", name=label, exact=True).click()
    expect(page.get_by_role("button", name="重新扫描")).to_be_visible()


def test_whole_files_compiled_and_imported_have_real_work_destinations(
    library, tmp_path
):
    client, root, base, page, scans = library
    books = root / "books"
    first = downloaded_edition(books, "survey_沿岸", "沿岸测量·春季卷")
    second = downloaded_edition(books, "survey_港湾", "港湾测量·复核卷")
    raw = client.post(
        "/api/books/import", query_string={"filename": "测绘底稿.txt"}, data=TEXT
    )
    assert raw.status_code == 201
    imported = books / raw.json["key"] / "original.txt"
    open_scanner(base, page)
    assert not scans
    scan(page)
    expect(page.get_by_role("status")).to_contain_text("发现 1 组")
    group = page.locator("details")
    expect(group.locator("summary")).to_contain_text("3 部作品（3 处）")
    expect(group.locator("article").filter(has_text="已生成 TXT")).to_have_count(2)
    expect(group.locator("article").filter(has_text="导入原件")).to_have_count(1)
    expect(group.locator("article").filter(has_text="book.txt")).to_have_count(2)
    for source in ("survey_沿岸", "survey_港湾"):
        expect(group.get_by_text(f"书源 · {source}", exact=True)).to_be_visible()
    expect(group.locator("img")).to_have_count(0)
    for key, title in (
        (first.parent.name, "沿岸测量·春季卷"),
        (second.parent.name, "港湾测量·复核卷"),
        (raw.json["key"], "测绘底稿"),
    ):
        href = group.get_by_role("link", name=title, exact=True).get_attribute("href")
        assert urlsplit(href).path == "/novel_detail" and parse_qs(
            urlsplit(href).query
        )["key"] == [key]
    page.screenshot(path=tmp_path / "whole-files-desktop.png")
    page.get_by_role("radio", name="漫画内页").check()
    expect(page.locator("#results")).to_be_hidden()
    scan(page)
    expect(page.get_by_role("status")).to_contain_text("未发现跨作品重复")
    page.get_by_role("radio", name="整书文件").check()
    scan(page)
    group.get_by_role("link", name="沿岸测量·春季卷").click()
    expect(page.locator("#chap-list")).to_contain_text(CHAPTER)
    assert parse_qs(urlsplit(page.url).query)["key"] == [first.parent.name]
    assert scans == [
        ("GET", {"kind": [kind]}) for kind in ("originals", "pages", "originals")
    ]
    assert [path.read_bytes() for path in (first, second, imported)] == [TEXT] * 3


def test_page_chunks_previews_navigation_and_single_book_tool_at_320(
    library, tmp_path, monkeypatch
):
    client, _, base, page, scans = library
    common, control, private = (chart(i) for i in range(3))
    east, west = "东岸测量图册", "西岸测量图册"
    east_chapter, west_chapter = "东岸基准网", "西岸控制线"
    east_key = import_atlas(
        client, east, east_chapter, [common] * 41 + [control, private, private]
    )
    west_key = import_atlas(client, west, west_chapter, [control, common])
    page.set_viewport_size({"width": 320, "height": 780})
    open_scanner(base, page)
    scan(page)
    expect(page.get_by_role("status")).to_contain_text("未发现跨作品重复")
    page.get_by_role("radio", name="漫画内页").check()
    assert scans == [("GET", {"kind": ["originals"]})]
    frames = []
    with observe_stream(monkeypatch, frames.append):
        scan(page)
    expect(page.get_by_role("status")).to_contain_text("发现 2 组")
    expect(page.get_by_role("heading", name="漫画内页 · 匹配结果")).to_be_visible()
    chunks = [row for row in frames if row["event"] == "match"]
    assert chunks and all(0 < len(row["locations"]) <= 40 for row in chunks)
    for png, total in ((common, 42), (control, 2)):
        digest = hashlib.sha256(png).hexdigest()
        assert (
            sum(len(row["locations"]) for row in chunks if row["digest"] == digest)
            == total
        )
    groups = page.locator("details")
    expect(groups).to_have_count(2)
    for size, png in ((42, common), (2, control)):
        group = groups.filter(
            has=page.locator("summary", has_text=f"2 部作品（{size} 处）")
        )
        if not group.evaluate("el => el.open"):
            group.locator("summary").press("Enter")
        image = group.get_by_role("img", name="相同内页预览")
        expect(image).to_be_visible()
        page.wait_for_function(
            "el => el.complete && el.naturalWidth === 284", arg=image.element_handle()
        )
        assert page.request.get(image.evaluate("img => img.currentSrc")).body() == png
        for title, key, chapter, numbers in (
            (east, east_key, east_chapter, range(1, 42) if size == 42 else [42]),
            (west, west_key, west_chapter, [2] if size == 42 else [1]),
        ):
            work = group.locator("article").filter(
                has=page.get_by_role("link", name=title, exact=True)
            )
            expect(work.locator(".meta")).to_have_text("本地 CBZ")
            choices = work.get_by_role("group", name=chapter + " · 选择预览页")
            buttons = choices.get_by_role("button")
            if len(numbers) > 40:
                expect(buttons).to_have_count(20)
                more = work.get_by_role("button", name=re.compile("显示更多页码"))
                more.click()
                expect(buttons).to_have_count(40)
                more.click()
            assert set(buttons.all_text_contents()) == {f"第 {i} 页" for i in numbers}
            selected = choices.get_by_role(
                "button", name=f"第 {numbers[-1]} 页", exact=True
            )
            selected.click()
            expect(selected).to_have_attribute("aria-pressed", "true")
            expect(group.locator("figcaption")).to_contain_text(
                f"《{title}》{chapter} · 第 {numbers[-1]} 页"
            )
            image_url = image.evaluate("img => img.src")
            assert key in image_url and urlsplit(image_url).path.endswith(
                "/img/" + str(numbers[-1] - 1)
            )
            assert page.request.get(image_url).body() == png
            back = group.get_by_role("button", name="返回所选页码")
            expect(back).to_be_focused()
            expect(image).to_be_in_viewport(ratio=1)
            back.press("Enter")
            expect(selected).to_be_focused()
            href = work.get_by_role("link").get_attribute("href")
            assert urlsplit(href).path == "/manga_detail"
            assert parse_qs(urlsplit(href).query) == {
                "source": ["local_cbz"],
                "id": [key],
                "title": [title],
                "catalog": ["local"],
            }
    assert page.evaluate("""() => [...document.querySelectorAll('main *')].filter(e => e.getClientRects().length)
        .every(e => e.getBoundingClientRect().right <= innerWidth + 1 && e.getBoundingClientRect().left >= -1)""")
    page.evaluate("scrollTo(0, 0)")
    page.screenshot(path=tmp_path / "duplicate-pages-320.png")
    # Open a matched edition and exercise its independent one-book scan too.
    page.get_by_role("link", name=east, exact=True).first.click()
    expect(page.locator("#chapters")).to_contain_text(east_chapter)
    assert parse_qs(urlsplit(page.url).query)["id"] == [east_key]
    page.get_by_role("button", name="更多操作").click()
    page.get_by_role("button", name="核对本地重复页").click()
    expect(page.get_by_role("dialog").get_by_role("status")).to_contain_text(
        "发现 2 组"
    )
    assert scans == [("GET", {"kind": ["originals"]}), ("GET", {"kind": ["pages"]})]


@contextmanager
def observe_stream(monkeypatch, after_frame):
    """Observe the response the browser actually consumes, preserving SSE lifecycle."""
    from app import app

    endpoint, _ = app.url_map.bind("localhost").match(API, method="GET")
    original = app.view_functions[endpoint]
    closed = Event()

    def observed():
        response = original()
        frames = response.response

        def events():
            try:
                for frame in frames:
                    yield frame
                    payload = frame.decode() if isinstance(frame, bytes) else frame
                    if payload.startswith("data:"):
                        after_frame(json.loads(payload.removeprefix("data:").strip()))
            finally:
                frames.close()
                closed.set()

        response.response = events()
        return response

    with monkeypatch.context() as patch:
        patch.setitem(app.view_functions, endpoint, observed)
        yield closed


def test_progress_cancel_scope_switch_error_and_retry(library, monkeypatch):
    client, _, base, page, scans = library
    open_scanner(base, page)
    status = page.get_by_role("status")
    # Briefly hold each real progress frame so even an empty disk is cancellable.
    inventory_gate, compare_gate = Event(), Event()

    def pace(row):
        if row["event"] == "inventory":
            inventory_gate.wait(10)
        elif row["event"] == "compare":
            compare_gate.wait(10)

    with observe_stream(monkeypatch, pace) as closed:
        try:
            page.get_by_role("button", name="开始扫描").press("Enter")
            expect(status).to_contain_text("正在清点，已找到")
            inventory_gate.set()
            expect(status).to_contain_text("正在比对")
            page.get_by_role("button", name="取消扫描").press("Enter")
            expect(status).to_have_text("已取消扫描。")
            expect(page.get_by_role("button", name="重新扫描")).to_be_focused()
        finally:
            inventory_gate.set()
            compare_gate.set()
    assert closed.wait(5), "cancelled scan did not close"
    expect(page.locator("#results")).to_be_hidden()
    page.get_by_role("radio", name="漫画内页").check()
    assert len(scans) == 1
    # Two open real streams occupy the scanner slots until their responses close.
    # The browser receives the server's recoverable error, then retries normally.
    with (
        client.get(API + "?kind=pages", buffered=False) as first,
        client.get(API + "?kind=originals", buffered=False) as second,
    ):
        for response in (first, second):
            assert b"inventory" in next(iter(response.response))
        page.get_by_role("button", name="开始扫描").click()
        expect(status).to_contain_text("另有核对正在进行")
        expect(page.locator("#results")).to_be_hidden()
    scan(page, "重试扫描")
    expect(status).to_contain_text("共 0 项")
    expect(status).to_contain_text("未发现跨作品重复")
    assert scans == [
        ("GET", {"kind": [kind]}) for kind in ("originals", "pages", "pages")
    ]


def test_replaced_page_rejects_old_digest_and_rescan_updates_positions(
    isolated_comic_library, reader_browser
):
    client, root = isolated_comic_library
    base, page = reader_browser
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    shared = chart(1)
    import_atlas(client, "水准路线总图", "原测路线", [shared, shared])
    title, chapter = "水准路线复测图", "复测路线"
    key = import_atlas(client, title, chapter, [shared, shared])
    location = client.get(f"/api/manga/local_cbz/{key}?catalog=local").json["chapters"][
        0
    ]["id"]
    local = root / "downloads" / "local_cbz" / key / location / "0001.png"
    assert local.read_bytes() == shared
    open_scanner(base, page)
    page.get_by_role("radio", name="漫画内页").check()
    scan(page)
    group = page.locator("details")
    expect(group.locator("summary")).to_contain_text("2 部作品（4 处）")
    work = group.locator("article").filter(has=page.get_by_role("link", name=title))
    # Page two was inventoried, but has not been previewed. Replace only the
    # temporary extracted fixture, leaving its imported archive untouched.
    local.write_bytes(chart(2))
    old_digest = hashlib.sha256(shared).hexdigest()
    with page.expect_response(
        lambda resp: (
            key in urlsplit(resp.url).path
            and urlsplit(resp.url).path.endswith("/img/1")
            and parse_qs(urlsplit(resp.url).query).get("sha256") == [old_digest]
        )
    ) as rejected:
        work.get_by_role("button", name="第 2 页").click()
    assert rejected.value.status == 409
    expect(group.locator("figure img")).to_be_hidden()
    expect(group.locator("figcaption")).to_contain_text(
        "文件可能已变化或移走，请重新扫描"
    )
    work.get_by_role("button", name="第 1 页").click()
    expect(group.get_by_role("img")).to_be_visible()
    scan(page, "重新扫描")
    expect(group.locator("summary")).to_contain_text("2 部作品（3 处）")
    expect(work.get_by_role("button", name="第 1 页")).to_be_visible()
    expect(work.get_by_role("button", name="第 2 页")).to_have_count(0)
    assert not errors
