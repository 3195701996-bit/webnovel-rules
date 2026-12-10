"""Browser and loopback HTTP evidence for the current-chapter image budget."""
from io import BytesIO
import json
from threading import Event
from time import monotonic
from types import SimpleNamespace
from urllib.parse import parse_qs, urlencode, urlsplit

from PIL import Image, ImageDraw
import pytest
from werkzeug.wrappers import Request, Response

expect = pytest.importorskip("playwright.sync_api").expect


@pytest.fixture
def grid(reader_browser, monkeypatch):
    from app import app
    base, page = reader_browser
    prefix = "/api/manga/fixture/grid"
    book = SimpleNamespace(base=base, page=page, chapters="AB", cover="", numbers=list(range(1, 25)), wide=[], rtl=False,
                           held={}, failures=0, manifests=[], lists=[], received=[], images=[], aborted=[],
                           partial=set(), prefix_sent={}, body_finished={}, page_images={})
    errors = []
    art = Image.new("RGB", (300, 400), "#edf3f0")
    draw = ImageDraw.Draw(art)
    for x in range(20, 281, 20):
        draw.line((x, 40, x, 380), fill="#a5b8bf")
    for y in range(40, 381, 20):
        draw.line((20, y, 280, y), fill="#a5b8bf")
    draw.text((20, 12), "CALIBRATION GRID / 20 px", fill="#254753")
    encoded = BytesIO()
    art.save(encoded, format="PNG")

    @Request.application
    def fixture(req):
        if req.path.endswith(("/urls", "/images")):
            book.lists.append(req.full_path)
        if req.path == prefix:
            return Response(json.dumps({"title": "校准网格", "cover": book.cover, "chapters": [{"id": c, "name": c} for c in book.chapters],
                                        "downloaded": list(book.chapters)}), mimetype="application/json")
        if req.path == "/api/manga/history":
            return Response('{"history":[],"ok":true}', mimetype="application/json")
        path = req.path.split("/")
        if path[-1] == "urls":
            ch = path[-2]
            book.manifests.append((ch, req.args.to_dict()))
            if book.failures:
                book.failures -= 1
                return Response('{"error":"temporary fixture error"}', mimetype="application/json")
            local = req.args.get("catalog") == "local"
            return Response(json.dumps({
                "images": [{"url": f"{prefix}/chapter/{ch}/img/{n}" + ("?catalog=local" if local else ""),
                            "local": local} for n in book.numbers],
                "page_numbers": book.numbers, "double_pages": book.wide,
                "page_direction": "rtl" if book.rtl else "ltr",
            }), mimetype="application/json")
        if path[-2] == "img":
            item = (path[-3], int(path[-1]))
            book.received.append(item)
            body = book.page_images.get(item, encoded.getvalue())
            if item in book.partial and book.received.count(item) == 1:
                def chunks():
                    try:
                        yield body[:32]
                        book.prefix_sent[item].set()
                        book.held[item].wait(15)
                        yield body[32:]
                    finally:
                        book.body_finished[item].set()
                return Response(chunks(), mimetype="image/png", headers={"Cache-Control": "no-store", "Content-Length": str(len(body))})
            if item in book.held:
                if item not in book.partial:
                    book.held[item].wait(15)
            return Response(body, mimetype="image/png", headers={"Cache-Control": "no-store"})
        return Response('{"marks":[]}', mimetype="application/json")

    original = app.wsgi_app
    monkeypatch.setattr(app, "wsgi_app", lambda env, respond: (
        fixture if env["PATH_INFO"].startswith("/api/")
        else original)(env, respond))

    def record(request, target):
        parts = urlsplit(request.url)
        if "/img/" in parts.path:
            path = parts.path.split("/")
            target.append((path[-3], int(path[-1])))
            if "catalog=local" in page.url and parse_qs(parts.query).get("catalog") != ["local"]:
                errors.append(f"lost local catalog on {parts.path}")

    page.on("request", lambda request: record(request, book.images))
    page.on("requestfailed", lambda request: record(request, book.aborted))
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)

    def start(mode, depth=None, width=1180, pg=1, local=False, title="校准网格"):
        initial = {"mode": mode}
        if depth is not None:
            initial["prefetchPages"] = depth
        page.add_init_script("localStorage.manga_reader_settings ||= " + json.dumps(json.dumps(initial)))
        page.set_viewport_size({"width": width, "height": 770})
        query = dict(source="fixture", cid="grid", ch=0, pg=pg, title=title)
        if local:
            query["catalog"] = "local"
        page.goto(base + "/manga_reader?" + urlencode(query), wait_until="domcontentloaded")
        expect(page).to_have_title((title or "校准网格") + " · 漫画阅读")
        page.wait_for_function("document.querySelector('#stage img')?.naturalWidth > 0")
    book.start = start
    yield book
    for gate in book.held.values():
        gate.set()
    assert errors == []


