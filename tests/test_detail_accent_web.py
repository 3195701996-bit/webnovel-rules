"""Edition-local detail colors, verified on real Flask pages in loopback Chrome."""
import json
import os
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from PIL import Image, ImageDraw

from engine import novel_cover
from engine.app_utils import book_key_of
from test_book_transfer import libraries as libraries
from test_epub_import import illustrated_epub
from test_manga_personal_metadata_web import SOURCE_COVER, comic as comic
from test_short_chapters_web import write_book

expect = pytest.importorskip("playwright.sync_api").expect
TITLE = "图文测试书"


def jacket(color):
    stream = BytesIO()
    image = Image.new("RGB", (80, 120), color)
    # A pale frame and a dark spine surround the larger patch of cover ink.
    draw = ImageDraw.Draw(image)
    draw.rectangle((4, 4, 75, 115), outline="white", width=2)
    draw.line((9, 0, 9, 120), fill="#232931", width=3)
    image.save(stream, format="PNG")
    return stream.getvalue()


def open_detail(page, url):
    page.goto(url)
    expect(page.locator("#title")).to_have_text(TITLE)
    return page.get_by_role("radio", name="跟随封面")


def sampled(page):
    return page.locator("#shell-main[data-cover-accent]")


def snapshot(page, name):
    if directory := os.environ.get("WR_ACCENT_SCREENSHOTS"):
        page.screenshot(path=str(Path(directory) / (name + ".png")))


def rgba_pairs(page, css_pairs):
    # Convert the captured CSS strings, including color-mix() and interpolation in Oklab.
    return page.evaluate("""pairs => {
      const ctx = document.createElement('canvas').getContext('2d');
      return pairs.map(pair => pair.map(color => {
        ctx.clearRect(0, 0, 1, 1);
        ctx.fillStyle = color;
        ctx.fillRect(0, 0, 1, 1);
        return [...ctx.getImageData(0, 0, 1, 1).data];
      }));
    }""", css_pairs)


def scheme_colors(page, pairs, theme, sample):
    # Capture the cascade in the same renderer task that observes the edition and scheme.
    styles = page.wait_for_function("""({pairs, theme, sample}) => {
      const panel = document.querySelector('#shell-main[data-cover-accent] .manga-head');
      if (!panel) return false;
      const style = getComputedStyle(panel);
      const dark = theme === 'dark';
      const tone = style.getPropertyValue(dark ? '--cover-light' : '--cover-ink').trim();
      if (matchMedia('(prefers-color-scheme: dark)').matches !== dark ||
          style.getPropertyValue('--cover-sample').trim() !== sample ||
          !tone || style.getPropertyValue('--accent').trim() !== tone) return false;
      return pairs.map(([fg, bg]) => [
        getComputedStyle(document.querySelector(fg)).color,
        getComputedStyle(document.querySelector(bg)).backgroundColor,
      ]);
    }""", arg={"pairs": pairs, "theme": theme, "sample": sample}).json_value()
    return rgba_pairs(page, styles)


def assert_contrast(pair, colors):
    lumas = []
    for r, g, b, alpha in colors:
        assert alpha == 255, (pair, colors)
        linear = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
                  for v in (r / 255, g / 255, b / 255)]
        lumas.append(sum(x * w for x, w in zip(linear, (0.2126, 0.7152, 0.0722))))
    ratio = (max(lumas) + 0.05) / (min(lumas) + 0.05)
    assert ratio >= 4.5, (pair, colors, ratio)


