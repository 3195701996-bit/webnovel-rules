"""Cold-start phases on the isolated ReaderCache080 AVD with the cache080qa APKs installed."""
import argparse
from pathlib import Path
import re
import subprocess
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()

    def adb(*parts):
        return subprocess.check_output([args.adb, "-s", args.serial, *parts],
                                       text=True, timeout=180).strip()

    if not re.fullmatch(r"emulator-\d+", args.serial) or adb("emu", "avd", "name").splitlines()[0] != "ReaderCache080":
        raise SystemExit("需要专用 ReaderCache080 模拟器")
    package = "com.webnovel.mobile.cache080qa"
    if not all(adb("shell", "pm", "path", p).startswith("package:") for p in (package, package + ".test")):
        raise SystemExit("请先安装隔离 QA 应用及测试 APK")
    args.evidence.mkdir(parents=True, exist_ok=True)
    run = "ReaderCache080-" + uuid.uuid4().hex[:8]
    base = "/sdcard/Documents/" + run
    report = []

    def step(method, cls="MangaCacheLocationDeviceTest"):
        adb("shell", "am", "force-stop", package)
        out = adb("shell", "am", "instrument", "-w", "-r", "-e", "cacheFixture", run,
                  "-e", "class", "com.webnovel.mobile." + cls + "#" + method,
                  package + ".test/androidx.test.runner.AndroidJUnitRunner")
        (args.evidence / (method + ".log")).write_text(out + "\n")
        codes = re.findall(r"^INSTRUMENTATION_STATUS_CODE: (-?\d+)$", out, re.MULTILINE)
        if codes != ["1", "0"] or "OK (1 test)" not in out:
            raise RuntimeError(method + " failed: " + out[-1000:])
        duration = re.search(r"^Time: ([\d.]+)$", out, re.MULTILINE).group(1)
        report.append(f"{method} PASS {duration}s")
        print(report[-1], flush=True)

    # These changes apply only to this guarded, disposable AVD and QA package.
    adb("shell", "pm", "clear", package)
    adb("shell", "svc", "wifi", "disable")
    adb("shell", "svc", "data", "disable")
    adb("shell", "mkdir", base, base + "Fresh")
    adb("shell", f"echo existing > {base}/unmanaged.txt")
    step("selectTreeWithExistingFiles")
    pages = adb("shell", f"ls -d {base}/WebNovelCache-*/pages")
    if not re.fullmatch(re.escape(base) + r"/WebNovelCache-[a-f0-9-]{36}/pages", pages):
        raise RuntimeError("未取得唯一的目标子目录")
    chapter = pages + "/mangadex/harbor/tide"
    adb("shell", f"mkdir -p {chapter} && echo user-existing > {chapter}/0001.jpg")
    step("detectConflictAndRetry")
    step("migratedEngineAndOfflineResume")
    old = adb("shell", "cat", chapter + "/0001.jpg", base + "/unmanaged.txt")
    if old.splitlines() != ["user-existing", "existing"]:
        raise RuntimeError("所选目录内已有文件发生变化")
    report.append("Existing foreign page and unrelated document: original bytes retained")
    step("resumeWithEngineStopped", "MangaCacheColdOfflineTest")
    step("losePersistedGrant")
    step("fallbackAfterGrantLoss")
    step("chooseNewWritesOnly")
    step("freshCacheAndScheduleReturn")
    step("returnedDefault")
    (args.evidence / "device-run.txt").write_text("\n".join(report) + "\n")


if __name__ == "__main__":
    main()
