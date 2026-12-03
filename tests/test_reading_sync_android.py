"""Opt-in end-to-end test on an empty dedicated AVD and an independent real Chrome library."""

import hashlib
import os
import re
import shutil
import subprocess
import tarfile
import time
import xml.etree.ElementTree as ET
from io import BytesIO
from pathlib import Path
from urllib.parse import quote

import pytest
from playwright.sync_api import expect
from test_book_transfer import libraries as libraries  # noqa: PLC0414
from test_novel_annotations import select
from test_reading_sync import TEXT, TITLE, ok, save

SERIAL = os.environ.get("WR_BACKUP_QA_SERIAL", "")
ADB = shutil.which("adb") or str(Path.home() / "Library/Android/sdk/platform-tools/adb")


def run(*args):
    return subprocess.run(
        [ADB, "-s", SERIAL, *args], capture_output=True, check=True
    ).stdout


def shell(*args):
    return run("shell", *args).decode().strip()


def nodes():
    for _ in range(6):
        raw = run("exec-out", "uiautomator", "dump", "/dev/tty").decode()
        if "</hierarchy>" in raw:
            return ET.fromstring(
                raw.split("</hierarchy>", 1)[0] + "</hierarchy>"
            ).findall(".//node")
        time.sleep(0.5)
    raise AssertionError("无法读取隔离模拟器的界面")


