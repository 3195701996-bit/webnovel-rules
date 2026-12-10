"""The shared transfer routes and actual Chrome UI against an encrypted SMB service."""
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from test_book_transfer import libraries as libraries
from test_private_smb import server as server
from smb_device_fixture import TITLE, TEXT


def connect(client, server):
    result = client.post("/api/private-files", json=server.connection())
    assert result.status_code == 201, result.json
    return "/api/private-files/" + result.json["id"]


def select(client, base, path):
    reply = client.post(base + "/browse", json={"path": path[:-1]})
    assert reply.status_code == 200, reply.json
    file = next(r for r in reply.json["items"] if r["name"] == path[-1])
    reply = client.post(base + "/select", json={"path": path, "size": file["size"], "etag": file["etag"]})
    assert reply.status_code == 201, reply.json
    return "/api/private-files/transfers/" + reply.json["token"]


def test_smb_import_is_scoped_versioned_and_keeps_original_after_disconnect(server, libraries):
    client, use = libraries
    data = use("smb-api")
    folder = server.share / "观测 & 海岸"
    folder.mkdir()
    (folder / TITLE).write_text(TEXT)
    (server.share / "未选择.txt").write_text("do not import")
    base = connect(client, server)
    assert client.get("/api/private-files").json == {"items": []}
    assert client.get("/api/private-files?kind=s3").json == {"items": []}
    listed = client.get("/api/private-files?kind=smb")
    assert listed.json == {"items": [{"id": base.rsplit("/", 1)[-1], "name": "海岸共享"}]}
    assert server.password not in listed.get_data(as_text=True)
    assert (data / "private-dav/connections.sqlite3").stat().st_mode & 0o077 == 0
    assert client.post(base + "/save-book").status_code == 400
    for bad in ([".."], ["x\\other"], ["not.txt:stream"]):
        assert client.post(base + "/browse", json={"path": bad}).status_code == 400
    op = select(client, base, [folder.name, TITLE])
    # Selection never publishes the work before fetching and confirmation.
    assert not list((data / "books").glob("local_*"))
    fetched = client.post(op + "/fetch")
    assert fetched.status_code == 200 and fetched.json["bytes"] == len(TEXT.encode())
    server.close()
    result = client.post(op + "/import")
    assert result.status_code == 200, result.json
    saved = result.json
    assert client.post(op + "/import").json == saved
    assert (data / "books" / saved["key"] / "original.txt").read_bytes() == TEXT.encode()
    book = client.get("/api/books/" + saved["key"]).json
    assert [r["name"] for r in book["chapters"]] == ["第1章 出航", "第2章 归航"]
    assert "灯船回到第二座浮标。" in client.get("/api/books/" + saved["key"] + "/chapter/2").json["content"]
    assert client.post(op + "/cancel").status_code == 409
    assert client.delete(base).json["ok"]
    assert client.get("/api/private-files?kind=smb").json == {"items": []}
    assert (data / "books" / saved["key"] / "original.txt").read_bytes() == TEXT.encode()


def test_stale_smb_file_and_cancelled_selection_cannot_publish(server, libraries):
    client, use = libraries
    data = use("smb-stale")
    (server.share / TITLE).write_text(TEXT)
    base = connect(client, server)
    op = select(client, base, [TITLE])
    (server.share / TITLE).write_text(TEXT + "修订。")
    reply = client.post(op + "/fetch")
    assert reply.status_code == 409 and "版本" in reply.json["error"]
    assert client.post(op + "/import").status_code == 410
    op = select(client, base, [TITLE])
    assert client.post(op + "/cancel").json["ok"]
    assert client.post(op + "/fetch").status_code == 410
    assert client.post(op + "/import").status_code == 410
    op = select(client, base, [TITLE])
    assert client.delete(base).json["ok"]
    assert client.post(op + "/fetch").status_code == 410
    assert not list((data / "private-dav").glob("*.part"))
    assert not list((data / "books").glob("local_*"))
    with sqlite3.connect(data / "private-dav/connections.sqlite3") as conn:
        assert conn.execute("SELECT count(*) FROM smb_roots").fetchone()[0] == 0
        assert conn.execute("SELECT count(*) FROM roots").fetchone()[0] == 0