def wait_until(page, condition):
    deadline = monotonic() + 5
    while not condition() and monotonic() < deadline:
        page.wait_for_timeout(20)
    assert condition()


def requests(grid, numbers, chapter="A"):
    expected = [(chapter, n) for n in numbers]
    wait_until(grid.page, lambda: len(grid.images) >= len(expected))
    grid.page.evaluate("new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
    grid.page.wait_for_load_state("networkidle")
    assert grid.images == expected
    assert sorted(grid.received) == sorted(expected)
    grid.images.clear()
    grid.received.clear()


def settings(page):
    if "hidden" in page.locator("#reader-top").get_attribute("class").split():
        size = page.viewport_size
        page.mouse.click(size["width"] / 2, size["height"] / 2)
    if not page.locator("#settings-panel").is_visible():
        page.locator("#settings-btn").click()
    return page.get_by_label("本章预读")


def test_default_settings_tail_and_reopen(grid, tmp_path):
    page = grid.page
    grid.start("paged", pg=8)
    requests(grid, [8, 9, 10])
    control = settings(page)
    expect(control).to_have_value("2")
    control.select_option("0")
    page.evaluate("seekReaderProgress(15)")
    requests(grid, [15])
    control.select_option("5")
    requests(grid, range(16, 21))
    control.select_option("10")
    requests(grid, range(21, 25))
    page.screenshot(path=tmp_path / "reader-settings.png")
    # Turning a warmed original into the visible page reuses the same image,
    # even though the fixture explicitly forbids HTTP caching.
    page.evaluate("seekReaderProgress(24)")
    requests(grid, [])
    assert grid.manifests == [("A", {"prefetch": "0"})]
    expect(control).to_be_visible()
    expect(page.locator("#reader-bottom")).to_have_class("reader-bottom")
    page.locator("#pg-next").click(timeout=2000)
    requests(grid, range(1, 12), "B")
    page.reload()
    requests(grid, range(1, 12), "B")
    expect(settings(page)).to_have_value("10")
    assert grid.manifests == [(ch, {"prefetch": "0"}) for ch in "ABB"]


@pytest.mark.parametrize("width,visible", [(390, [4]), (1180, [1, 4])])
def test_spread_originals_rtl_wide_sparse_local_and_retry(grid, width, visible):
    page = grid.page
    grid.numbers = [1, 4, 7, 9, 12, 14, 18, 21, 22]
    grid.rtl = True
    grid.wide = [2]  # Third image is one wide original.
    grid.failures = 1
    grid.start("double", 0, width=width, pg=4, local=True)
    requests(grid, visible)
    expect(page.locator(".page-img")).to_have_count(len(visible))
    assert grid.manifests == [("A", {"catalog": "local", "prefetch": "0"})] * 2
    settings(page).select_option("2")
    requests(grid, [7, 9])
    page.evaluate("flipPage(1)")
    requests(grid, [12])
    expect(page.locator(".page-img")).to_have_count(1)


@pytest.mark.parametrize("width,depth", [(390, 0), (1180, 0), (390, 5), (1180, 2)])
def test_scroll_visible_geometry_and_deep_entry(grid, width, depth):
    grid.start("scroll", depth, width=width, pg=13)
    page = grid.page
    # Independently read the rendered boxes after decoding, including slivers
    # above/below the progress anchor. The PNG matches placeholder geometry.
    visible = page.locator(".img-wrap").evaluate_all("""wraps => wraps.flatMap((w,i) => {
      const r = w.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight ? [i+1] : [];
    })""")
    assert 13 in visible and min(visible) > 1
    requests(grid, [*visible, *range(visible[-1]+1, visible[-1]+1+depth)])
    assert grid.manifests == [("A", {"prefetch": "0"})]


@pytest.mark.parametrize("action", ["scroll", "seek", "mode", "chapter", "disable"])
def test_inflight_window_replacement(grid, action):
    page = grid.page
    # A slow first pair must hold the other eight candidates in the queue.
    grid.held = {("A", n): Event() for n in (2, 3)}
    grid.start("scroll", 10)
    wait_until(page, lambda: ("A", 3) in grid.received)
    assert grid.images == [("A", n) for n in (1, 2, 3)]
    if action == "scroll":
        page.locator('.img-wrap[data-idx="17"]').evaluate("w => w.scrollIntoView({behavior:'instant'})")
    elif action == "seek":
        page.evaluate("seekReaderProgress(18)")
    elif action == "chapter":
        page.evaluate("jumpChapter(1)")
    elif action == "disable":
        settings(page).select_option("0")
    else:
        # Change render mode while the same originals are in flight. A new
        # paged render owns its own window, then immediately jump to page 18.
        page.evaluate("setMode('paged')")
        page.wait_for_selector(".page-img")
        page.evaluate("seekReaderProgress(18)")
    wait_until(page, lambda: all(key in grid.aborted for key in grid.held))
    for gate in grid.held.values():
        gate.set()
    if action != "disable":
        wanted = ("B", 11) if action == "chapter" else ("A", 24)
        wait_until(page, lambda: wanted in grid.received)
    page.wait_for_load_state("networkidle")
    assert not any(ch == "A" and 4 <= n < 17 for ch, n in grid.images)
    if action == "disable":
        assert grid.images == [("A", n) for n in (1, 2, 3)]
    assert [ch for ch, _ in grid.manifests] == (
        ["A", "B"] if action == "chapter" else ["A", "A"] if action == "mode" else ["A"])

def test_detail_only_requests_manifest_after_entering_reader(grid):
    page = grid.page
    page.goto(grid.base + "/manga_detail?source=fixture&id=grid&catalog=local")
    expect(page).to_have_title("校准网格 · 漫画详情")
    page.wait_for_load_state("networkidle")
    assert grid.lists == grid.received == []
    grid.failures = 2
    page.get_by_role("button", name="从头开始", exact=True).click()
    retry = page.get_by_role("link", name="点击重试")
    expect(retry).to_be_visible()
    assert grid.received == []
    retry.click()
    requests(grid, [1, 2, 3])
    assert grid.manifests == [("A", {"catalog": "local", "prefetch": "0"})] * 3


@pytest.mark.parametrize("mode", ["paged", "scroll"])
def test_visible_page_retries_after_cooldown_without_reopening_chapter(grid, monkeypatch, mode):
    from server import manga_api

    monkeypatch.setattr(manga_api, "_IMG_FAIL_COOLDOWN", 2)
    page = grid.page
    grid.start(mode, 0, width=390)
    attempts = []
    broken = True

    def image(route):
        attempts.append(monotonic())
        if broken:
            route.fulfill(content_type="image/png", body=b"incomplete", headers={"Cache-Control": "no-store"})
        else:
            route.continue_()

    page.route("**/chapter/A/img/7*", image)
    page.evaluate("seekReaderProgress(7)")
    button = page.get_by_role("button", name="重试这一页")
    expect(button).to_be_visible(timeout=20_000)
    expect(page.get_by_text("收到的内容无法解码为图片", exact=False)).to_be_visible()
    automatic = 1 if mode == "paged" else 3
    assert len(attempts) == 1 + automatic
    broken = False
    button.click()
    page.wait_for_function("document.getElementById('manga-page-6')?.naturalWidth === 300")
    assert len(attempts) == 2 + automatic
    assert all(b - a >= 1.9 for a, b in zip(attempts, attempts[1:]))
    assert grid.manifests == [("A", {"prefetch": "0"})]


@pytest.mark.parametrize("mode", ["paged", "scroll"])
def test_leaving_chapter_during_image_retry(grid, monkeypatch, mode):
    from server import manga_api

    monkeypatch.setattr(manga_api, "_IMG_FAIL_COOLDOWN", 10)
    grid.numbers = list(range(1, 8))
    page = grid.page
    grid.start(mode, 0, width=390)
    page.clock.install()
    page.route("**/chapter/A/img/7*", lambda route: route.fulfill(content_type="image/png", body=b"incomplete"))
    page.evaluate("seekReaderProgress(7)")
    page.wait_for_function("""() => {
        const image = document.getElementById('manga-page-6');
        return image && (image.dataset.retried === '1' || image.dataset.tries === '1');
    }""")

    # Hold the new manifest so the old retry expires before chapter B can render.
    pending = []
    page.route("**/chapter/B/urls?*", lambda route: pending.append(route), times=1)
    page.get_by_role("button", name="下一话", exact=False).click()
    wait_until(page, lambda: bool(pending))
    page.clock.fast_forward(16_000)
    expect(page.locator("#stage")).to_contain_text("加载中")
    pending.pop().continue_()
    page.wait_for_function("""[...document.querySelectorAll('#stage img')].some(
        img => img.src.includes('/chapter/B/img/1') && img.naturalWidth === 300)""")
    page.wait_for_load_state("networkidle")
    assert grid.images.count(("A", 7)) == 1
    expect(page.locator("#reader-chapter-label")).to_have_text("B")
    expect(page.get_by_role("button", name="重试这一页")).to_have_count(0)


def test_rapid_seeks_cancel_pending_visible_images(grid):
    page = grid.page
    grid.start("scroll", 0)
    requests(grid, [1])
    grid.held = {("A", n): Event() for n in (8, 9)}
    page.evaluate("seekReaderProgress(9)")
    wait_until(page, lambda: ("A", 9) in grid.received)
    page.evaluate("seekReaderProgress(19)")
    wait_until(page, lambda: all(key in grid.aborted for key in grid.held))
    for gate in grid.held.values():
        gate.set()
    wait_until(page, lambda: ("A", 19) in grid.received)
    page.wait_for_function("_pendingScrollSeek === null && currentPage() === 19")
    assert grid.images == [("A", n) for n in (8, 9, 18, 19)]


@pytest.mark.parametrize('mode', ['paged', 'scroll'])
def test_partial_image_seek_away_and_back_ignores_old_tail(grid, tmp_path, mode):
    page = grid.page
    grid.start(mode, 0)
    requests(grid, [1])
    def plate(color):
        output = BytesIO()
        Image.new('RGB', (300, 400), color).save(output, format='PNG')
        return output.getvalue()
    old = [('A', n) for n in ([9] if mode == 'paged' else [8, 9])]
    for item in old:
        grid.partial.add(item)
        grid.held[item] = Event()
        grid.prefix_sent[item] = Event()
        grid.body_finished[item] = Event()
        grid.page_images[item] = plate('red')
    grid.page_images[('A', 19)] = plate('green')
    page.evaluate('seekReaderProgress(9)')
    wait_until(page, lambda: all(grid.prefix_sent[item].is_set() for item in old))
    page.evaluate('seekReaderProgress(19)')
    wait_until(page, lambda: all(item in grid.aborted for item in old))
    def pixel(n):
        image = page.locator(f'#stage img[src*="/img/{n}"]').first
        expect(image).to_be_visible()
        page.wait_for_function('(selector) => { const i=document.querySelector(selector); return i?.complete && i.naturalWidth>0; }',
                               arg=f'#stage img[src*="/img/{n}"]')
        return image.evaluate('(img) => { const c=document.createElement("canvas"); c.width=c.height=1; const g=c.getContext("2d"); g.drawImage(img,0,0,1,1); return [...g.getImageData(0,0,1,1).data]; }')
    assert pixel(19)[:3] == [0, 128, 0]
    for item in old:
        grid.page_images[item] = plate('blue')
    page.evaluate('seekReaderProgress(9)')
    assert pixel(9)[:3] == [0, 0, 255]
    wait_until(page, lambda: grid.received.count(('A', 9)) == 2)
    for item in old:
        grid.held[item].set()
    wait_until(page, lambda: all(grid.body_finished[item].is_set() for item in old))
    page.wait_for_load_state('networkidle')
    assert pixel(9)[:3] == [0, 0, 255]
    page.wait_for_function('readerProgressState().current === 9')
    assert all(grid.received.count(item) == 2 for item in old)
    assert grid.manifests == [('A', {'prefetch': '0'})]
    (tmp_path / f'partial-body-{mode}.json').write_text(json.dumps({
        'requests': grid.received, 'aborted': grid.aborted, 'final_page': 9, 'final_rgba': pixel(9)}, indent=2))
    page.screenshot(path=tmp_path / f'partial-body-{mode}.png')


def test_detail_has_no_implicit_page_warmup_across_sources(reader_browser, isolated_comic_library, monkeypatch):
    """Exercise the actual detail handler. Observe scheduler entry even with workers disabled."""
    from unittest.mock import Mock
    from zipfile import ZipFile
    from engine.manga import Chapter, ComicDetails, MangaAdapter, list_adapters
    from engine.manga.xkcd import Xkcd
    from server import manga_api as api

    base, page = reader_browser
    client, _ = isolated_comic_library
    api._load_manga_adapters()
    online = [row["key"] for row in list_adapters()]
    assert {"copymanga", "jm", "xkcd"} <= set(online)
    images = BytesIO()
    Image.new("RGB", (160, 220), "#526870").save(images, format="PNG")
    archive = BytesIO()
    with ZipFile(archive, "w") as cbz:
        cbz.writestr("Calibration/01.png", images.getvalue())
    imported = client.post("/api/manga/import?filename=calibration.cbz", data=archive.getvalue())
    assert imported.status_code == 201, imported.data

    cover_path = "/test-calibration/cover.png"
    cover_url = "https://imgs.xkcd.com/comics/calibration-test.png"
    for url in (base + cover_path, cover_url):
        page.route(url, lambda r: r.fulfill(content_type="image/png", body=images.getvalue()))

    calls = []
    forbidden = Mock(return_value=[])

    def adapter(source):
        def info(key):
            calls.append((source, key))
            return ComicDetails(key, "校准网格", cover=cover_path, chapters=[Chapter("A", "测量图")])
        stub = Mock(spec=MangaAdapter, name=source)
        stub.name = source
        stub.comic_info.side_effect = info
        stub.images = forbidden
        return stub

    for name in ("_warm_chapter_images", "_prefetch_next_chapter_images", "_get_chapter_images"):
        monkeypatch.setattr(api, name, forbidden)
    adapters = {source: adapter(source) for source in online}
    # Single-strip source: its legitimate visible cover is the original artwork.
    # Keep its real detail parser and intercept only the upstream metadata transport.
    xkcd = Xkcd()
    metadata = Mock(return_value=json.dumps({"num": 42, "title": "校准网格", "img": cover_url}))
    monkeypatch.setattr(xkcd, "_get", metadata)
    monkeypatch.setattr(xkcd, "images", forbidden)
    adapters["xkcd"] = xkcd
    monkeypatch.setattr(api, "_manga_adapter", adapters.__getitem__)
    monkeypatch.setattr(api, "_manga_read_adapter", adapters.__getitem__)

    traffic, errors = [], []
    page.on("request", lambda r: traffic.append((r.resource_type, r.url)))
    page.on("pageerror", lambda error: errors.append(str(error)))

    def visit(source, key, *, local=False, cover=None):
        traffic.clear()
        query = dict(source=source, id=key)
        if local:
            query["catalog"] = "local"
        detail_api = f"/api/manga/{source}/{key}"
        with page.expect_response(lambda r: urlsplit(r.url).path == detail_api) as response:
            page.goto(base + "/manga_detail?" + urlencode(query))
        data = response.value.json()
        assert response.value.ok and data["comic_id"] == key
        expect(page).to_have_title(data["title"] + " · 漫画详情")
        if cover:
            page.wait_for_function("document.querySelector('#cover')?.naturalWidth > 0")
            expect(page.locator("#cover")).to_have_attribute("src", cover)
        page.wait_for_load_state("networkidle")
        for kind, url in traffic:
            path = urlsplit(url).path
            assert "/chapter/" not in path and not path.endswith(("/urls", "/images")), (source, url)
            if kind == "image":
                assert cover and url in (cover, base + cover), (source, url)
        forbidden.assert_not_called()
        assert not errors
        return data

    for source in online:
        visit(source, "42", cover=cover_url if source == "xkcd" else cover_path)
    assert sorted(calls) == sorted((s, "42") for s in online if s != "xkcd")
    metadata.assert_called_once_with("/42/info.0.json")

    # A saved resume target is already known on detail reopen.
    saved = client.post("/api/manga/history", json={"source": "xkcd", "comic_id": "42",
                        "chapter_id": "42", "idx": 0, "pos": "校准网格 P1", "title": "校准网格"})
    assert saved.status_code == 200, saved.data
    assert visit("xkcd", "42", cover=cover_url)["resume"]["page"] == 1
    metadata.assert_called_once_with("/42/info.0.json")

    # The legacy Copy identity can return a catalog through its Web fallback.
    calls.clear()
    adapters["copymanga"].comic_info.side_effect = RuntimeError("synthetic unavailable catalog")
    assert visit("copymanga", "43", cover=cover_path)["fallback"]
    assert calls == [("copymanga_web", "43")]

    # Repeat with a cold, strictly local remote-source catalog and an imported CBZ.
    calls.clear()
    assert visit("jm", "43", local=True)["local_only"]
    key = imported.json["key"]
    assert visit("local_cbz", key, cover=f"/api/manga/local_cbz/{key}/cover?catalog=local")["local_import"]
    assert calls == []


@pytest.mark.parametrize("mode", ["paged", "scroll", "double"])
@pytest.mark.parametrize("width", [1180, 390])
def test_chapter_navigation_clear_of_progress_bar(grid, tmp_path, width, mode):
    page = grid.page
    grid.chapters = "ABC"
    grid.numbers = [1, 2, 3]
    grid.start(mode, depth=0, width=width, pg=2)
    center = (width // 2, page.viewport_size["height"] // 2)
    bar = page.locator("#reader-bottom")
    nav = page.get_by_role("navigation", name="章节导航")

    def end():
        page.mouse.move(*center)
        page.mouse.wheel(0, 12000)
        page.wait_for_function("innerHeight + scrollY >= document.documentElement.scrollHeight - 1")

    def measure():
        return nav.evaluate("""nav => {
          const buttons = [...nav.querySelectorAll('button')];
          const bounds = buttons.map(b => b.getBoundingClientRect());
          const hit = buttons.map((b,i) => {
            const r = bounds[i];
            return [r.left + 4, r.x + r.width/2, r.right - 4].every(x =>
              [r.top + 4, r.y + r.height/2, r.bottom - 4].every(y => b.contains(document.elementFromPoint(x,y))));
          });
          return {bar: document.querySelector('#reader-bottom').getBoundingClientRect().top,
            last: Math.max(...bounds.map(r => r.bottom)), hit,
            footer: nav.getBoundingClientRect().bottom};
        }""")

    def toolbar(hidden):
        page.mouse.click(*center)
        expect(bar).to_have_class("reader-bottom hidden" if hidden else "reader-bottom")
        bar.evaluate("b => Promise.all(b.getAnimations().map(a => a.finished))")

    # Toggling the toolbar in the middle of a tall scroll page must preserve its anchor.
    if mode == "scroll":
        position = page.evaluate("[scrollY, currentPage()]")
        toolbar(False)
        assert page.evaluate("[scrollY, currentPage()]") == position
        toolbar(True)

    end()
    def page_geometry():
        return page.locator("#stage img").first.evaluate("""img => {
          const r = img.getBoundingClientRect();
          return [document.getElementById('reader-progress').value, r.width, r.height];
        }""")

    hidden = measure()
    assert all(hidden["hit"]), hidden
    geometry = page_geometry()
    toolbar(False)
    assert page_geometry() == geometry
    shown = measure()
    page.screenshot(path=tmp_path / f"chapter-nav-{mode}-{width}.png")
    assert shown["last"] + 6 <= shown["bar"] and all(shown["hit"]), shown
    assert 0 <= page.viewport_size["height"] - hidden["last"] <= 32, hidden

    # B is marked read after the first click, so next-unread from A must open C.
    for label, chapter in [("下一话 →", "B"), ("← 上一话", "A"), ("下一条未读", "C")]:
        end()
        expect(bar).to_have_class("reader-bottom")
        button = nav.get_by_role("button", name=label, exact=True)
        expect(button).to_be_enabled()
        assert all(measure()["hit"])
        button.click(timeout=2000)
        expect(page.locator("#reader-chapter-label")).to_have_text(chapter)
        assert parse_qs(urlsplit(page.url).query)["chapter_id"] == [chapter]
    end()
    toolbar(True)
    assert all(measure()["hit"])
    nav.get_by_role("button", name="← 上一话", exact=True).click(timeout=2000)
    expect(page.locator("#reader-chapter-label")).to_have_text("B")


@pytest.mark.parametrize("width", [320, 390, 1180])
def test_reader_toolbar_title_and_actions(grid, tmp_path, width):
    page = grid.page
    title = "海岸测绘图册：从潮位观测到等深线绘制的现场记录"
    grid.numbers = [1, 2, 3]
    grid.cover = "/test-cover.png?edition=2"
    grid.start("scroll", width=width, title=title)
    compact = width <= 768
    touch = page.context.new_cdp_session(page) if compact else None
    if touch:
        touch.send("Emulation.setTouchEmulationEnabled", {"enabled": True})

    def tap_at(x, y):
        if touch:
            touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
            touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        else:
            page.mouse.click(x, y)

    def activate(control):
        if not touch:
            control.click()
            return
        control.click(trial=True)
        box = control.bounding_box()
        tap_at(box["x"] + box["width"]/2, box["y"] + box["height"]/2)

    page.mouse.wheel(0, 12000)
    page.wait_for_function("innerHeight + scrollY >= document.documentElement.scrollHeight - 1")
    page.wait_for_function("document.querySelector('.img-wrap:last-of-type img')?.naturalWidth > 0")
    bar = page.locator("#reader-top")
    mid_y = page.viewport_size["height"] // 2
    tap_at(width * .30, mid_y)
    expect(bar).to_have_class("reader-top hidden")
    tap_at(width // 2, mid_y)
    label = bar.locator("#ttl")
    expect(bar).to_have_class("reader-top")
    bar.evaluate("e => Promise.all(e.getAnimations().map(a => a.finished))")
    expect(label).to_have_text(title)
    fit = label.evaluate("""el => {
      const c = document.createElement('canvas').getContext('2d');
      const s = getComputedStyle(el);
      c.font = s.fontWeight + ' ' + s.fontSize + ' ' + s.fontFamily;
      const text = el.textContent;
      if (el.scrollWidth <= el.clientWidth) return text.length;
      return [...text].filter((_,i) => c.measureText(text.slice(0,i+1) + '…').width <= el.clientWidth).length;
    }""")
    print(f"toolbar {width}px: title width {label.bounding_box()['width']}px, {fit} characters")
    assert fit >= (6 if width == 320 else 10), fit
    expect(bar.get_by_role("button", name="目录", exact=False)).to_be_visible()
    expect(bar.locator("#settings-btn")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth === innerWidth")
    page.screenshot(path=tmp_path / f"toolbar-{width}.png")
    bar.screenshot(path=tmp_path / f"top-bar-{width}.png")
    zoom_out = bar.get_by_role("button", name="缩小", exact=True)
    zoom_in = bar.get_by_role("button", name="放大", exact=True)
    download = bar.get_by_role("button", name="下载本话", exact=True)
    for control in [zoom_out, zoom_in, download]:
        assert control.is_visible() != compact
    activate(label)
    full_title = page.locator("#reader-full-title")
    expect(full_title).to_be_visible()
    expect(full_title).to_have_text(title)
    assert full_title.evaluate("e => e.scrollWidth <= e.clientWidth && e.scrollHeight <= e.clientHeight + 1")
    if compact:
        for control in [zoom_out, zoom_in, download, bar.locator(".back"), bar.locator(".toc-btn"), bar.locator("#settings-btn")]:
            box = control.bounding_box()
            assert box["width"] >= 44 and box["height"] >= 44
        page.screenshot(path=tmp_path / f"toolbar-settings-{width}.png")
    else:
        activate(bar.locator("#settings-btn"))
    activate(zoom_in)
    expect(bar.locator("#zoom-val")).to_have_text("115%")
    assert page.locator("#stage").evaluate("e => Math.round(parseFloat(e.style.width))") == 115
    activate(zoom_out)
    expect(bar.locator("#zoom-val")).to_have_text("100%")
    if compact:
        activate(bar.locator("#settings-btn"))
    activate(bar.locator(".toc-btn"))
    expect(page.locator("#toc-panel")).to_have_class("toc-panel show")
    activate(page.locator("#toc-panel .close"))
    if compact:
        activate(bar.locator("#settings-btn"))
    # Capture the normal download-page handoff without running a download job.
    page.route("**/manga_download?*", lambda r: r.fulfill(content_type="text/html", body="下载入口"))
    activate(download)
    page.wait_for_url("**/manga_download?*")
    args = parse_qs(urlsplit(page.url).query)
    assert (args["title"], args["chid"], args["mode"]) == ([title], ["A"], ["single"])
    assert args["cover"] == [grid.cover]

def test_toolbar_resize_preserves_controls_and_fallback_title(grid):
    page = grid.page
    grid.start("scroll", title="")
    bar = page.locator("#reader-top")
    page.mouse.click(590, 385)
    expect(bar.locator("#ttl")).to_have_text("校准网格")
    bar.get_by_role("button", name="放大", exact=True).click()
    page.set_viewport_size({"width": 320, "height": 770})
    bar.locator("#settings-btn").click()
    expect(page.locator("#reader-zoom-row #zoom-val")).to_have_text("115%")
    expect(page.locator("#reader-download-row #reader-download")).to_be_visible()
    bar.locator("#settings-btn").click()
    page.set_viewport_size({"width": 1180, "height": 770})
    expect(bar.locator(":scope > #reader-zoom #zoom-val")).to_have_text("115%")
    expect(bar.locator(":scope > #reader-download")).to_be_visible()
    bar.get_by_role("button", name="缩小", exact=True).click()
    expect(bar.locator("#zoom-val")).to_have_text("100%")
