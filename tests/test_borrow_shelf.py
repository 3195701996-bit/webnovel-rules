"""Real credentials and a disposable Chrome profile against a disposable local library."""
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import time
from contextlib import contextmanager
from zipfile import ZipFile

import pytest
import requests
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def server(root, password, port=0):
    address = root / "address"
    address.unlink(missing_ok=True)
    command = """
import sys
from pathlib import Path
from werkzeug.serving import make_server
from app import app
server = make_server('127.0.0.1', int(sys.argv[2]), app, threaded=True)
Path(sys.argv[1]).write_text(str(server.server_port))
server.serve_forever()
"""
    env = dict(os.environ, WR_DATA_DIR=str(root / "data"), WR_SOURCES_DIR=str(root / "sources"),
               WR_PROFILE="desktop", WR_DEFER_INIT="1", WR_DISABLE_BACKGROUND="1", WR_AUTH_PASSWORD=password)
    with (root / "server.log").open("a") as log:
        process = subprocess.Popen([sys.executable, "-c", command, str(address), str(port)], cwd=ROOT,
                                   env=env, stdout=log, stderr=log)
        try:
            for _ in range(200):
                if address.exists() and address.read_text().strip():
                    break
                assert process.poll() is None, (root / "server.log").read_text()
                time.sleep(.05)
            yield int(address.read_text())
        finally:
            process.terminate()
            process.wait(10)


def test_requires_configured_owner_password(tmp_path):
    with server(tmp_path, "") as port:
        url = f"http://127.0.0.1:{port}/borrow/setup"
        assert "请先在 Web 服务配置" in requests.get(url, timeout=5).text
        assert not requests.post(url, data={"password": "123"}, timeout=5).cookies


def seed(base, password, root):
    client = requests.Session()
    assert client.post(base + "/login", data={"password": password}).ok
    keys = {}
    for title, color in [("河谷记录", "blue"), ("机主私藏", "red")]:
        response = client.post(base + "/api/books/import", params={"filename": title + ".txt"},
                               data=f"第一章 河岸\n{title}的正文。\n".encode())
        assert response.status_code == 201, response.text
        keys[title] = key = response.json()["key"]
        directory = root / "data" / "books" / key
        cover = io.BytesIO()
        Image.new("RGB", (22, 30), color).save(cover, "PNG")
        name = hashlib.sha256(cover.getvalue()).hexdigest() + ".png"
        (directory / "assets").mkdir(exist_ok=True)
        (directory / "assets" / name).write_bytes(cover.getvalue())
        state_file = directory / "_state.json"
        state = json.loads(state_file.read_text())
        state["book"]["epub_cover"] = name
        state_file.write_text(json.dumps(state))
    pages = io.BytesIO()
    with ZipFile(pages, "w") as archive:
        image = io.BytesIO()
        Image.new("RGB", (32, 40), "green").save(image, "PNG")
        archive.writestr("山线/01.png", image.getvalue())
    response = client.post(base + "/api/manga/import", params={"filename": "山线图集.cbz"}, data=pages.getvalue())
    assert response.status_code == 201, response.text
    progress = root / "data" / "book_progress.json"
    progress.write_text(json.dumps({keys["机主私藏"]: {"idx": 1, "pct": 63, "name": "私藏位置"}}))
    return keys, progress