def tap(word, scroll=False):
    for i in range(19):
        rows = nodes()
        selected = [
            n
            for n in rows
            if word in (n.get("text"), n.get("content-desc"), n.get("resource-id"))
        ]
        if selected:
            x, y, u, v = map(int, re.findall(r"\d+", selected[-1].get("bounds")))
            shell("input", "tap", str((x + u) // 2), str((y + v) // 2))
            time.sleep(0.35)
            return
        if scroll and i > 1:
            shell("input", "swipe", "506", "1939", "506", "556", "270")
        time.sleep(0.4)
    raise RuntimeError(word + ": " + "未找到控件")


def jsapi(p, url, method="GET", body=None):
    r = p.evaluate(
        """async ([url,method,body])=>{const r=await fetch(url,{method,...(body==null?{}:
    typeof body==='string'?{body}:{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})});return [r.status,await r.json()];}""",
        [url, method, body],
    )
    assert r[0] in (200, 201), (url, r[0], r[1].get("error"))
    return r[1]


def picker(click_name):
    for _ in range(9):
        rows = nodes()
        if any(n.get("package", "").endswith("documentsui") for n in rows):
            break
        time.sleep(0.4)
    if click_name and any(n.get("text") == click_name for n in rows):
        tap(click_name)
        return
    if not any(
        n.get("text") in ("Downloads", "下载", "下载内容")
        and n.get("resource-id", "").endswith("title")
        for n in rows
    ):
        nav = next(
            (
                n
                for n in rows
                if n.get("content-desc")
                in (
                    "Show roots",
                    "显示根目录",
                    "显示根文件夹",
                    "Open navigation drawer",
                )
            ),
            None,
        )
        if nav is not None:
            tap(nav.get("content-desc"))
            roots = nodes()
            dl = next(
                n for n in roots if n.get("text") in ("Downloads", "下载", "下载内容")
            )
            tap(dl.get("text"))
    if click_name:
        tap(click_name)
    else:
        tap("android:id/button1")


def mark(p, key, name):
    jsapi(p, "/api/books/" + key + "/bookmarks/" + name, "DELETE")


def test_phone_desktop(libraries, reader_browser, tmp_path):
    if not SERIAL:
        pytest.skip("set WR_BACKUP_QA_SERIAL for the dedicated empty emulator")
    assert SERIAL.startswith("emulator-") and run(
        "emu", "avd", "name"
    ).decode().splitlines()[0] in ("ReaderBackup081", "ReaderPages103")
    shell("am", "start", "-W", "-n", "com.webnovel.mobile/.MainActivity")
    tap("设置")
    tap("私人阅读备份", scroll=True)
    pid = shell("pidof", "com.webnovel.mobile")
    assert pid.isdigit()
    for _ in range(25):
        if "webview_devtools_remote_" + pid in shell("cat", "/proc/net/unix"):
            break
        time.sleep(0.3)
    port = (
        run("forward", "tcp:0", "localabstract:webview_devtools_remote_" + pid)
        .decode()
        .strip()
    )
    output = Path(os.environ.get("WR_BACKUP_QA_EVIDENCE", tmp_path))
    output.mkdir(exist_ok=True)
    a, use = libraries
    use("new-desktop")
    root, pc = reader_browser
    manuscript = TEXT + "".join(
        f"第{n}章 测站{n}\n第{n}站已完成岸线校核。\n" for n in range(4, 31)
    )
    key = ok(
        a.post(
            "/api/books/import?filename=" + quote(TITLE) + ".txt",
            data=manuscript.encode(),
        )
    )["key"]
    book = "/api/books/" + key
    save(a, book, 30, 82)
    anchor = ok(a.get(book + "/text-search?q=水准尺"))["items"][0]
    ok(a.post(book + "/bookmarks", json={"anchor": anchor}))
    mid = ok(a.get(book + "/bookmarks"))["items"][0]["id"]
    note = ok(a.post(book + "/annotations", json=select(a, book, "水准尺")))["item"]
    pc.goto(root + "/library?view=settings")
    pc.get_by_role("link", name="私人阅读备份").click()
    pc.locator("#device").fill("测线电脑")
    pc.locator("#enable").click()
    expect(pc.locator("#export")).to_be_visible()
    expect(pc.locator("#key")).to_be_visible()
    secret = pc.locator("#key").input_value()
    pc.locator("#reveal").click()
    with pc.expect_download() as download:
        pc.locator("#export").click()
    first = tmp_path / "pc081.wrreading"
    download.value.save_as(first)
    downloads = set(shell("ls", "/sdcard/Download").splitlines())
    assert downloads.isdisjoint(
        {"pc081.wrreading", "return081.wrreading", "私人阅读记录.wrreading"}
    ), "请使用空的验收下载目录"
    run("push", str(first), "/sdcard/Download/pc081.wrreading")
    browser = pc.context.browser.browser_type.connect_over_cdp(
        "http://127.0.0.1:" + port, no_defaults=True
    )
    phone = next(
        p
        for c in browser.contexts
        for p in c.pages
        if "/settings/reading-sync" in p.url
    )
    assert not jsapi(phone, "/api/reading-sync")["configured"]
    assert not jsapi(phone, "/api/books")["books"]
    assert phone.evaluate("navigator.userAgent.includes('; wv)')")
    assert (
        jsapi(
            phone,
            "/api/books/import?filename=" + quote(TITLE) + ".txt",
            "POST",
            manuscript,
        )["key"]
        == key
    )

    def disk_media():
        data = run(
            "exec-out",
            "run-as",
            "com.webnovel.mobile",
            "tar",
            "-c",
            "-f",
            "-",
            "-C",
            "files/runtime/books/" + key,
            ".",
        )
        with tarfile.open(fileobj=BytesIO(data)) as contents:
            return {
                member.name.removeprefix("./"): (
                    member.mtime,
                    hashlib.sha256(contents.extractfile(member).read()).hexdigest(),
                )
                for member in contents
                if member.isfile() and member.name.endswith((".txt", ".cache"))
            }

    original = disk_media()
    assert (
        original["original.txt"][1] == hashlib.sha256(manuscript.encode()).hexdigest()
    )
    phone.locator("#device").fill("测线手机")
    phone.locator("#secret").fill(secret)
    phone.locator("#enable").click()
    expect(phone.locator("#work option")).to_have_count(1)
    phone.locator("#archive").click(timeout=10000, no_wait_after=True)
    picker("pc081.wrreading")
    phone.locator("#preview").click()
    expect(phone.locator("#counts")).to_contain_text("可导入 2 条")
    expect(phone.locator("#conflicts")).to_contain_text("82%")
    phone.locator("[data-key=position]").select_option("file")
    phone.locator("#apply").click()
    expect(phone.locator("#status")).to_contain_text("导入 3 条")
    assert jsapi(phone, book + "/progress")["pct"] == 82
    assert (
        jsapi(phone, book + "/annotations/" + note["id"] + "/resolve", "POST", {})[
            "location"
        ]["quote"]
        == "水准尺"
    )
    assert jsapi(phone, book + "/progress")["idx"] == 30
    ch = jsapi(phone, book + "/chapter/12")
    jsapi(
        phone,
        book + "/progress",
        "POST",
        {"idx": 12, "pct": 9, "name": ch["name"], "chapter_url": ch["url"]},
    )
    mark(phone, key, mid)
    jsapi(
        phone,
        book + "/annotations/" + note["id"],
        "POST",
        {"revision": note["revision"], "note": "手机复核", "color": "green"},
    )
    save(a, book, 30, 94)
    ok(a.post(book + "/bookmarks/" + mid, json={"note": "电脑复测"}))
    ok(
        a.post(
            book + "/annotations/" + note["id"],
            json={"revision": note["revision"], "note": "电脑记录", "color": "green"},
        )
    )
    phone.locator("#export").click(no_wait_after=True)
    picker(None)
    for _ in range(32):
        listing = shell("ls", "-l", "/sdcard/Download")
        if re.search(r"[1-9][0-9]{2,}\s+\d{4}-.*私人阅读记录", listing):
            break
        time.sleep(0.4)
    names = shell("ls", "/sdcard/Download").splitlines()
    out = next(n for n in names if n.startswith("私人阅读记录"))
    second = tmp_path / "phone081.wrreading"
    run("pull", "/sdcard/Download/" + out, str(second))
    assert second.stat().st_size > 400 and second.read_text().startswith("WR-PRIVATE")
    pc.locator("#archive").set_input_files(second)
    pc.locator("#preview").click()
    expect(pc.locator("#counts")).to_contain_text("待选择 3 条")
    pc.locator("[data-key=position]").select_option("file")
    pc.locator('[data-key="mark/' + mid + '"]').select_option("local")
    pc.locator('[data-key="note/' + note["id"] + '"]').select_option("file")
    pc.screenshot(path=output / "desktop-conflict.png", full_page=True)
    pc.locator("#apply").click()
    expect(pc.locator("#status")).to_contain_text("导入 2 条")
    saved = ok(a.get(book + "/progress"))
    assert (saved["idx"], saved["pct"]) == (12, 9)
    assert ok(a.get(book + "/bookmarks"))["items"][0]["note"] == "电脑复测"
    assert ok(a.get(book + "/annotations"))["items"][0]["note"] == "手机复核"
    with pc.expect_download() as end:
        pc.locator("#export").click()
    endfile = tmp_path / "return081.wrreading"
    end.value.save_as(endfile)
    run("push", str(endfile), "/sdcard/Download/return081.wrreading")
    phone.goto(phone.url, wait_until="domcontentloaded")
    expect(phone.locator("#preview")).to_be_visible()
    phone.locator("#archive").click(no_wait_after=True)
    picker("return081.wrreading")
    phone.locator("#preview").click()
    expect(phone.locator("#counts")).to_contain_text("待选择 0 条")
    phone.locator("#apply").click()
    expect(phone.locator("#status")).to_contain_text("导入 1 条")
    assert jsapi(phone, book + "/bookmarks")["items"][0]["note"] == "电脑复测"
    for _ in range(2):
        phone.locator("#preview").click()
        expect(phone.locator("#counts")).to_contain_text("待选择 0 条")
        phone.locator("#apply").click()
        expect(phone.locator("#status")).to_contain_text("导入 0 条")
        current = jsapi(phone, book + "/progress")
        assert (current["idx"], current["pct"]) == (12, 9)
    assert disk_media() == original
    assert "第12站已完成岸线校核。" in jsapi(phone, book + "/chapter/12")["content"]
    (output / "phone-result.png").write_bytes(run("exec-out", "screencap", "-p"))
    print(
        "Chrome <-> native SAF, encrypted bytes:",
        first.stat().st_size,
        second.stat().st_size,
        endfile.stat().st_size,
    )

    run("forward", "--remove", "tcp:" + port)
