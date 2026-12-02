from concurrent.futures import ThreadPoolExecutor
import shutil
import ssl
import subprocess
from threading import Thread
from urllib.parse import parse_qs, unquote, urlsplit

import pytest
from playwright.sync_api import expect

from dav_fixture import ROOT, SUB, TITLE, Library
from engine import private_dav as dav
from test_book_transfer import libraries as libraries
from test_epub_import import illustrated_epub
from test_cbz_import import archive, png


@pytest.fixture
def remote():
    with Library() as server:
        runner = Thread(target=server.serve_forever, daemon=True)
        runner.start()
        try:
            yield server
        finally:
            server.release.set()
            server.shutdown()
            runner.join()


@pytest.fixture
def shelf(libraries):
    client, use = libraries
    return client, use("dav")


def fields(remote):
    return dict(name="观测站", url=f"http://127.0.0.1:{remote.server_port}{ROOT}", username="fixture", password="local-only")


def connect(client, remote):
    reply = client.post("/api/private-files", json=fields(remote))
    assert reply.status_code == 201, reply.json
    return "/api/private-files/" + reply.json["id"]


def transfer(client, base, name):
    rows = client.post(base + "/browse", json={"path":[SUB]}).json["items"]
    row = next(r for r in rows if r["name"] == name)
    res = client.post(base + "/select", json=dict(path=[SUB, name], size=row["size"], etag=row["etag"]))
    assert res.status_code == 201, res.json
    return "/api/private-files/transfers/" + res.json["token"]


def test_chrome_cancel_then_offline_resume(remote, shelf, reader_browser, tmp_path):
    client, data = shelf
    base, page = reader_browser
    page.set_viewport_size({"width":390,"height":800})
    page.goto(base)
    page.get_by_role("link", name="私有文件 · WebDAV").click()
    expect(page).to_have_title("私有文件 · WebDAV")
    for label, key in (("位置名称","name"),("授权目录地址","url"),("账号","username"),("密码或应用专用密码","password")):
        page.get_by_label(label, exact=True).fill(fields(remote)[key])
    page.get_by_role("button", name="验证并保存位置").click()
    page.get_by_role("button", name="目录 · " + SUB).click()
    slow = page.get_by_role("button", name="取回 · 慢速.txt")
    expect(slow).to_be_visible()
    assert all(r[0] == "PROPFIND" and r[3] == "1" and r[2] for r in remote.calls)
    page.screenshot(path=tmp_path/"directory.png")
    slow.click()
    page.wait_for_timeout(250)
    assert remote.started.wait(3)
    page.get_by_role("button", name="取消取回").click()
    expect(page.get_by_role("status")).to_have_text("已取消，作品未加入书架")
    assert not list((data/"private-dav").glob("*.part"))
    assert not list((data/"books").glob("local_*"))
    remote.release.set()
    page.get_by_role("button", name="取回 · " + TITLE + ".txt").click()
    expect(page.get_by_role("button", name="加入书架")).to_be_visible()
    remote.shutdown()
    remote.server_close()
    page.get_by_role("button", name="加入书架").click()
    page.get_by_role("link", name="打开本地作品").click()
    key = parse_qs(urlsplit(page.url).query)["key"][0]
    chapters = client.get("/api/books/"+key).json["chapters"]
    page.get_by_role("link", name="第2章 归航", exact=False).click()
    expect(page.locator("#paper")).to_contain_text("灯船回到第二座浮标。")
    page.wait_for_function("document.querySelector('#paper h1')?.textContent.includes('归航')")
    page.evaluate("readerLayout.seek(35)")
    # The reader's normal save is debounced and the last short chapter fits on screen.
    page.wait_for_timeout(1800)
    progress = client.get("/api/books/"+key+"/progress").json
    assert progress["idx"] == 2 and progress["chapter_url"] == chapters[1]["url"]
    page.goto(base+"/library?tab=downloaded")
    page.locator(f'.read-btn[data-key="{key}"]').click()
    expect(page.locator("#paper")).to_contain_text("灯船回到第二座浮标。")
    page.screenshot(path=tmp_path/"offline.png", animations="disabled")
    assert sum(call[0] == "GET" for call in remote.calls) == 2
    assert all("未选择" not in unquote(call[1]) for call in remote.calls)
    assert not list((data/"private-dav").glob("*.part"))


@pytest.mark.parametrize("bad", ["..", ".", "folder/file", "x%2Fy", "x\\y", "\x01bad", "?", "#frag"])
def test_path_parts_validate_before_network(bad):
    with pytest.raises(dav.DavError): dav.segments([bad])


