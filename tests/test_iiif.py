import hashlib
import importlib.util
import json
import os
from pathlib import Path

import pytest
from engine import iiif
from test_book_transfer import libraries as libraries

fixture = Path(__file__).parents[1] / "android/app/src/androidTest/assets/iiif149/survey.py"
spec = importlib.util.spec_from_file_location("survey149", fixture)
survey = importlib.util.module_from_spec(spec)
spec.loader.exec_module(survey)


@pytest.fixture
def collection(libraries):
    client, use = libraries
    root = use("iiif")
    upstream = survey.Survey()
    try:
        yield client, root, upstream
    finally:
        upstream.close()


def test_presentation_two_and_service_size():
    cid = survey.BASE + "c"
    raw = {"@id": survey.URL, "@type": "sc:Manifest", "label": [{"@value": "旧图志"}],
           "sequences": [{"canvases": [{"@id": cid, "@type": "sc:Canvas", "label": "iv",
                "images": [{"motivation": "sc:painting", "on": cid, "resource": {
                    "@type": "dctypes:Image", "service": {"@id": "service", "profile": "http://iiif.io/api/image/2/level1.json"}}}]}]}]}
    b = iiif.parse(json.dumps(raw), survey.URL)
    assert b["title"] == "旧图志"
    assert b["pages"][0]["label"] == "iv" and b["pages"][0]["id"] == cid
    assert b["pages"][0]["image"] == survey.BASE + "service/full/full/0/default.jpg"


def test_save_exact_pixels_progress_reorder_missing_and_corruption(collection):
    client, root, upstream = collection
    key = client.post("/api/iiif/open", json={"url": survey.URL}).json["key"]
    book = "/api/iiif/books/" + key
    pages = client.get(book).json["pages"]
    assert [p["label"] for p in pages] == ["封面", "", "42", "42", "43"]
    assert upstream.calls == ["/manifest"]
    dest = pages[3]
    def route(p, action):
        return book + "/pages/" + p["key"] + "/" + action
    assert client.put(book + "/position", json={"canvas": dest["id"]}).json["ok"]
    assert client.post(route(dest, "save")).json["saved"]
    assert client.post(route(dest, "save")).json["saved"]
    assert upstream.calls.count("/image/west") == 1
    disk, = list((root / "manga/downloads/iiif").rglob("*.img"))
    assert hashlib.sha256(disk.read_bytes()).digest() == hashlib.sha256(survey.plate("west")).digest()
    assert client.get(route(pages[4], "thumbnail")).data == survey.plate("fault", True)
    assert client.post(route(pages[4], "save")).status_code == 502
    upstream.rows.reverse()
    assert client.post("/api/iiif/open", json={"url": survey.URL}).json["key"] == key
    view = client.get(book).json
    assert view["position"] == dest["id"] and view["pages"][1]["id"] == dest["id"]
    assert [p["id"] for p in view["pages"] if p["saved"]] == [dest["id"]]
    upstream.rows = [r for r in upstream.rows if r[0] != "west"]
    client.post("/api/iiif/open", json={"url": survey.URL})
    assert client.get(book).json["position"] == dest["id"]
    assert client.put(book + "/position", json={"canvas": dest["id"]}).status_code == 400
    upstream.rows = list(survey.ROWS)
    client.post("/api/iiif/open", json={"url": survey.URL})
    upstream.disconnect()
    assert client.get(route(dest, "local")).data == survey.plate("west")
    disk.write_bytes(disk.read_bytes()[:31])
    assert not client.get(book).json["pages"][3]["saved"]
    assert client.get(route(dest, "local")).status_code == 404
    assert upstream.calls == []


