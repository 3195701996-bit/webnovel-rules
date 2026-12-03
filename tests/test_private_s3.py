import os
import sqlite3
from contextlib import closing
from threading import Thread
from urllib.parse import parse_qs, urlsplit

import pytest
from playwright.sync_api import expect

from engine import private_s3, private_dav
from s3_books_fixture import ACCESS, SECRET, BUCKET, PREFIX, SUB, TITLE, TEXT, Recorder
from test_book_transfer import libraries as libraries


@pytest.fixture
def service():
    origin = os.environ.get("S3_BOOKS_TEST_ORIGIN")
    if not origin:
        pytest.skip("需要已填充测试样书的本机 S3 对象服务")
    with Recorder(("127.0.0.1", 0), origin) as proxy:
        thread = Thread(target=proxy.serve_forever, daemon=True)
        thread.start()
        try:
            yield proxy
        finally:
            proxy.shutdown()
            thread.join()


def settings(proxy):
    return dict(
        kind="s3",
        name="个人潮汐书库",
        url=f"http://127.0.0.1:{proxy.server_port}",
        bucket=BUCKET,
        prefix=PREFIX,
        region="us-east-1",
        username=ACCESS,
        password=SECRET,
    )


def test_private_s3_browser_pagination_and_offline(service, libraries, reader_browser, tmp_path):
    client, use = libraries
    data = use("s3")
    base, page = reader_browser
    page.set_viewport_size({"width": 320, "height": 740})
    page.goto(base)
    page.get_by_role("link", name="个人 S3 书库").click()
    fields = settings(service)
    for key in ("name", "url", "bucket", "prefix", "region", "username", "password"):
        page.locator(f'#connect [name="{key}"]').fill(fields[key])
    page.get_by_role("button", name="验证并保存位置").click()
    page.get_by_role("button", name="目录 · " + SUB).wait_for()
    assert page.locator("[name=password]").input_value() == ""
    page.reload()
    page.get_by_role("button", name=fields["name"], exact=True).click()
    page.get_by_role("button", name="目录 · " + SUB).click()
    expect(page.get_by_role("status")).to_contain_text("本页没有支持的作品")
    page.get_by_role("button", name="下一页").click()
    expect(page.get_by_role("button", name="取回 · " + TITLE)).to_be_visible()
    page.get_by_role("button", name="上一页").click()
    expect(page.get_by_role("status")).to_contain_text("本页没有支持的作品")
    page.get_by_role("button", name="下一页").click()
    expect(page.locator("#number")).to_have_text("第 2 页")
    page.screenshot(path=tmp_path / "s3-directory.png")
    assert all(r["method"] == "LIST" and r["prefix"].startswith(PREFIX) for r in service.seen)
    assert sum(r["continued"] for r in service.seen) == 2
    page.get_by_role("button", name="取回 · " + TITLE).click()
    expect(page.get_by_role("button", name="加入书架")).to_be_visible()
    assert service.seen[-1] == dict(
        method="GET", path=f"/{BUCKET}/{PREFIX}{SUB}/{TITLE}", prefix="", continued=False, conditional=True
    )
    assert sum(r["method"] == "GET" for r in service.seen) == 1
    service.shutdown()
    service.server_close()
    assert client.get("/api/private-files").json["items"] == []
    roots = client.get("/api/private-files?kind=s3").json["items"]
    assert len(roots) == 1 and set(roots[0]) == {"id", "name"}
    assert (data / "private-dav/connections.sqlite3").stat().st_mode & 0o077 == 0
    from server import backup_archive

    (data / "book_progress.json").write_text("{}")
    exported = backup_archive.capture(data, data / "sources", "2026-12-02")
    assert backup_archive.unpack(exported) == {"book_progress.json": b"{}"}
    page.get_by_role("button", name="加入书架").click()
    page.get_by_role("link", name="打开本地作品").click()
    key = parse_qs(urlsplit(page.url).query)["key"][0]
    assert (data / "books" / key / "original.txt").read_bytes() == TEXT.encode()
    assert client.delete("/api/private-files/" + roots[0]["id"]).json["ok"]
    page.get_by_role("link", name="第2章 归航", exact=False).click()
    expect(page.locator("#paper")).to_contain_text("灯船回到第二座浮标。")
    page.evaluate("readerLayout.seek(35)")
    page.wait_for_function(
        "async path => (await (await fetch(path)).json()).idx===2", arg="/api/books/" + key + "/progress"
    )
    page.goto(base + "/library?tab=downloaded")
    page.locator(f'.read-btn[data-key="{key}"]').click()
    expect(page.locator("#paper")).to_contain_text("灯船回到第二座浮标。")
    page.screenshot(path=tmp_path / "s3-offline.png")


def test_s3_coexists_with_saved_dav_and_excludes_transfer_packages(service, libraries):
    client, use = libraries
    folder = use("mixed") / "private-dav"
    folder.mkdir()
    # A saved location from before S3 had no provider metadata.
    with closing(sqlite3.connect(folder / "connections.sqlite3")) as conn, conn:
        conn.execute("CREATE TABLE roots(id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, "
                     "username TEXT NOT NULL, password TEXT NOT NULL)")
        conn.execute("INSERT INTO roots VALUES ('old', 'DAV', 'https://dav.invalid/books', 'user', 'secret')")

    added = client.post("/api/private-files", json=settings(service))
    assert added.status_code == 201
    root = added.json["id"]
    assert client.get("/api/private-files").json["items"] == [{"id": "old", "name": "DAV"}]
    assert client.get("/api/private-files?kind=s3").json["items"] == [{"id": root, "name": "个人潮汐书库"}]
    assert "转移包.wnbook" not in [row["name"] for row in added.json["items"]]
    seen = list(service.seen)
    assert client.post(f"/api/private-files/{root}/select", json={"path": ["转移包.wnbook"]}).status_code == 400
    assert client.post(f"/api/private-files/{root}/save-book").status_code == 400
    assert service.seen == seen
    assert client.delete("/api/private-files/" + root).json["ok"]
    assert client.get("/api/private-files").json["items"] == [{"id": "old", "name": "DAV"}]


