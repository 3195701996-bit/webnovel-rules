"""Real Chrome, merged catalog API, edition manager and chapter reader on an isolated library."""
import json
import time
from hashlib import sha256
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest
from test_cbz_import import archive, png
from test_edition_links_web import button, change, choose, detail_url

expect = pytest.importorskip("playwright.sync_api").expect
API = "/api/manga/merged-catalog"


@pytest.fixture
def library(isolated_comic_library, reader_browser, monkeypatch, request):
    from server import state

    client, root = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(root))
    monkeypatch.setattr(state, "BOOKS_DIR", str(root / "books"))
    base, page = reader_browser
    if getattr(request, "param", None) == "touch":
        page = page.context.browser.new_page(viewport={"width": 320, "height": 740}, is_mobile=True, has_touch=True)
        page.route("**/*", lambda route: route.continue_() if route.request.url.startswith(base + "/") else route.abort())
    errors, requests = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("request", lambda req: requests.append((req.method, urlsplit(req.url))))
    yield client, root, base, page, requests
    assert not errors


def import_edition(client, title, chapters):
    response = client.post("/api/manga/import", query_string={"filename": title + ".cbz"},
                           data=archive([(name + "/01.png", png(color)) for name, color in chapters]))
    assert response.status_code == 201, response.data
    return {"kind": "manga", "source": "local_cbz", "key": response.json["key"], "title": title, "local": True}


def open_catalog(base, page, work):
    page.goto(base + detail_url(work))
    entry = button(page, "合并目录")
    entry.press("Enter")
    dialog = page.get_by_role("dialog", name="合并目录")
    expect(button(dialog, "关闭")).to_be_focused()
    return dialog


def records(root):
    files = [*root.glob("downloads/**/*"), root / "favorites.json", root / "library.json",
             root / "personal_shelves.json"]
    return {f.relative_to(root): sha256(f.read_bytes()).digest() for f in files if f.is_file()}


@pytest.mark.parametrize(("library", "width"), [("touch", 320), ("desktop", 1280)], indirect=["library"])
def test_link_select_exact_edition_read_and_return(library, width):
    client, root, base, page, requests = library
    east = import_edition(client, "河口东站", [("第2话", "red")])
    west = import_edition(client, "河口西站", [("第1话", "yellow"), ("第2话", "lime"), ("夜间补记", "blue")])
    chapters = client.get("/api/manga/local_cbz/" + west["key"]).json["chapters"]
    index, target = next((i, c["id"]) for i, c in enumerate(chapters, 1) if c["name"] == "第2话")
    original = records(root)
    page.set_viewport_size({"width": width, "height": 740})
    dialog = open_catalog(base, page, east)
    expect(dialog).to_contain_text("尚未关联")
    button(dialog, "管理关联版本").press("Enter")
    versions = page.get_by_role("dialog", name="作品版本")
    choose(versions, west["title"], query=west["title"])
    button(versions, "确认关联").press("Enter")
    expect(versions.get_by_role("article")).to_have_count(2)
    page.go_back()
    expect(versions).to_be_hidden()
    expect(button(dialog, "管理关联版本")).to_be_focused()
    expect(dialog).to_contain_text("2 个关联版本")
    expect(dialog.locator("summary").filter(has_text="夜间补记")).to_be_visible()
    label = dialog.locator("summary").filter(has_text="第2话")
    if width == 320:
        label.tap()
    else:
        label.press("Enter")
    choices = label.locator("..").get_by_role("button")
    expect(choices).to_have_count(2)
    other = choices.filter(has_text=west["title"])
    expect(other).to_contain_text(f"原目录第 {index} 项")
    assert dialog.evaluate("""d => d.scrollWidth <= d.clientWidth && [...d.querySelectorAll('button,input,summary')]
        .filter(e => e.getClientRects().length).every(e => e.getBoundingClientRect().right <= innerWidth)""")
    other.focus()
    page.screenshot(path=root / f"merged-catalog-{width}.png")
    if width == 320:
        other.tap()
    else:
        other.press("Enter")
    page.wait_for_url("**/manga_reader?*")
    q = parse_qs(urlsplit(page.url).query)
    assert (q["source"], q["cid"], q["chapter_id"], q["catalog"]) == (["local_cbz"], [west["key"]], [target], ["local"])
    assert "ch" not in q
    image = page.locator("#stage img").first
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth === 16")
    assert image.evaluate("""img => {const ctx = document.createElement('canvas').getContext('2d');
        ctx.drawImage(img,0,0);return Array.from(ctx.getImageData(0,0,1,1).data)}""") == [0, 255, 0, 255]
    assert records(root) == original
    assert not any(method != "GET" and url.path in ("/api/manga/download", "/api/manga/favorites", "/api/shelves")
                   for method, url in requests)
    page.go_back()
    expect(dialog).to_be_visible()
    expect(other).to_be_focused()
    expect(dialog).to_contain_text("2 个关联版本")
    page.keyboard.press("Escape")
    expect(button(page, "合并目录")).to_be_focused()


