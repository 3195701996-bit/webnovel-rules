from io import BytesIO
import os
from pathlib import Path
from threading import Thread
from urllib.parse import quote, unquote
from zipfile import ZipFile

import pytest
from playwright.sync_api import expect

from dav_fixture import ROOT, SUB
from novel_detail_web_actions import open_novel_tools
from test_book_transfer import libraries as libraries
from test_cbz_import import archive, png
from wnbook_dav_fixture import PackageDav

TITLE = "潮尺交接手册"
RAW = "第一章 复零\n复测东岸基准点。\n第二章 换班\n西岸测量员复核了铜尺刻线。\n".encode()


@pytest.fixture
def dav():
    with PackageDav() as remote:
        runner = Thread(target=remote.serve_forever, daemon=True)
        runner.start()
        try:
            yield remote
        finally:
            remote.shutdown()
            runner.join()


def settings(dav):
    return dict(name="本人测绘柜", username="fixture", password="local-only",
                url=f"http://127.0.0.1:{dav.server_port}{ROOT}{quote(SUB)}/")


def prepare(client, dav):
    root = client.post("/api/private-files", json=settings(dav)).json["id"]
    novel = client.post("/api/books/import?filename=" + TITLE + ".txt", data=RAW).json["key"]
    comic = client.post("/api/manga/import?filename=水尺图版.cbz",
                        data=archive([("板一/01.png", png("teal"))])).json["key"]
    return "/api/private-files/" + root, novel, comic


def send(client, root, **meta):
    preview = client.get("/api/transfer/preview", query_string=meta).json
    return client.post(root + "/save-book", query_string={**meta, "revision": preview["revision"]})


def configure_ui(page, base, dav):
    page.goto(base)
    page.get_by_role("link", name="私有文件 · WebDAV").click()
    for name, value in settings(dav).items():
        page.locator("#connect").locator(f'[name="{name}"]').fill(value)
    page.get_by_role("button", name="验证并保存位置").click()
    expect(page.locator("#path")).to_have_text("本人测绘柜")


def test_atomic_remote_write_and_no_overwrite(libraries, dav):
    client, use = libraries
    use("sender")
    root, novel, _ = prepare(client, dav)
    meta = dict(kind="novel", key=novel)
    dav.mode = "move-failed"
    assert send(client, root, **meta).status_code == 502
    assert dav.files == {}
    dav.mode = ""
    saved = send(client, root, **meta)
    assert saved.status_code == 200
    name = saved.json["name"]
    before = dav.files[name]
    assert ZipFile(BytesIO(before)).testzip() is None
    assert send(client, root, **meta).status_code == 409
    assert dav.files == {name: before}
    assert not [r for r in dav.calls if r[0] == "GET"]


def test_chrome_send_select_retry_repeat_and_read_offline(libraries, reader_browser, dav):
    client, use = libraries
    base, page = reader_browser
    use("sender")
    root, novel, comic = prepare(client, dav)
    progress = f"/api/books/{novel}/progress"
    assert client.post(progress, json=dict(idx=2, pct=67)).json["ok"]
    other = send(client, root, kind="manga", source="local_cbz", key=comic)
    assert other.status_code == 200, other.json
    page.goto(f"{base}/novel_detail?key={novel}")
    open_novel_tools(page)
    page.get_by_role("link", name="转移这本书").click()
    page.get_by_text("保存到我的 WebDAV", exact=True).click()
    page.get_by_role("button", name="保存本书到所选位置").click()
    expect(page.get_by_role("status")).to_contain_text("已保存到所选位置")
    name, = [n for n in dav.files if n != other.json["name"]]
    output = os.environ.get("WR_PRIVATE_BOOK_EVIDENCE")
    if output:
        for n, raw in dav.files.items():
            (Path(output) / n).write_bytes(raw)

    receiving = use("receiving")
    configure_ui(page, base, dav)
    get = page.get_by_role("button", name="取回 · " + name, exact=True)
    confirm = page.get_by_role("button", name="确认导入转移包")
    dest = receiving / "books" / novel
    partdir = receiving / "private-dav"
    dav.mode = "short"
    get.click()
    expect(page.get_by_role("status")).to_contain_text("未取完整")
    assert not dest.exists() and not list(partdir.glob("*.part"))
    dav.mode = ""
    get.click()
    expect(page.locator("#step")).to_contain_text("确认后加入本机书库")
    assert not dest.exists()
    page.get_by_role("button", name="取消取回").click()
    expect(page.get_by_role("status")).to_contain_text("已取消")
    assert not list((receiving / ".transfers").glob("*/manifest.json"))
    get.click()
    confirm.click()
    expect(page.get_by_role("link", name="打开本地作品")).to_be_visible()
    assert (dest / "original.txt").read_bytes() == RAW
    assert client.get(progress).json["pct"] == 67
    assert client.post(progress, json=dict(idx=1, pct=14)).json["ok"]
    get.click()
    expect(page.locator("#step")).to_contain_text("保留本机阅读进度")
    expect(page.locator("#step")).to_contain_text("已有不同记录：续读位置")
    if output:
        page.screenshot(path=Path(output) / "repeat.png", full_page=True)
    confirm.click()
    expect(page.get_by_role("status")).to_contain_text("保留阅读进度")
    assert client.get(progress).json["pct"] == 14 and client.get(progress).json["idx"] == 1
    assert not list((receiving / "manga/downloads").glob("*/*"))
    assert not list(partdir.glob("*.part"))
    assert not list((receiving / ".transfers").glob("*/manifest.json"))
    seen = [unquote(r[1]) for r in dav.calls if r[0] == "GET"]
    assert len(seen) == 4 and all(p.endswith("/" + name) for p in seen)
    dav.shutdown()
    dav.server_close()
    page.get_by_role("link", name="打开本地作品").click()
    page.get_by_role("link", name="第二章 换班", exact=False).click()
    expect(page.locator("#paper")).to_contain_text("西岸测量员复核了铜尺刻线")