@pytest.mark.parametrize("width", [1180, 360])
def test_editions_keyboard_contrast_and_reader_independence(libraries, reader_browser, width):
    client, use = libraries
    use("colors")
    novel_ids = [
        client.post("/api/books/import?filename=test.epub",
                    data=illustrated_epub(cover=jacket(color))).json["key"]
        for color in ("#ffcc60", "#354094")
    ]
    assert len(set(novel_ids)) == 2
    stream = BytesIO()
    with ZipFile(stream, "w") as cbz:
        cbz.writestr("01.png", jacket("#278368"))
        cbz.writestr("ComicInfo.xml", f"<ComicInfo><Title>{TITLE}</Title></ComicInfo>")
    cid = client.post("/api/manga/import?filename=test.cbz", data=stream.getvalue()).json["key"]
    base, page = reader_browser
    page.set_default_timeout(6000)
    page.set_viewport_size({"width": width, "height": 800})
    page.emulate_media(color_scheme="light", reduced_motion="reduce")
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type == "error" else None)
    urls = [base + "/novel_detail?key=" + key for key in novel_ids]
    urls.append(base + "/manga_detail?source=local_cbz&catalog=local&id=" + cid)
    actual = []
    mode = open_detail(page, urls[0])
    expect(mode).not_to_be_checked()
    primary = page.locator("#read-btn")
    expect(primary).to_be_enabled()
    fixed = primary.evaluate("e => getComputedStyle(e).backgroundColor")
    page.evaluate("""() => {
      localStorage.setItem('reader_settings', JSON.stringify({theme:'sepia'}));
      localStorage.setItem('manga_reader_settings', JSON.stringify({bright:'night'}));
    }""")
    # Follow the visible reading actions in document order.
    page.locator("#jump-catalog").focus()
    page.keyboard.press("Tab")
    expect(page.locator("#novel-recap > summary")).to_be_focused()
    page.keyboard.press("Tab")
    fixed_mode = page.get_by_role("radio", name="固定配色")
    expect(fixed_mode).to_be_focused()
    assert fixed_mode.evaluate("e => getComputedStyle(e).outlineStyle === 'solid'")
    fixed_mode.press("ArrowRight")
    for index, url in enumerate(urls):
        if index:
            mode = open_detail(page, url)
        expect(mode).to_be_checked()
        expect(sampled(page)).to_have_count(1)
        sample = sampled(page).evaluate("e => e.style.getPropertyValue('--cover-sample')")
        actual.append(sample)
        button = "#continue-btn" if index == 2 else "#read-btn"
        expect(page.locator(button)).to_be_enabled()
        expect(page.locator(button)).not_to_have_css("background-color", fixed)
        pairs = [("#title", ".manga-head"), (button, button)]
        if index < 2:
            pairs.append(("#sub", ".manga-head"))
        else:
            pairs.append((".op-fav", ".op-fav"))
        surfaces = []
        for theme in ("light", "dark"):
            page.emulate_media(color_scheme=theme)
            colors = scheme_colors(page, pairs, theme, sample)
            surfaces.append(tuple(colors[0][1]))
            for pair, pixels in zip(pairs, colors, strict=True):
                assert_contrast(pair, pixels)
            assert mode.locator("..").bounding_box()["height"] >= 44
            assert mode.evaluate("e => e.getBoundingClientRect().right <= innerWidth")
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            if (index, theme, width) in ((0, "light", 1180), (2, "dark", 360)):
                snapshot(page, f"{theme}-{width}")
        assert len(set(surfaces)) == 2
        if index == 0:
            page.locator(button).click()
            expect(page.locator("#paper .body")).to_contain_text("图前文字。")
            expect(page.locator("html")).to_have_attribute("data-theme", "sepia")
            expect(sampled(page)).to_have_count(0)
        if index == 2:
            page.locator(button).click()
            expect(page.locator("#dim-overlay")).to_have_css("opacity", "0.45")
            page.wait_for_function("[...document.querySelectorAll('#stage img')].some(i => i.naturalWidth > 0)")
            expect(page.get_by_role("radiogroup", name="详情配色")).to_have_count(0)
    assert actual == ["rgb(255,204,96)", "rgb(53,64,148)", "rgb(39,131,104)"]
    mode = open_detail(page, urls[2])
    expect(sampled(page)).to_have_count(1)
    mode.press("ArrowLeft")
    expect(mode).not_to_be_checked()
    expect(sampled(page)).to_have_count(0)
    mode = open_detail(page, urls[0])
    expect(mode).not_to_be_checked()
    expect(primary).to_have_css("background-color", fixed)
    assert not errors


@pytest.mark.parametrize("comic", ["local"], indirect=True)
def test_reduced_motion_applies_cover_without_a_transparent_frame(reader_browser, comic):
    _, _, detail = comic
    base, page = reader_browser
    page.set_viewport_size({"width": 360, "height": 800})
    page.emulate_media(color_scheme="light", reduced_motion="reduce")
    page.goto(base + detail)
    expect(page.locator("#continue-btn")).to_be_enabled()
    panel = page.locator(".manga-head")
    expect(panel).to_have_css("background-color", "rgba(0, 0, 0, 0)")
    # Capture the first computed style after the real cover decode publishes the palette.
    page.evaluate("""() => {
      const root = document.querySelector('#shell-main');
      const panel = root.querySelector('.manga-head');
      const observer = new MutationObserver(() => {
        observer.disconnect();
        window.firstCoverColors = [getComputedStyle(panel.querySelector('.title')).color,
                                   getComputedStyle(panel).backgroundColor];
      });
      observer.observe(root, {attributes:true, attributeFilter:['data-cover-accent']});
    }""")
    page.get_by_role("radio", name="跟随封面").check()
    first = page.wait_for_function("window.firstCoverColors").json_value()
    assert_contrast(("#title", ".manga-head"), rgba_pairs(page, [first])[0])