def test_storage_shows_named_scan_and_only_verified_downloads(collection, monkeypatch):
    from server import storage

    client, root, _ = collection
    monkeypatch.setattr(storage, "DATA_DIR", str(root))
    monkeypatch.setattr(storage, "MANGA_LIBRARY_FILE", str(root / "manga/_library.json"))
    monkeypatch.setattr(storage, "MANGA_DOWNLOADS_DIR", str(root / "manga/downloads"))
    key = client.post("/api/iiif/open", json={"url": survey.URL}).json["key"]
    book = "/api/iiif/books/" + key
    pages = client.get(book).json["pages"]
    for i in (1, 3):
        assert client.post(book + "/pages/" + pages[i]["key"] + "/save").status_code == 200
    item, = storage._manga_download_items()
    assert (item["title"], item["source"], item["images"]) == (survey.TITLE, "iiif", 2)
    damaged, *_ = (root / "manga/downloads/iiif").rglob("*.img")
    damaged.write_bytes(b"")
    assert storage._manga_download_items()[0]["images"] == 1


def test_bad_manifest_keeps_previous(collection):
    client, root, upstream = collection
    key = client.post("/api/iiif/open", json={"url": survey.URL}).json["key"]
    upstream.rows *= 2
    assert client.post("/api/iiif/open", json={"url": survey.URL}).status_code == 400
    assert len(client.get("/api/iiif/books/" + key).json["pages"]) == 5
    assert client.post("/api/iiif/open", json={"url": "file:///tmp/m"}).status_code == 400


@pytest.mark.parametrize("image", [b"truncated image", survey.plate("fault", small=True)])
def test_small_or_invalid_body_never_becomes_an_offline_page(collection, monkeypatch, image):
    from contextlib import contextmanager
    from io import BytesIO
    from engine import opds

    client, root, _ = collection
    key = client.post("/api/iiif/open", json={"url": survey.URL}).json["key"]
    book = "/api/iiif/books/" + key
    p = client.get(book).json["pages"][4]
    @contextmanager
    def broken(url, *args, **kwargs):
        assert url == survey.BASE + "image/fault"
        yield url, "image/png", BytesIO(image)
    with monkeypatch.context() as temporary:
        temporary.setattr(opds, "resource", broken)
        assert client.post(book + "/pages/" + p["key"] + "/save").status_code == 400
    assert not client.get(book).json["pages"][4]["saved"]
    assert not list((root / "manga/downloads/iiif").rglob("*.img"))


def test_retry_after_source_recovers_preserves_successful_pages(collection):
    client, root, upstream = collection
    key = client.post("/api/iiif/open", json={"url": survey.URL}).json["key"]
    path = "/api/iiif/books/" + key
    pages = client.get(path).json["pages"]
    def save(i):
        return client.post(path + "/pages/" + pages[i]["key"] + "/save")
    assert save(1).status_code == 200 and save(4).status_code == 502
    upfront, = list((root / "manga/downloads/iiif").rglob("*.img"))
    before = (upfront.stat().st_mtime_ns, upfront.read_bytes())
    upstream.broken = False
    assert save(4).status_code == 200 and save(1).status_code == 200
    assert (upfront.stat().st_mtime_ns, upfront.read_bytes()) == before
    assert upstream.calls.count("/image/front") == 1
    assert [i for i, p in enumerate(client.get(path).json["pages"]) if p["saved"]] == [1, 4]


def test_composite_and_region_are_not_reported_as_a_full_canvas():
    raw = survey.manifest()
    annotations = raw["items"][0]["items"][0]["items"]
    annotations.append(annotations[0])
    raw["items"][1]["items"][0]["items"][0]["target"] += "#xywh=0,0,100,100"
    pages = iiif.parse(json.dumps(raw), survey.URL)["pages"]
    assert all(not p["image"] and p["thumb"] for p in pages[:2])