def choose(client, root, name):
    items = client.post(root + "/browse", json={"path": []}).json["items"]
    row = next(r for r in items if r["name"] == name)
    result = client.post(root + "/select", json=dict(path=[name], size=row["size"], etag=row["etag"]))
    assert result.status_code == 201, result.json
    return "/api/private-files/transfers/" + result.json["token"]


def test_tampered_package_and_real_manga_file_conflict(libraries, dav):
    client, use = libraries
    use("from")
    root, _, comic = prepare(client, dav)
    name = send(client, root, kind="manga", source="local_cbz", key=comic).json["name"]
    good = dav.files[name]
    receiving = use("to")
    root = "/api/private-files/" + client.post("/api/private-files", json=settings(dav)).json["id"]
    dav.files[name] = good[:len(good)//2]
    job = choose(client, root, name)
    failed = client.post(job + "/fetch")
    assert failed.status_code == 400, failed.json
    assert not list((receiving / "private-dav").glob("*.part"))
    assert not list((receiving / ".transfers").glob("*/book"))
    assert not list((receiving / "manga/downloads").glob("*/*"))
    dav.files[name] = good
    job = choose(client, root, name)
    r = client.post(job + "/fetch").json["review"]
    assert r["status"] == "new"
    assert client.post(job + "/import", json={"revision": "old"}).status_code == 409
    assert not list((receiving / "manga/downloads").glob("*/*"))
    assert client.post(job + "/import", json={"revision": r["revision"]}).json["key"] == comic
    base = receiving / "manga/downloads/local_cbz" / comic
    page, = base.glob("*/*.png")
    assert page.read_bytes() == png("teal")
    page.write_bytes(png("orange"))
    job = choose(client, root, name)
    r = client.post(job + "/fetch").json["review"]
    assert r["status"] == "conflict"
    assert client.post(job + "/import", json={"revision": r["revision"]}).status_code == 409
    assert page.read_bytes() == png("orange")
    assert client.post(job + "/cancel").json["ok"]
    assert not list((receiving / ".transfers").glob("*/manifest.json"))


def test_open_returned_book_in_a_fresh_web_library(libraries, reader_browser, dav):
    from test_book_transfer import export
    import json

    client, use = libraries
    name = "回存.wnbook"
    returned = os.environ.get("WR_WNBOOK_ANDROID_RETURN")
    if returned:
        dav.files[name] = Path(returned).read_bytes()
    else:
        use("other-device")
        _, novel, _ = prepare(client, dav)
        assert client.post(f"/api/books/{novel}/progress", json=dict(idx=2, pct=34)).json["ok"]
        dav.files[name] = export(client, kind="novel", key=novel)
    with ZipFile(BytesIO(dav.files[name])) as book:
        manifest = json.loads(book.read("manifest.json"))
    dest = use("empty-web")
    base, page = reader_browser
    configure_ui(page, base, dav)
    page.get_by_role("button", name="取回 · " + name).click()
    page.get_by_role("button", name="确认导入转移包").click()
    expect(page.get_by_role("link", name="打开本地作品")).to_be_visible()
    key = manifest["key"]
    assert (dest / "books" / key / "original.txt").read_bytes() == RAW
    actual = client.get(f"/api/books/{key}/progress").json
    incoming = manifest["personal"]["progress"]
    assert (actual["idx"], actual["pct"]) == (incoming["idx"], incoming["pct"])
    assert actual["idx"] == 2
    dav.shutdown()
    dav.server_close()
    page.get_by_role("link", name="打开本地作品").click()
    page.get_by_role("link", name="第二章 换班", exact=False).click()
    expect(page.locator("#paper")).to_contain_text("西岸测量员复核了铜尺刻线")