def test_smb_credentials_require_owner_and_kind_is_explicit(server, libraries):
    client, use = libraries
    use("smb-owner")
    assert client.post("/api/private-files", json=server.connection(),
                       environ_base={"REMOTE_ADDR": "203.0.113.28"}).status_code == 403
    wrong = client.post("/api/private-files", json={**server.connection(), "password": "wrong"})
    assert wrong.status_code == 403 and server.password not in wrong.get_data(as_text=True)
    for route in ("/private-files?kind=unknown", "/api/private-files?kind=unknown"):
        assert client.get(route).status_code == 400
    assert client.get("/api/private-files?kind=smb").json == {"items": []}


@pytest.mark.parametrize("format", ["epub", "pdf", "cbz"])
def test_smb_supported_originals_are_validated_and_read_locally(server, libraries, format):
    from io import BytesIO
    from zipfile import ZipFile
    from PIL import Image
    from test_cbz_import import archive, png
    assets = Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets"
    if format == "epub":
        raw = (assets / "local_formats/沿岸观测图记.epub").read_bytes()
    elif format == "pdf":
        raw = (assets / "pdf151/two-columns.pdf").read_bytes()
    else:
        raw = archive([("01.png", png("red")), ("02.png", png("blue"))])
    client, use = libraries
    data = use("smb-" + format)
    name = "观测原件." + format
    (server.share / name).write_bytes(raw)
    base = connect(client, server)
    op = select(client, base, [name])
    assert client.post(op + "/fetch").json["bytes"] == len(raw)
    server.close()
    saved = client.post(op + "/import")
    assert saved.status_code == 200, saved.json
    key = saved.json["key"]
    if format == "cbz":
        copies = list((data / "manga").rglob("*.cbz"))
        assert len(copies) == 1 and copies[0].read_bytes() == raw
        with ZipFile(copies[0]) as book:
            assert Image.open(BytesIO(book.read("02.png"))).convert("RGB").getpixel((0, 0)) == (0, 0, 255)
    else:
        assert client.get(f"/api/books/{key}/original").data == raw
        if format == "pdf":
            response = client.get(f"/api/pdf/{key}/page/2.png")
            assert response.status_code == 200
            assert Image.open(BytesIO(response.data)).width > 0
        else:
            assert "南岸测站记录" in client.get(f"/api/books/{key}/chapter/2").json["content"]


@pytest.mark.parametrize("width", [360, 1180])
def test_chrome_smb_entry_selected_file_and_offline_second_chapter(server, libraries, reader_browser, tmp_path, width):
    # Browser plugin not available: use the repository's actual Chrome fixture.
    client, use = libraries
    data = use("smb-browser")
    folder = server.share / "观测 & 海岸"
    folder.mkdir()
    (folder / TITLE).write_text(TEXT)
    (folder / "不导入.txt").write_text("leave on server")
    base, page = reader_browser
    errors = []
    page.on("pageerror", lambda err: errors.append(str(err)))
    page.on("console", lambda msg: errors.append(msg.text) if msg.type in ("error", "warning") else None)
    page.set_viewport_size({"width": width, "height": 820})
    page.goto(base)
    page.get_by_role("link", name="局域网书库 · SMB").click()
    expect(page).to_have_title("局域网书库 · SMB")
    assert urlsplit(page.url).path == "/private-files"
    for field in ("name", "url", "username", "password"):
        page.locator(f'#connect [name="{field}"]').fill(server.connection()[field])
    page.get_by_role("button", name="验证并保存位置").click()
    page.get_by_role("button", name="目录 · " + folder.name).click()
    expect(page.get_by_role("button", name="取回 · " + TITLE)).to_be_visible()
    assert page.locator("[name=password]").input_value() == ""
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.screenshot(path=tmp_path / f"smb-directory-{width}.png", full_page=True)
    page.get_by_role("button", name="取回 · " + TITLE).click()
    expect(page.get_by_role("button", name="加入书架")).to_be_visible()
    server.close()
    page.get_by_role("button", name="加入书架").click()
    page.get_by_role("link", name="打开本地作品").click()
    key = parse_qs(urlsplit(page.url).query)["key"][0]
    assert (data / "books" / key / "original.txt").read_bytes() == TEXT.encode()
    page.get_by_role("link", name="第2章 归航", exact=False).click()
    expect(page.locator("#paper")).to_contain_text("灯船回到第二座浮标。")
    page.wait_for_function("async url => (await (await fetch(url)).json()).idx===2",
                           arg="/api/books/" + key + "/progress")
    page.goto(base + "/library?tab=downloaded")
    page.locator(f'.read-btn[data-key="{key}"]').click()
    expect(page.locator("#paper")).to_contain_text("灯船回到第二座浮标。")
    assert not errors
    page.screenshot(path=tmp_path / f"smb-offline-{width}.png")
