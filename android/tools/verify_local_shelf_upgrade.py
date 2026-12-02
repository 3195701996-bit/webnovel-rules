"""Check an in-place upgrade with an outstanding legacy selection on a disposable AVD."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import subprocess
import tempfile
import time
from xml.etree import ElementTree as ET

APP = "com.webnovel.mobile.inboxqa"
MAIN = APP + "/com.webnovel.mobile.MainActivity"
TITLE = "私人航海记录"


def verify(adb_path, serial, old_apk, new_apk, existing_lock):
    def adb(*args):
        return subprocess.check_output([adb_path, "-s", serial, *args], timeout=90).decode().strip()

    def shell(*args):
        return adb("shell", *args)

    assert serial.startswith("emulator-") and shell("getprop", "ro.kernel.qemu") == "1"
    assert adb("emu", "avd", "name").splitlines()[0] == "ReaderLocalOnly"
    assert Path(old_apk).is_file() and Path(new_apk).is_file()
    assert "Success" in adb("install", "-r", old_apk)
    assert shell("pm", "clear", APP) == "Success"
    shell("pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    shell("input", "keyevent", "KEYCODE_WAKEUP")
    shell("wm", "dismiss-keyguard")

    def write(dest, payload):
        shell("run-as", APP, "mkdir", "-p", dest.rsplit("/", 1)[0])
        with tempfile.NamedTemporaryFile() as tmp:
            tmp.write(payload)
            tmp.flush()
            adb("push", tmp.name, "/data/local/tmp/local-shelf-fixture")
        shell("run-as", APP, "cp", "/data/local/tmp/local-shelf-fixture", dest)

    def prefs(name):
        data = shell("run-as", APP, "cat", f"shared_prefs/{name}.xml")
        return {n.get("name"): n.text if n.tag == "string" else n.get("value") for n in ET.fromstring(data)}

    def tree():
        shell("uiautomator", "dump", "/data/local/tmp/local-shelf.xml")
        return list(ET.fromstring(shell("cat", "/data/local/tmp/local-shelf.xml")).iter("node"))

    def find(label=None, system_pin=False):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            for node in tree():
                if system_pin and node.get("class") == "android.widget.EditText" and node.get("package") in (
                        "com.android.systemui", "com.android.settings"):
                    return node
                if label and label in (node.get("text"), node.get("content-desc")):
                    return node
        raise AssertionError(f"Missing {'system PIN' if system_pin else label}")

    def tap(text):
        x, y, r, b = map(int, re.findall(r"\d+", find(text).get("bounds")))
        shell("input", "tap", str((x + r) // 2), str((y + b) // 2))

    def credential(value):
        find(system_pin=True)
        shell("input", "text", value)
        shell("input", "keyevent", "KEYCODE_ENTER")

    def launch(*opts):
        shell("am", "start", "-W", "-n", MAIN, *opts)

    state = {"book": {"name": TITLE, "author": "测试", "book_url": "local:chart"},
             "chapters": [{"name": "第一章", "url": "chart"}], "completed": ["chart"]}
    with tempfile.TemporaryDirectory() as tmp:
        db = Path(tmp, "legacy.sqlite3")
        with sqlite3.connect(db) as conn:
            conn.execute("""create table notes (
                edition text not null, id text not null, own integer not null,
                chapter text not null, revision text not null, paragraph integer not null,
                start integer not null, end integer not null, text text not null, primary key (edition,id))""")
            conn.execute("insert into notes values (?,?,?,?,?,?,?,?,?)",
                         ("1" * 64, "2" * 64, 1, "chart", "3" * 64, 0, 0, 4, "原有私有记录"))
        files = {"files/runtime/books/chart/_state.json": json.dumps(state).encode(),
                 "files/runtime/books/chart/chart.cache": "第一章\n\n测得今日水位。".encode(),
                 "files/runtime/books/chart/_buddy_notes.sqlite3": db.read_bytes(),
                 "files/runtime/book_progress.json": b'{"chart":{"idx":1,"pct":68}}'}
    for dest, payload in files.items():
        write(dest, payload)
    selection = json.dumps([["chart", "", TITLE, "测试"]])
    xml = ET.Element("map")
    ET.SubElement(xml, "string", name="selection").text = selection
    write("shared_prefs/temporary_borrow_shelf.xml", ET.tostring(xml, encoding="utf-8"))
    if existing_lock:
        write("shared_prefs/reader_interface_lock.xml", b'<map><string name="timing">IMMEDIATE</string></map>')
    pin = str(100000 + secrets.randbelow(900000))
    assert "pin set" in shell("locksettings", "set-pin", pin).lower()
    try:
        launch()
        find("机主结束借阅")  # prove that this was an active selection in the installed old APK
        shell("am", "force-stop", APP)
        assert "Success" in adb("install", "-r", new_apk)
        launch("-a", "android.intent.action.VIEW", "-d", "webnovel://borrow/setup")
        find("阅读应用已锁定")
        assert not any(n.get("text") in (TITLE, "机主结束借阅") for n in tree())
        tap("验证并解锁")
        credential(str(int(pin) + 1))
        find(system_pin=True)
        # API 35 can return from credential entry to the biometric prompt before returning to the app.
        for _ in range(2):
            shell("input", "keyevent", "KEYCODE_BACK")
            time.sleep(.6)
            focus = next((line for line in shell("dumpsys", "window").splitlines() if "mCurrentFocus=" in line), "")
            if APP in focus:
                break
        find("阅读应用已锁定")
        assert prefs("temporary_borrow_shelf") == {"selection": selection}
        tap("验证并解锁")
        credential(pin)
        tap("设置")
        find("应用锁 · 离开应用立即锁定" if existing_lock else "应用锁 · 未开启")
        assert not any(n.get("text") == "临时借阅书架" for n in tree())
        assert prefs("temporary_borrow_shelf") == {"selection": selection, "owner_confirmed": "true"}
        for dest, content in files.items():
            assert shell("run-as", APP, "sha256sum", dest).split()[0] == hashlib.sha256(content).hexdigest()
        print("PASS old active selection, in-place upgrade, wrong PIN/cancel, owner return, personal files byte-identical", flush=True)

        shell("am", "force-stop", APP)
        launch()
        if existing_lock:
            tap("验证并解锁")
            credential(pin)
        tap("设置")
        if existing_lock:
            find("应用锁 · 离开应用立即锁定")
        else:
            tap("应用锁 · 未开启")
            tap("离开应用立即锁定")
            credential(pin)
            find("离开应用立即锁定（当前）")
            tap("完成")
        shell("am", "force-stop", APP)
        launch("-a", "android.intent.action.VIEW", "-d", "webnovel://annotation/chart/note")
        find("阅读应用已锁定")
        tap("验证并解锁")
        credential(pin)
        find("原书或摘录暂不可用，请核对书库后重试。")
        assert prefs("reader_interface_lock")["timing"] == "IMMEDIATE"
        print("PASS cold personal launcher and independent app-lock requirement on external launch", flush=True)
    finally:
        assert "cleared" in shell("locksettings", "clear", "--old", pin).lower()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--old-apk", required=True)
    parser.add_argument("--apk", required=True)
    parser.add_argument("--existing-lock", action="store_true", help="Upgrade with an existing immediate app lock")
    args = parser.parse_args()
    verify(args.adb, args.serial, args.old_apk, args.apk, args.existing_lock)
