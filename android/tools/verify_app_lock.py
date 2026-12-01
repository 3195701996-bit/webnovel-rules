"""Verify Android's real credential prompt, app entry points and recents on ReaderLock104."""
import argparse
from pathlib import Path
import re
import subprocess
import time
import xml.etree.ElementTree as ET

from PIL import Image

APP = "com.webnovel.mobile.lock104qa"
MAIN = APP + "/com.webnovel.mobile.MainActivity"
# Only for the disposable emulator created for this test.
PIN = "731904"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--fingerprint", action="store_true", help="Enroll and test a virtual fingerprint on the English API 35 image")
    args = parser.parse_args()
    prefix = [args.adb, "-s", args.serial]

    def adb(*parts):
        return subprocess.check_output([*prefix, *parts], timeout=180, text=True).strip()

    def shell(*parts):
        return adb("shell", *parts)

    if not args.serial.startswith("emulator-") or adb("emu", "avd", "name").splitlines()[0] != "ReaderLock104":
        raise RuntimeError("Select the dedicated ReaderLock104 emulator")
    if APP not in shell("pm", "path", APP):
        raise RuntimeError("Install the .lock104qa build and its instrumentation first")
    args.evidence.mkdir(parents=True, exist_ok=True)

    def tree():
        output = shell("uiautomator", "dump", "/data/local/tmp/lock104.xml")
        if "dumped" not in output:
            return []
        return list(ET.fromstring(shell("cat", "/data/local/tmp/lock104.xml")).iter("node"))

    def find(label, *, partial=False, timeout=25, package=None):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            nodes = tree()
            for n in nodes:
                if package and n.get("package") != package:
                    continue
                labels = (n.get("text", ""), n.get("content-desc", ""))
                if any(label in s if partial else label == s for s in labels):
                    return n
        raise RuntimeError(f"Missing {label}: {[n.get('text') for n in nodes if n.get('text')][:30]}")

    def tap(label, partial=False, package=None):
        n = find(label, partial=partial, package=package)
        left, top, right, bottom = map(int, re.findall(r"\d+", n.get("bounds")))
        shell("input", "tap", str((left + right) // 2), str((top + bottom) // 2))

    def launch(action="android.intent.action.MAIN"):
        shell("am", "start", "-W", "-a", action, "-n", MAIN)

    def locked():
        find("阅读应用已锁定")
        texts = [n.get("text", "") for n in tree()]
        assert not any(s in texts for s in ("设置", "浏览", "收藏范围", "书架", chapter)), texts

    def credential(cancel=False):
        end = time.monotonic() + 15
        while time.monotonic() < end:
            focused = shell("dumpsys", "window")
            if re.search(r"mCurrentFocus=.*(?:ConfirmLock|ConfirmDeviceCredential|BiometricPrompt|AuthContainer)", focused) and any(
                n.get("class") == "android.widget.EditText" and n.get("package") in ("com.android.systemui", "com.android.settings")
                for n in tree()
            ):
                break
            time.sleep(.25)
        else:
            raise RuntimeError("System authentication window did not appear")
        if cancel:
            for _ in range(2):
                shell("input", "keyevent", "KEYCODE_BACK")
                time.sleep(.6)
                if not re.search(r"mCurrentFocus=.*(?:ConfirmLock|BiometricPrompt|AuthContainer)", shell("dumpsys", "window")):
                    break
        else:
            shell("input", "text", PIN)
            shell("input", "keyevent", "KEYCODE_ENTER")

    def unlock():
        locked()
        tap("验证并解锁")
        credential()

    def shot(filename):
        (args.evidence / filename).write_bytes(subprocess.check_output([*prefix, "exec-out", "screencap", "-p"]))

    def setting():
        tap("设置")
        tap("应用锁 · ", partial=True)

    def fingerprint(title):
        find(title, package="com.android.systemui")
        adb("emu", "finger", "touch", "104")

    def check_trial(name):
        print("PASS", name, flush=True)

    if shell("pm", "clear", APP) != "Success":
        raise RuntimeError("Unable to initialize QA app")
    shell("input", "keyevent", "KEYCODE_WAKEUP")
    shell("wm", "dismiss-keyguard")
    shell("pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
    run = shell("am", "instrument", "-w", "-e", "class",
                "com.webnovel.mobile.ReaderLockReminderTest#seedDedicatedLibraryAndReminder",
                APP + ".test/androidx.test.runner.AndroidJUnitRunner")
    if "OK (1 test)" not in run or "INSTRUMENTATION_STATUS_CODE: -3" in run:
        raise RuntimeError(run)
    title = shell("run-as", APP, "cat", "cache/lock-reminder-title")
    chapter = shell("run-as", APP, "cat", "cache/lock-reminder-chapter")
    launch()
    setting()
    tap("离开应用立即锁定")
    find("请先在系统设置中", partial=True)
    check_trial("No enrolled credential keeps app lock off")
    if "pin set" not in shell("locksettings", "set-pin", PIN).lower():
        raise RuntimeError("A fresh disposable emulator without an existing credential is required")
    try:
        tap("离开应用立即锁定")
        credential(cancel=True)
        find("离开应用立即锁定")
        tap("完成")
        find("应用锁 · 未开启")
        tap("应用锁 · 未开启")
        tap("离开应用立即锁定")
        credential()
        find("离开应用立即锁定（当前）")
        tap("完成")
        check_trial("System PIN enables lock only after successful confirmation")
        find("应用锁 · 离开应用立即锁定")
        shot("settings.png")
        shell("input", "keyevent", "KEYCODE_APP_SWITCH")
        time.sleep(1)
        shot("recents.png")
        # Pixel launcher in the dedicated AVD. Check the middle of its task card, away from system bars.
        with Image.open(args.evidence / "recents.png") as image:
            w, h = image.size
            area = image.convert("RGB").crop((w*3//10, h*3//10, w*7//10, h*6//10))
            if max(high for _, high in area.getextrema()) > 8:
                raise RuntimeError("Recent task preview exposed the app surface")
        check_trial("Pixel launcher recent task card is obscured")
        shell("input", "tap", str(w//2), str(h//2))
        unlock()
        find("应用锁 · 离开应用立即锁定")
        check_trial("Returning directly from live overview requires verification")
        shell("input", "keyevent", "KEYCODE_HOME")
        time.sleep(1)
        shell("cmd", "statusbar", "expand-notifications")
        find(title, package="com.android.systemui")
        if any(n.get("resource-id") == "android:id/expand_button_number" for n in tree()):
            tap("Expand", package="com.android.systemui")
        find(title, package="com.android.systemui")
        shot("reminder-shade.png")
        (args.evidence / "shade.xml").write_text(shell("cat", "/data/local/tmp/lock104.xml"))
        tap(title, package="com.android.systemui")
        locked()
        assert "DailyReminderActivity" in shell("dumpsys", "activity", "activities")
        unlock()
        find(chapter, partial=True)
        check_trial("Signed notification opens its own gated reader and reaches the original chapter")
        shell("am", "force-stop", APP)
        internal = shell("am", "instrument", "-w", "-e", "class",
                         "com.webnovel.mobile.AppLockEntryDeviceTest#coldExportActivitiesStartAtTheLock",
                         APP + ".test/androidx.test.runner.AndroidJUnitRunner")
        if "OK (1 test)" not in internal or "INSTRUMENTATION_STATUS_CODE: -3" in internal:
            raise RuntimeError(internal)
        check_trial("Both private export activities require unlock; all manifest targets use gate")
        launch("com.webnovel.mobile.shortcut.NOVEL_SEARCH")
        locked()
        tap("验证并解锁")
        credential(cancel=True)
        locked()
        unlock()
        find("小说搜索")
        check_trial("Cold shortcut, cancelled unlock, retried PIN and search destination")
        shell("input", "keyevent", "KEYCODE_HOME")
        time.sleep(1)
        shell("am", "start", "-W", "-a", "android.intent.action.SEND", "-t", "text/plain",
              "--es", "android.intent.extra.TEXT", "https://example.invalid/lock-104",
              "-n", APP + "/com.webnovel.mobile.WebCaptureActivity")
        unlock()
        find("https://example.invalid/lock-104", partial=True)
        check_trial("External share is held until verification then restores the exact URL")
        shell("am", "force-stop", APP)
        launch()
        unlock()
        setting()
        tap("离开 1 分钟后锁定")
        credential()
        find("离开 1 分钟后锁定（当前）")
        tap("完成")
        shell("input", "keyevent", "KEYCODE_HOME")
        time.sleep(2)
        launch()
        find("应用锁 · 离开 1 分钟后锁定")
        check_trial("Warm return during grace retains Settings")
        shell("input", "keyevent", "KEYCODE_HOME")
        time.sleep(63)
        launch("com.webnovel.mobile.shortcut.NOVEL_SEARCH")
        unlock()
        find("小说搜索")
        shell("input", "keyevent", "KEYCODE_BACK")
        tap("应用锁 · 离开 1 分钟后锁定")
        tap("验证并关闭应用锁")
        credential(cancel=True)
        find("离开 1 分钟后锁定（当前）")
        tap("验证并关闭应用锁")
        credential()
        tap("完成")
        find("应用锁 · 未开启")
        shell("am", "force-stop", APP)
        launch()
        setting()
        find("离开应用立即锁定")
        check_trial("Expired grace requires PIN; cancelled disable retains policy; verified disable survives restart")
        if args.fingerprint:
            tap("完成")
            shell("am", "start", "-W", "-f", "0x10008000", "-a", "android.settings.FINGERPRINT_ENROLL")
            credential()
            for _ in range(8):
                labels = {n.get("text") for n in tree()}
                if "I AGREE" in labels:
                    tap("I AGREE")
                    break
                tap("MORE")
            find("Touch the sensor")
            for _ in range(12):
                adb("emu", "finger", "touch", "104")
                time.sleep(.45)
            find("Fingerprint added")
            tap("DONE")
            launch()
            tap("应用锁 · 未开启")
            tap("离开应用立即锁定")
            fingerprint("确认应用锁设置")
            find("离开应用立即锁定（当前）")
            tap("完成")
            shell("am", "force-stop", APP)
            launch()
            locked()
            tap("验证并解锁")
            fingerprint("解锁阅读应用")
            find("书架", partial=True)
            check_trial("System-enrolled virtual fingerprint enables and unlocks after process death")
    finally:
        shell("locksettings", "clear", "--old", PIN)
        shell("pm", "clear", APP)


if __name__ == "__main__":
    main()