def test_object_service_checks_signature_and_bucket_permission(service, libraries):
    client, use = libraries
    use("s3")
    fields = settings(service)
    for change in (dict(password="invalid-signature"), dict(bucket="other-library")):
        result = client.post("/api/private-files", json={**fields, **change})
        assert result.status_code == 403 and SECRET not in result.get_data(as_text=True)
    assert client.get("/api/private-files?kind=s3").json["items"] == []


@pytest.mark.parametrize("path", [[".."], ["a/b"], [""], ["\\file"], ["file\x00"]])
def test_object_path_stays_inside_configured_prefix(path):
    with pytest.raises(private_dav.DavError):
        private_s3.parts(path)


def test_selected_epub_and_cbz_import_through_the_local_readers(service, libraries):
    from pathlib import Path
    from zipfile import ZipFile

    client, use = libraries
    directory = use("s3")
    added = client.post("/api/private-files", json=settings(service))
    assert added.status_code == 201
    base = "/api/private-files/" + added.json["id"]
    rows = client.post(base + "/browse", json={"path": ["附录"]}).json["items"]
    assert [r["name"] for r in rows] == ["单页.cbz", "章图.epub"]
    for book in rows:
        selected = client.post(
            base + "/select", json=dict(path=["附录", book["name"]], etag=book["etag"], size=book["size"])
        )
        transfer = "/api/private-files/transfers/" + selected.json["token"]
        assert client.post(transfer + "/fetch").json["bytes"] == book["size"]
        saved = client.post(transfer + "/import").json
        assert client.post(transfer + "/import").json == saved
        if book["name"].endswith(".epub"):
            sample = (
                Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets/anthology/b.epub"
            )
            assert (directory / "books" / saved["key"] / "original.epub").read_bytes() == sample.read_bytes()
            assert "乙卷的岸灯。" in client.get("/api/books/" + saved["key"] + "/chapter/1").json["content"]
        else:
            assert saved["source"] == "local_cbz"
            copies = list((directory / "manga").rglob("*.cbz"))
            assert len(copies) == 1
            with ZipFile(copies[0]) as pages:
                assert pages.read("01.jpg").startswith(b"\xff\xd8")
    assert [r["path"] for r in service.seen if r["method"] == "GET"] == [
        f"/{BUCKET}/{PREFIX}附录/{r['name']}" for r in rows
    ]


def test_stale_object_is_not_published(service, libraries):
    client, use = libraries
    directory = use("s3")
    added = client.post("/api/private-files", json=settings(service))
    base = "/api/private-files/" + added.json["id"]
    selected = client.post(
        base + "/select", json={"path": [SUB, TITLE], "size": len(TEXT.encode()), "etag": '"earlier-version"'}
    )
    transfer = "/api/private-files/transfers/" + selected.json["token"]
    response = client.post(transfer + "/fetch")
    assert response.status_code == 409 and "版本" in response.json["error"]
    assert client.post(transfer + "/import").status_code == 410
    assert not list((directory / "private-dav").glob("*.part"))
    assert not list((directory / "books").glob("local_*"))


def test_literal_key_prefix_is_respected_for_listing_and_fetch(service, libraries):
    client, use = libraries
    use("s3")
    fields = settings(service)
    fields["prefix"] = PREFIX + SUB + "/潮汐"
    added = client.post("/api/private-files", json=fields)
    assert added.status_code == 201
    assert [row["name"] for row in added.json["items"]] == [TITLE]
    base = "/api/private-files/" + added.json["id"]
    before = list(service.seen)
    assert client.post(base + "/select", json={"path": ["留在桶中.epub"]}).status_code == 400
    assert service.seen == before
    book = added.json["items"][0]
    selected = client.post(
        base + "/select", json={"path": [TITLE], "etag": book["etag"], "size": book["size"]}
    )
    transfer = "/api/private-files/transfers/" + selected.json["token"]
    assert client.post(transfer + "/fetch").json["bytes"] == len(TEXT.encode())
    assert service.seen[-1]["path"] == f"/{BUCKET}/{PREFIX}{SUB}/{TITLE}"


def test_temporary_credentials_nondefault_port_and_escaped_object_match_sigv4_reference(monkeypatch):
    from datetime import datetime

    class FixedDate(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2020, 1, 2, 3, 4, 5, tzinfo=tz)

    monkeypatch.setattr(private_s3, "datetime", FixedDate)
    monkeypatch.setattr(private_dav, "exchange", lambda origin, method, uri, headers, **kw: (uri, headers))
    client = private_s3.Directory(
        "https://example.invalid:8443",
        "EXAMPLEID",
        "example-secret",
        BUCKET,
        "",
        "us-east-1",
        "example+session/token=",
    )
    uri, headers = client.request("GET", ["书 #+%.txt"], '"v1"')
    assert uri == "/reader-books/%E4%B9%A6%20%23%2B%25.txt"
    # Independently signed by botocore S3SigV4Auth with the same synthetic credentials and date.
    assert headers["Authorization"] == (
        "AWS4-HMAC-SHA256 Credential=EXAMPLEID/20200102/us-east-1/s3/aws4_request, "
        "SignedHeaders=host;if-match;x-amz-content-sha256;x-amz-date;x-amz-security-token, "
        "Signature=c30a147b09ee1605c9ef6c2dd732e79cebcef0e456f29115418440585cc5965b"
    )