@pytest.mark.parametrize("duplicate_on_entry", [False, True])
def test_full_catalog_pagination_search_and_stale_choice(library, monkeypatch, duplicate_on_entry):
    from server import manga_api, state

    client, root, base, page, requests = library
    east = {"kind": "manga", "source": "baozi", "key": "survey-east", "title": "潮汐东站"}
    west = {"kind": "manga", "source": "xkcd", "key": "survey-west", "title": "潮汐西站"}
    # Only the upstream provider is replaced. Both catalogs and their revisions are read by the real service.
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda source: SimpleNamespace(name=source))
    monkeypatch.setattr(manga_api, "_manga_read_adapter", lambda _: None)
    monkeypatch.setattr(state, "_manga_chapters_cache", {})

    def cache(work, chapters):
        path = root / "_cache" / work["source"] / work["key"] / "_info_full.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        data = {"id": work["key"], "title": work["title"], "source": work["source"], "volumes": [],
                    "chapters": [{"id": ident, "name": name} for ident, name in chapters]}
        path.write_text(json.dumps({"ts": time.time(), "data": data}), encoding="utf-8")

    cache(east, [(f"station+{i}", f"第{i}话") for i in range(1, 105)])
    cache(west, [("west+104", "第104话 西岸")])
    change(client, east, "link", other=west, other_revision="0")
    page.set_viewport_size({"width": 320, "height": 740})
    dialog = open_catalog(base, page, east)
    status = dialog.get_by_role("status")
    expect(status).to_contain_text("第 1–100 项，共 104 项")
    cache(west, [("west+104", "第104话 西岸"), ("west+1", "第1话 修订")])
    with page.expect_response(lambda r: urlsplit(r.url).path == API and r.status == 409):
        button(dialog, "下一页").press("Enter")
    expect(button(dialog, "刷新合并目录")).to_be_focused()
    button(dialog, "刷新合并目录").press("Enter")
    expect(status).to_contain_text("第 1–100 项，共 104 项")
    button(dialog, "下一页").press("Enter")
    expect(status).to_contain_text("第 101–104 项")
    expect(dialog.locator("summary").first).to_be_focused()
    button(dialog, "上一页").press("Enter")
    expect(status).to_contain_text("第 1–100 项")
    field = dialog.get_by_role("searchbox")
    field.fill("没有的章节")
    field.press("Enter")
    expect(status).to_contain_text("未找到")
    field.fill("西岸")
    field.press("Enter")
    expect(status).to_contain_text("共 1 项")
    dialog.locator("summary").press("Enter")
    other = dialog.get_by_role("button").filter(has_text=west["title"])
    expect(other).to_contain_text("第104话 西岸")
    cache(west, [("west+new104", "第104话 西岸校订")])
    downloaded = root / "downloads" / west["source"] / west["key"]
    images = downloaded / "west+new104"
    images.mkdir(parents=True)
    (images / "0000.png").write_bytes(png("orange"))
    (downloaded / "_info.json").write_text(json.dumps({"chapters": [
        {"id": "west+new104", "name": "第104话 西岸", "download_page_count": 1}]}), encoding="utf-8")
    with page.expect_response(lambda r: urlsplit(r.url).path == API and r.status == 409):
        other.press("Enter")
    expect(button(dialog, "刷新合并目录")).to_be_focused()
    expect(other).to_have_count(0)
    assert urlsplit(page.url).path == "/manga_detail"
    button(dialog, "刷新合并目录").press("Enter")
    expect(dialog.locator("summary")).to_be_focused()
    dialog.locator("summary").press("Enter")
    expect(other).to_contain_text("西岸校订")
    if duplicate_on_entry:
        def reorder_before_reader(route):
            cache(west, [("west+new104", "第104话 西岸校订"), ("west+new104", "补记")])
            route.continue_()
        page.route("**/manga_reader?*", reorder_before_reader)
    other.press("Enter")
    page.wait_for_url("**/manga_reader?*")
    q = parse_qs(urlsplit(page.url).query)
    assert (q["source"], q["cid"], q["chapter_id"]) == (["xkcd"], ["survey-west"], ["west+new104"])
    if duplicate_on_entry:
        expect(page.locator("#stage")).to_contain_text("章节标识重复")
        assert not any("/chapter/" in url.path for _, url in requests)
    else:
        page.wait_for_function("document.querySelector('#stage img')?.naturalWidth === 16")
        page.go_back()
        expect(field).to_have_value("西岸")
        expect(other).to_be_focused()
    assert "catalog" not in q and "ch" not in q
    calls = [parse_qs(url.query) for _, url in requests if url.path == API]
    assert all(q["local"] == ["0"] for q in calls)
    assert any(q["offset"] == ["100"] and q.get("revision") for q in calls)


@pytest.mark.parametrize("missing_import", [False, True])
def test_missing_local_anchor_can_still_open_other_edition(library, missing_import):
    client, _root, base, page, requests = library
    missing = {"kind": "manga", "source": "baozi", "key": "absent", "title": "河口缺卷", "local": True}
    if missing_import:
        missing.update(source="local_cbz", key="7" * 64)
    west = import_edition(client, "河口存本", [("渡口", "blue")])
    change(client, missing, "link", other=west, other_revision="0")
    if missing_import:
        page.goto(base + detail_url(missing))
        error = page.locator("#detail-load-error")
        expect(error).to_be_visible(timeout=12000)
        button(error, "合并目录").click()
        dialog = page.get_by_role("dialog", name="合并目录")
    else:
        dialog = open_catalog(base, page, missing)
    expect(dialog.locator("[data-missing]")).to_contain_text(missing["source"])
    link = dialog.get_by_role("link", name="查看版本详情")
    expect(link).to_have_attribute("href", base + detail_url(missing))
    expect(dialog.locator("summary")).to_contain_text("渡口")
    dialog.locator("summary").press("Enter")
    dialog.get_by_role("button").filter(has_text=west["title"]).press("Enter")
    page.wait_for_function("document.querySelector('#stage img')?.naturalWidth === 16")
    assert parse_qs(urlsplit(page.url).query)["cid"] == [west["key"]]
    assert all(parse_qs(url.query)["local"] == ["1"] for _, url in requests if url.path == API)