def test_canvas_size_checks_preview_when_body_dimensions_are_absent(collection):
    _, root, _ = collection
    lib = iiif.Library(root, root / "manga/downloads")
    raw = survey.manifest()
    canvas = raw["items"][0]
    body = canvas["items"][0]["items"][0]["body"]
    body.pop("width")
    body.pop("height")
    body["id"] = survey.BASE + "thumb/front"
    page = iiif.parse(json.dumps(raw), survey.URL)["pages"][0]
    with pytest.raises(ValueError, match="小于清单画布"):
        lib.image(page)
    body["id"] = survey.BASE + "image/cover"
    page = iiif.parse(json.dumps(raw), survey.URL)["pages"][0]
    assert lib.image(page)[0] == survey.plate("cover")
    body.update(id=canvas["thumbnail"][0]["id"], width=90, height=120)
    assert not iiif.parse(json.dumps(raw), survey.URL)["pages"][0]["image"]


def test_chrome_opds_original_label_zoom_save_thumbnail_and_reopen(collection, reader_browser):
    from playwright.sync_api import expect
    _, _, upstream = collection
    base, page = reader_browser
    page.set_viewport_size({"width": 720, "height": 840})
    page.goto(base + "/library?tab=downloaded")
    page.get_by_role("link", name="在线书目").click()
    page.get_by_label("OPDS 书目地址").fill(survey.BASE + "opds")
    page.get_by_role("button", name="打开书目").click()
    page.get_by_role("link", name="打开扫描册").click()
    expect(page.get_by_label("IIIF 清单地址")).to_have_value(survey.URL)
    page.get_by_role("button", name="打开扫描册").click()
    expect(page.locator("#quality")).to_have_text("在线大图 · 尚未离线保存")
    assert "/image/front" not in upstream.calls
    select = page.get_by_label("按原页标定位")
    select.select_option(label="画布 4 · 42")
    expect(page.locator("#scan")).to_have_attribute("alt", "画布 4 · 42")
    page.get_by_label("缩放", exact=True).select_option("200")
    page.wait_for_function("document.querySelector('#scan').clientWidth >= 1.9 * document.querySelector('#viewport').clientWidth")
    page.get_by_text("选择要离线保存的原页", exact=True).click()
    for label in ["画布 2 · 未标页码", "画布 4 · 42", "画布 5 · 43"]:
        page.get_by_role("checkbox", name=label, exact=True).check()
    page.get_by_role("button", name="保存选中页的大图").click()
    expect(page.locator("#status")).to_contain_text("未取得大图：画布 5 · 43")
    expect(page.locator("#range")).to_have_text("已保存大图的画布：2、4")
    select.select_option(label="画布 5 · 43")
    expect(page.locator("#quality")).to_have_text("仅缩略图可读 · 大图不可用")
    select.select_option(label="画布 4 · 42")
    expect(page.locator("#quality")).to_have_text("正在阅读本机大图")
    upstream.disconnect()
    page.goto(base + "/opds")
    page.get_by_role("link", name="数字图书馆扫描册").click()
    page.get_by_role("link", name=survey.TITLE).click()
    expect(page.locator("#quality")).to_have_text("正在阅读本机大图")
    expect(select).to_have_value("3")
    assert page.locator("#scan").evaluate("img => img.naturalWidth") == 450
    if path := os.environ.get("WR_IIIF_SCREENSHOT"):
        page.screenshot(path=path, full_page=True)
    assert upstream.calls == []


