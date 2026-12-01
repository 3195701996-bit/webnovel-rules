"""Exercise persisted SAF access, cold JobScheduler, rotation and last-good restore on a disposable AVD."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import time

APP = "com.webnovel.mobile.backup083qa"


def wait(check, seconds, reason):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if check():
            return
        time.sleep(0.5)
    raise RuntimeError(reason)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--sample", type=Path, help="Save the verified Android synthetic ZIP to a new file")
    args = parser.parse_args()
    command = [args.adb, "-s", args.serial]

    def adb(*parts, check=True):
        return subprocess.run([*command, *parts], capture_output=True, text=True,
                              timeout=240, check=check).stdout.strip()

    if not args.serial.startswith("emulator-") or adb("emu", "avd", "name").splitlines()[0] != "ReaderBackup083":
        raise RuntimeError("Select the dedicated ReaderBackup083 emulator")
    if APP not in adb("shell", "pm", "path", APP):
        raise RuntimeError("Install the .backup083qa APK and instrumentation first")
    if adb("shell", "pm", "clear", APP) != "Success":
        raise RuntimeError("Could not clear isolated fixture")
    try:
        adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
        adb("shell", "wm", "dismiss-keyguard")
        exercise(adb, command, args.sample)
    finally:
        # The exchanged desktop fixture intentionally contains a minimal source JSON.
        # Retire its synthetic library before other device regressions start.
        if adb("shell", "pm", "clear", APP) != "Success":
            raise RuntimeError("Could not retire the isolated backup fixture")


def exercise(adb, command, sample_path):
    def phase(name):
        output = adb("shell", "am", "instrument", "-w", "-r", "-e", "class",
                     "com.webnovel.mobile.AutoBackupDeviceTest#" + name,
                     APP + ".test/androidx.test.runner.AndroidJUnitRunner")
        print(output, flush=True)
        assert "OK (1 test)" in output and "INSTRUMENTATION_STATUS_CODE: -3" not in output

    def state():
        return json.loads(adb("shell", "run-as", APP, "cat", "no_backup/scheduled-backups/index.json"))

    phase("chooseTreePrepareAndRotate")
    first = state()
    assert first["enabled"] and len(first["points"]) == 2
    adb("shell", "am", "start", "-W", "-n", APP + "/com.webnovel.mobile.MainActivity")
    wait(lambda: "83001" in adb("shell", "dumpsys", "jobscheduler", APP).split("Job history:")[0],
         30, "Periodic job was not registered")
    adb("shell", "input", "keyevent", "KEYCODE_HOME")
    old = adb("shell", "pidof", APP)
    assert old.isdigit()
    adb("shell", "run-as", APP, "kill", "-9", old)
    wait(lambda: not adb("shell", "pidof", APP, check=False), 10, "Previous process still alive")
    # Advance only the job's next eligible window. Android creates the new process and runs the real job.
    print(adb("shell", "cmd", "jobscheduler", "run", "-f", APP, "83001"), flush=True)
    wait(lambda: state()["points"][0]["id"] != first["points"][0]["id"] and len(state()["points"]) == 2,
         90, "Cold job did not publish and rotate the third archive")
    print("Previous PID", old, "cold job PID", adb("shell", "pidof", APP), flush=True)
    phase("previewAndRecoverAfterLoss")
    final = state()
    assert not final["enabled"] and len(final["points"]) == 2
    sample = subprocess.check_output([*command, "exec-out", "run-as", APP, "cat", "cache/android-083-v1.zip"])
    digest = hashlib.sha256(sample).hexdigest()
    assert digest == final["points"][0]["sha"]
    if sample_path:
        with sample_path.open("xb") as stream:
            stream.write(sample)
    print("Verified latest restored archive SHA-256", digest, flush=True)


if __name__ == "__main__":
    main()