def test_browser_handoff_and_cold_restart(tmp_path):
    pw = secrets.token_hex(12)
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    with playwright.sync_playwright() as browser:
        def open_profile():
            ctx = browser.chromium.launch_persistent_context(str(tmp_path / "profile"), channel="chrome",
                                                              viewport={"width": 900, "height": 700})
            ctx.set_default_timeout(7000)
            ctx.route("**/*", lambda r: r.continue_() if r.request.url.startswith(base + "/") else r.abort())
            return ctx

        with server(tmp_path, pw) as port:
            base = f"http://127.0.0.1:{port}"
            keys, progress = seed(base, pw, tmp_path)
            previous = progress.read_bytes()
            ctx = open_profile()
            try:
                page = ctx.pages[0]
                page.goto(base + "/library?view=settings")
                page.locator('[name=password]').fill(pw)
                page.get_by_role("button").click()
                page.goto(base + "/library?view=settings")
                page.get_by_role("link", name="临时借阅书架").click()
                other = ctx.new_page()
                other.goto(base + "/library?view=settings")
                other.get_by_role("link", name="临时借阅书架").click()
                expect(other.get_by_text("机主私藏", exact=False)).to_be_visible()
                for title in ("河谷记录", "山线图集"):
                    page.get_by_role("checkbox", name=title, exact=False).check()
                page.get_by_label("机主访问密码").fill(pw)
                page.get_by_role("button", name="开始借阅").click()
                expect(page.get_by_role("heading", name="临时借阅书架")).to_be_visible()
                expect(other.get_by_role("button", name="本次阅读记录")).to_be_visible()
                assert "机主私藏" not in page.content() and "机主私藏" not in other.content()
                for title in ("河谷记录", "山线图集"):
                    img = page.get_by_role("img", name=title + "封面")
                    assert img.evaluate("img => img.decode().then(() => img.naturalWidth > 0)")
                page.get_by_role("button", name="本次阅读记录").click()
                expect(page.get_by_text("没有匹配的借阅作品")).to_be_visible()
                page.get_by_role("button", name="全部借阅作品").click()
                page.get_by_label("搜索借阅作品").fill("机主")
                expect(page.get_by_text("没有匹配的借阅作品")).to_be_visible()
                page.get_by_label("搜索借阅作品").fill("")
                page.get_by_role("link", name="河谷记录", exact=False).click()
                page.locator("li a").first.click()
                expect(page.get_by_text("河谷记录的正文。")).to_be_visible()
                page.get_by_role("link", name="返回借阅书架").click()
                page.get_by_role("button", name="本次阅读记录").click()
                expect(page.get_by_role("link", name="河谷记录", exact=False)).to_be_visible()
                expect(page.get_by_role("link", name="山线图集", exact=False)).to_be_hidden()
                page.get_by_role("button", name="全部借阅作品").click()
                page.get_by_role("link", name="山线图集", exact=False).click()
                page.locator("li a").first.click()
                assert page.get_by_role("img", name="第 1 页").evaluate("img => img.decode().then(() => img.naturalWidth)")
                private = base + "/api/books/" + keys["机主私藏"]
                assert ctx.request.get(private).status == 403
                assert ctx.request.delete(private).status == 403
                assert ctx.request.get(base + "/borrow/book/3").status == 404
                assert ctx.request.get(base + "/api/books/" + keys["机主私藏"] + "/cover").status == 403
                other.go_back()
                expect(other.get_by_role("button", name="本次阅读记录")).to_be_visible()
                assert all(c["name"] != "wr_auth" for c in ctx.cookies())
            finally:
                ctx.close()

        with server(tmp_path, pw, port):
            ctx = open_profile()
            try:
                page = ctx.pages[0]
                page.goto(base + "/library?view=settings")
                expect(page.get_by_role("button", name="本次阅读记录")).to_be_visible()
                page.get_by_text("机主结束借阅", exact=True).click()
                page.get_by_label("机主访问密码").fill("wrong")
                page.get_by_role("button", name="验证并结束借阅").click()
                expect(page.get_by_role("alert")).to_contain_text("密码错误")
                assert "机主私藏" not in page.content()
                page.get_by_label("机主访问密码").fill(pw)
                page.get_by_role("button", name="验证并结束借阅").click()
                expect(page.get_by_role("heading", name="设置", exact=True)).to_be_visible()
                assert ctx.request.get(private).ok and progress.read_bytes() == previous
                assert not list((tmp_path / "data/borrow_sessions").glob("*.json"))
            finally:
                ctx.close()