def test_pse_stream_from_catalog_to_offline_last_page(collection, reader_browser):
    from playwright.sync_api import expect
    client, _, source = collection
    base, page = reader_browser
    page.goto(base + "/opds?url=" + survey.BASE + "pse-feed")
    page.get_by_role("button", name="逐页阅读 · 4 页").click()
    expect(page.locator("#quality")).to_have_text("在线大图 · 尚未离线保存")
    expect(page.locator("#page")).to_have_value("1")
    page.locator("#page").select_option(label="第 4 页")
    expect(page.locator("#quality")).to_have_text("在线大图 · 尚未离线保存")
    page.get_by_text("选择要离线保存的原页").click()
    page.get_by_role("checkbox", name="第 4 页").check()
    page.get_by_role("button", name="保存选中页的大图").click()
    expect(page.locator("#quality")).to_have_text("正在阅读本机大图")
    assert source.calls == ["/pse-feed", "/plates/1/4096", "/plates/3/4096", "/plates/3/4096"]
    book = client.get("/api/iiif/books").json["books"][0]
    data = client.get("/api/iiif/books/" + book["key"]).json
    assert [p["saved"] for p in data["pages"]] == [False, False, False, True]
    assert client.get(f'/api/iiif/books/{book["key"]}/pages/{data["pages"][-1]["key"]}/local').data == survey.plate("west")
    source.disconnect()
    page.reload()
    expect(page.locator("#quality")).to_have_text("正在阅读本机大图")
    expect(page.locator("#page")).to_have_value("3")
    assert source.calls == []
    page.get_by_role("button", name="上一页").click()
    expect(page.locator("#quality")).to_have_text("本页尚未保存，暂时无法从书目取图。")
    page.get_by_role("button", name="下一页").click()
    expect(page.locator("#quality")).to_have_text("正在阅读本机大图")
    assert source.calls == ["/plates/2/4096"]


def test_long_atlas_selects_across_ranges_without_fetching_intermediate_pages(collection, reader_browser):
    from playwright.sync_api import expect

    _, _, source = collection
    base, page = reader_browser
    page.goto(base + "/opds?url=" + survey.BASE + "long-feed")
    page.get_by_role("button", name="逐页阅读 · 1000 页").click()
    expect(page.locator("#quality")).to_have_text("在线大图 · 尚未离线保存")
    jump = page.get_by_role("spinbutton", name="跳到页码")
    expect(jump).to_have_value("2")
    jump.fill("1001")
    jump.press("Enter")
    assert not jump.evaluate("e => e.validity.valid")
    jump.fill("1000")
    jump.press("Enter")
    expect(page.locator("#scan")).to_have_attribute("alt", "第 1000 页")
    expect(page.locator("#quality")).to_have_text("在线大图 · 尚未离线保存")
    assert source.calls == ["/long-feed", "/atlas/1/4096", "/atlas/999/4096"]
    assert page.locator("#pages input").count() == 0
    page.get_by_text("选择要离线保存的原页").click()
    group = page.get_by_label("离线选页范围")
    expect(group).to_have_value("950")
    expect(page.locator("#pages input")).to_have_count(50)
    page.get_by_label("第 1000 页", exact=True).check()
    group.select_option("0")
    page.get_by_label("第 17 页", exact=True).check()
    group.select_option("950")
    expect(page.locator("#chosen")).to_have_text("已选 2 页")
    expect(page.get_by_label("第 1000 页", exact=True)).to_be_checked()
    page.get_by_role("button", name="保存选中页的大图").click()
    expect(page.locator("#status")).to_have_text("所选大图已保存到本机")
    expect(page.locator("#range")).to_have_text("已保存页：17、1000")
    assert source.calls[-2:] == ["/atlas/999/4096", "/atlas/16/4096"]
    source.disconnect()
    page.reload()
    expect(page.locator("#quality")).to_have_text("正在阅读本机大图")
    expect(jump).to_have_value("1000")
    jump.fill("17")
    jump.press("Enter")
    expect(page.locator("#scan")).to_have_attribute("alt", "第 17 页")
    expect(page.locator("#quality")).to_have_text("正在阅读本机大图")
    assert source.calls == []


@pytest.mark.parametrize("url,count", [
    ("https://survey.example/page", 4), ("https://{pageNumber}.example/p", 4),
    ("https://survey.example/{pageNumber}/{other}", 4), ("https://survey.example/{pageNumber}", 0),
    ("https://survey.example/{pageNumber}", 10001),
])
def test_bad_stream_never_opens_a_blank_reader(collection, url, count):
    client, _, source = collection
    assert client.post("/api/opds/stream", json={"url":url, "count":count, "mime":"image/png", "title":"地图"}).status_code == 400
    assert not client.get("/api/iiif/books").json["books"]
    assert source.calls == []