def test_retry_only_reads_saved_novel_cover(libraries, reader_browser, monkeypatch):
    client, use = libraries
    root = use("recovery")
    state = write_book(root / "books", "trial", TITLE, [("序章", "这里是本地正文。")])
    record = json.loads(state.read_text())
    source = "https://covers.example.invalid/one.png"
    record["book"]["cover"] = source
    state.write_text(json.dumps(record))
    def offline(*args):
        pytest.fail("取色触发了书源请求")
    monkeypatch.setattr(novel_cover, "_fetch", offline)
    base, page = reader_browser
    requests = []
    page.on("request", lambda req: requests.append(req.url))
    mode = open_detail(page, base + "/novel_detail?key=trial")
    expect(page.locator("#read-btn")).to_be_enabled()
    local = "/api/books/trial/local-cover"
    assert base + local not in requests
    mode.check()
    retry = page.get_by_role("button", name="重新取色")
    expect(retry).to_be_visible()
    expect(page.locator("#detail-accent-status")).to_contain_text("固定配色")
    expect(sampled(page)).to_have_count(0)
    assert client.get(local).status_code == 204
    cache = state.parent / novel_cover.cache_name(source)
    cache.write_bytes(b"damaged image")
    retry.click()
    expect(retry).to_be_visible()
    expect(sampled(page)).to_have_count(0)
    cache.write_bytes(jacket("#24748c"))
    retry.press("Enter")
    expect(sampled(page)).to_have_count(1)
    expect(retry).to_be_hidden()
    expect(mode).to_be_focused()
    assert requests.count(base + local) == 3
    assert all(url.startswith(base + "/") for url in requests)
    assert client.get(local).data == cache.read_bytes()


def test_search_editions_and_verified_legacy_epub(libraries, monkeypatch):
    from server import novel_api
    client, use = libraries
    root = use("local-search")
    url = "https://example.org/title"
    key = book_key_of("one", url)
    write_book(root / "books", key, TITLE, [("序章", "现场记录")])
    source_book = SimpleNamespace(name=TITLE, cover="", intro="", last_chapter="", word_count="", update_time="")
    monkeypatch.setattr(novel_api, "get_by_uid", lambda uid: {"uid": uid})
    monkeypatch.setattr(novel_api, "SourceCrawler", lambda src: SimpleNamespace(get_book=lambda *a, **kw: source_book))
    for source, expected in (("one", key), ("two", None)):
        result = client.post("/api/search-detail", json={"source_uid": source, "book_url": url})
        assert result.status_code == 200 and result.json["local_cover_key"] == expected

    cover = jacket("#112237")
    imported = client.post("/api/books/import?filename=old.epub", data=illustrated_epub(cover=cover))
    key = imported.json["key"]
    directory = root / "books" / key
    state = directory / "_state.json"
    record = json.loads(state.read_text())
    (directory / "assets" / record["book"].pop("epub_cover")).unlink()
    state.write_text(json.dumps(record))
    endpoint = f"/api/books/{key}/local-cover"
    response = client.get(endpoint)
    assert response.status_code == 200 and response.data == cover and response.mimetype == "image/png"
    (directory / "original.epub").write_bytes(illustrated_epub(cover=jacket("#123123")))
    assert client.get(endpoint).status_code == 422


@pytest.mark.parametrize("comic", ["online"], indirect=True)
def test_manga_full_catalog_uses_only_local_personal_art(reader_browser, comic):
    client, endpoint, detail = comic
    base, page = reader_browser
    # Keep the normal online-detail thumbnail visible using synthetic bytes.
    # Sampling must still fail until a cover is actually available in this library.
    page.route(SOURCE_COVER, lambda r: r.fulfill(content_type="image/png", body=jacket("#c44a30")))
    requests = []
    page.on("request", lambda req: requests.append(req.url))
    page.goto(base + detail)
    page.locator("#cover").evaluate("e => e.decode()")
    mode = page.get_by_role("radio", name="跟随封面")
    mode.check()
    retry = page.get_by_role("button", name="重新取色")
    expect(retry).to_be_visible()
    expect(sampled(page)).to_have_count(0)
    personal = endpoint + "/personal-metadata"
    response = client.post(personal, data={"revision": "0", "title": "", "description": "",
                                           "cover_file": (BytesIO(jacket("#663399")), "custom.png")})
    assert response.status_code == 200
    retry.click()
    expect(sampled(page)).to_have_count(1)
    assert sampled(page).evaluate("e => e.style.getPropertyValue('--cover-sample')") == "rgb(102,51,153)"
    assert requests.count(SOURCE_COVER) == 1
    assert requests.count(base + endpoint + "/cover?catalog=local") == 2
