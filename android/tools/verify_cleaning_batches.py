"""Replay native batch cleaning and conditional rollback across process death on the dedicated QA emulator."""
import argparse
import subprocess

APP = "com.webnovel.mobile.clean079qa"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    args = parser.parse_args()

    def adb(*parts, check=True):
        return subprocess.run([args.adb, "-s", args.serial, *parts], capture_output=True,
                              text=True, check=check, timeout=360).stdout.strip()

    if not args.serial.startswith("emulator-") or adb("emu", "avd", "name").splitlines()[0] != "ReaderClean079":
        raise RuntimeError("Select the disposable ReaderClean079 AVD")
    if APP not in adb("shell", "pm", "path", APP):
        raise RuntimeError("Install the .clean079qa app and test APKs first")

    def clear_fixture():
        if adb("shell", "pm", "clear", APP) != "Success":
            raise RuntimeError("Could not clear the QA library")

    def phase(method):
        result = adb("shell", "am", "instrument", "-w", "-r", "-e", "class",
                     "com.webnovel.mobile.CleaningBatchesDeviceTest#" + method,
                     APP + ".test/androidx.test.runner.AndroidJUnitRunner")
        print(result, flush=True)
        if "OK (1 test)" not in result or "INSTRUMENTATION_STATUS_CODE: -3" in result:
            raise RuntimeError("Device phase failed or skipped: " + method)

    clear_fixture()
    try:
        adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
        adb("shell", "wm", "dismiss-keyguard")
        phase("createTwoBatchesThroughCleaningPreview")
        print("Persisted batches", adb("shell", "run-as", APP, "cat", "cache/batches"), flush=True)
        for method in ("restartComparePartialRollbackAndRetry", "rebuildPendingExportAfterRestart"):
            previous_pid = adb("shell", "run-as", APP, "cat", "cache/pid")
            adb("shell", "am", "force-stop", APP)
            if adb("shell", "pidof", APP, check=False):
                raise RuntimeError("QA app still alive")
            print("Restarting after PID", previous_pid, flush=True)
            phase(method)
    finally:
        clear_fixture()


if __name__ == "__main__":
    main()