def test_target_scope_credentials_and_authorization(shelf, remote):
    client, data = shelf
    url = fields(remote)["url"]
    cfg = dav.Directory(url, "fixture", "local-only")
    for href in ("../elsewhere", "/elsewhere/a", "/cabinet/a%2Fb", "//other.invalid/a", "https://other.invalid/a",
                 "/cabinet/%252e", "/cabinet/a?query", "/cabinet/a#fragment", "/cabinet/a%0A"):
        with pytest.raises(dav.DavError): cfg.member(href, ["cabinet"])
    for value in ("http://192.168.2.5/dav", "https://u:p@private.invalid/dav", url+"%2e%2e", url+"?key=a"):
        with pytest.raises(dav.DavError): dav.Directory(value, "fixture", "pass")
    assert client.post("/api/private-files", json={**fields(remote),"password":"wrong"}).status_code == 403
    assert client.get("/api/private-files").json["items"] == []
    base = connect(client, remote)
    assert client.post(base+"/browse", json={"path":[]}, headers={"Origin":"https://other.invalid"}).status_code == 403
    for route in ("/private-files", "/api/private-files", base + "/browse"):
        call = client.post if route.endswith("browse") else client.get
        assert call(route,environ_base={"REMOTE_ADDR":"192.0.2.5"}).status_code == 403
    listing = client.get("/api/private-files")
    assert listing.cache_control.no_store and set(listing.json["items"][0]) == {"id","name"}
    assert (data/"private-dav/connections.sqlite3").stat().st_mode & 0o077 == 0
    assert client.delete(base).json["ok"]
    assert client.post(base+"/browse",json={"path":[]}).status_code == 404


def test_cancel_race_etag_and_redirects(shelf, remote):
    client, data = shelf
    with Library() as other:
        th = Thread(target=other.serve_forever,daemon=True); th.start()
        try:
            remote.redirect = f"http://127.0.0.1:{other.server_port}/"
            remote.mode = "PROPFIND-redirect"
            assert client.post("/api/private-files", json=fields(remote)).status_code == 409
            remote.mode = ""
            base = connect(client, remote)
            for mode in ("GET-redirect","changed","short"):
                op = transfer(client,base,TITLE+".txt")
                remote.mode = mode
                assert client.post(op+"/fetch").status_code in (409,502)
                assert client.post(op+"/import").status_code == 410
                remote.mode = ""
            assert not other.calls
        finally:
            other.shutdown(); th.join()
    op = transfer(client,base,"慢速.txt")
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(lambda:client.application.test_client().post(op+"/fetch").status_code)
        assert remote.started.wait(4)
        assert client.post(op+"/import").status_code == 409
        assert client.post(op+"/cancel").json["ok"]
        try:
            assert future.result(3) == 410
        finally:
            remote.release.set()
    assert client.post(op+"/import").status_code == 410
    op = transfer(client,base,TITLE+".txt")
    assert client.post(op+"/fetch").status_code == 200
    assert client.post(op+"/cancel").json["ok"]
    assert client.post(op+"/import").status_code == 410
    assert not list((data/"private-dav").glob("*.part"))
    assert not list((data/"books").glob("local_*"))


def test_scoped_epub_cbz_and_duplicate_import(shelf, remote):
    client, data = shelf
    epub = illustrated_epub()
    cbz = archive([("0001.png",png("teal"))])
    remote.files.update({"地图.epub":epub, "测线.cbz":cbz})
    base = connect(client, remote)
    for name in ("地图.epub","测线.cbz"):
        op = transfer(client,base,name)
        assert client.post(op+"/fetch").status_code == 200
        saved = client.post(op+"/import")
        assert saved.status_code == 200, saved.json
        assert saved.json["created"]
        assert client.post(op+"/import").json == saved.json
        assert client.post(op+"/cancel").status_code == 409
        if name.endswith(".epub"):
            assert (data/"books"/saved.json["key"]/"original.epub").read_bytes() == epub
        else:
            assert (data/"manga/downloads/local_cbz"/saved.json["key"]/"original.cbz").read_bytes() == cbz
        again = transfer(client,base,name)
        assert client.post(again+"/fetch").status_code == 200
        assert client.post(again+"/import").json["created"] is False
    assert not list((data/"private-dav").glob("*.part"))
    assert client.delete(base).status_code == 200
    assert list((data/"books").glob("local_*/original.epub"))
    assert list((data/"manga/downloads/local_cbz").glob("*/original.cbz"))


def test_https_requires_trusted_certificate_before_sending_credentials(tmp_path, monkeypatch):
    openssl = shutil.which("openssl")
    if not openssl:
        pytest.skip("需要 openssl 建立隔离 TLS 服务")
    cert, key, conf = (tmp_path / name for name in ("cert.pem", "key.pem", "local.cnf"))
    conf.write_text("[req]\ndistinguished_name=dn\nprompt=no\nx509_extensions=ext\n[dn]\nCN=localhost\n"
                    "[ext]\nsubjectAltName=IP:127.0.0.1\nbasicConstraints=critical,CA:TRUE\n"
                    "keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign\n"
                    "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid:always\n")
    subprocess.run([openssl, "req", "-new", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                    "-config", conf, "-keyout", key, "-out", cert], check=True, capture_output=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert, key)
    with Library() as remote:
        remote.socket = tls.wrap_socket(remote.socket, server_side=True)
        runner = Thread(target=remote.serve_forever, daemon=True)
        runner.start()
        try:
            address = fields(remote)["url"].replace("http:", "https:")
            directory = dav.Directory(address, "fixture", "local-only")
            with pytest.raises(dav.DavError, match="证书"):
                directory.browse([])
            assert not remote.calls
            monkeypatch.setenv("SSL_CERT_FILE", str(cert))
            assert directory.browse([])[0]["name"] == SUB
            assert remote.calls == [("PROPFIND", ROOT, True, "1", None)]
        finally:
            remote.shutdown()
            runner.join()
