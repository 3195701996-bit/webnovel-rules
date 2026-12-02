"""Exercise the native lending path on a disposable ReaderBorrow123 AVD."""
import argparse
import hashlib
import io
import json
import re
import secrets
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

from PIL import Image

APP = "com.webnovel.mobile.inboxqa"
MAIN = APP + "/com.webnovel.mobile.MainActivity"
PUBLIC = "河谷记录"
COMIC = "山线图集"
PRIVATE = "PrivateLedger"
CHAPTER = "第一章 河岸"


def verify(adb_path, serial):
    def adb(*args):
        return subprocess.check_output([adb_path, "-s", serial, *args], timeout=60).decode().strip()

    def shell(*args):
        return adb("shell", *args)

    assert serial.startswith("emulator-") and shell("getprop", "ro.kernel.qemu") == "1"
    assert adb("emu", "avd", "name").splitlines()[0] == "ReaderBorrow123"
    assert shell("pm", "path", APP).startswith("package:")
    assert shell("locksettings", "get-disabled") in ("true", "false")
    assert shell("pm", "clear", APP) == "Success"
    shell("pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    shell("input", "keyevent", "KEYCODE_WAKEUP")
    shell("wm", "dismiss-keyguard")

    def write(path, data):
        base = "files/runtime/" + path
        shell("run-as", APP, "mkdir", "-p", base.rsplit("/", 1)[0])
        with tempfile.NamedTemporaryFile() as f:
            f.write(data)
            f.flush()
            adb("push", f.name, "/data/local/tmp/borrow123-fixture")
        shell("run-as", APP, "cp", "/data/local/tmp/borrow123-fixture", base)
        assert int(shell("run-as", APP, "stat", "-c", "%s", base)) == len(data)

    def picture(color):
        out = io.BytesIO()
        Image.new("RGB", (64, 96), color).save(out, "JPEG")
        return out.getvalue()

    for key, title, color in [("river", PUBLIC, "blue"), ("private", PRIVATE, "red")]:
        cover = picture(color)
        name = hashlib.sha256(cover).hexdigest() + ".jpg"
        write(f"books/{key}/assets/{name}", cover)
        state = {"book": {"name": title, "author": "自建验收", "epub_cover": name, "book_url": key},
                 "chapters": [{"name": CHAPTER, "url": "local-" + key}], "completed": ["local-" + key]}
        write(f"books/{key}/_state.json", json.dumps(state).encode())
        write(f"books/{key}/local-{key}.cache", (CHAPTER + "\n\n" + title + "的正文").encode())
    info = {"source": "local", "comic_id": "mountain", "title": COMIC, "chapters": [{"id": "one", "name": "山脊"}]}
    write("manga/downloads/local/mountain/_info.json", json.dumps(info).encode())
    write("manga/downloads/local/mountain/one/0000.jpg", picture("green"))
    write("manga/_library.json", json.dumps([info]).encode())
    progress = json.dumps({"private": {"name": PRIVATE, "idx": 1, "pct": 63, "ts": 42}})
    write("book_progress.json", progress.encode())

    def nodes():
        shell("uiautomator", "dump", "/data/local/tmp/borrow123.xml")
        return list(ET.fromstring(shell("cat", "/data/local/tmp/borrow123.xml")).iter("node"))

    def find(label, *, attr=None, timeout=25):
        start = time.monotonic()
        while time.monotonic() - start < timeout:
            tree = nodes()
            for n in tree:
                if (attr and n.get(attr[0]) == attr[1]) or (label and label in (n.get("text"), n.get("content-desc"))):
                    return n
        raise AssertionError((label, [n.get("text") for n in tree if n.get("text")]))

    def tap(label, **kw):
        x, y, r, b = map(int, re.findall(r"\d+", find(label, **kw).get("bounds")))
        shell("input", "tap", str((x + r) // 2), str((y + b) // 2))

    def guest():
        find("机主结束借阅")
        assert PRIVATE not in str([n.attrib for n in nodes()])

    def launch(action="android.intent.action.MAIN"):
        shell("am", "start", "-W", "-n", MAIN, "-a", action)

    pin = str(100000 + secrets.randbelow(900000))
    def credential(value):
        node = find("", attr=("class", "android.widget.EditText"))
        assert node.get("package") in ("com.android.systemui", "com.android.settings")
        shell("input", "text", value)
        shell("input", "keyevent", "KEYCODE_ENTER")

    assert "pin set" in shell("locksettings", "set-pin", pin).lower()
    try:
        launch()
        tap("设置")
        tap("应用锁 · 未开启")
        tap("离开应用立即锁定")
        credential(pin)
        find("离开应用立即锁定（当前）")
        tap("完成")
        tap("临时借阅书架")
        tap(PUBLIC)
        tap(COMIC)
        tap("开始借阅")
        credential(pin)
        guest()
        find(PUBLIC + "封面")
        find(COMIC + "封面")
        tap("本次阅读记录")
        find("还没有本次阅读记录")
        tap("全部借阅作品")
        tap("搜索借阅作品")
        shell("input", "text", PRIVATE)
        find("没有匹配的借阅作品")
        shell("input", "keyevent", "KEYCODE_BACK")
        shell("input", "keyevent", "KEYCODE_BACK")
        tap(PUBLIC)
        tap(CHAPTER)
        find(PUBLIC + "的正文")
        shell("input", "keyevent", "KEYCODE_BACK")
        tap("返回借阅书架")
        tap("本次阅读记录")
        find(PUBLIC)
        assert COMIC not in str([n.attrib for n in nodes()])
        tap("全部借阅作品")
        tap(COMIC)
        tap("山脊")
        find("第 1 页")
        shell("input", "keyevent", "KEYCODE_BACK")
        shell("input", "keyevent", "KEYCODE_BACK")
        guest()
        print("PASS selection, selected covers, scoped search and history, novel and comic reading", flush=True)
        shell("input", "keyevent", "KEYCODE_BACK")
        launch("com.webnovel.mobile.shortcut.RECENT")
        guest()
        pid = shell("pidof", APP)
        shell("am", "force-stop", APP)
        launch()
        assert shell("pidof", APP) != pid
        guest()
        tap("机主结束借阅")
        credential(str(int(pin) + 1))
        find("", attr=("class", "android.widget.EditText"))
        for _ in range(2):
            shell("input", "keyevent", "KEYCODE_BACK")
            time.sleep(.4)
            if "mCurrentFocus=Window" in shell("dumpsys", "window") and APP in next(
                    (l for l in shell("dumpsys", "window").splitlines() if "mCurrentFocus" in l), ""):
                break
        guest()
        print("PASS Back, launch shortcut, cold process, wrong system PIN and cancellation", flush=True)
        tap("机主结束借阅")
        credential(pin)
        tap("设置")
        find("应用锁 · 离开应用立即锁定")
        tap("临时借阅书架")
        find(PRIVATE)
        assert shell("run-as", APP, "cat", "files/runtime/book_progress.json") == progress
        print("PASS fresh owner PIN restores owner selection and preserves owner history", flush=True)
    finally:
        assert "cleared" in shell("locksettings", "clear", "--old", pin).lower()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    args = parser.parse_args()
    verify(args.adb, args.serial)
