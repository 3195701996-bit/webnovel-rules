"""Run the pocket playback call test against a disposable Speech051_Pocket125 AVD."""
import argparse
import re
import subprocess
import time
import uuid


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("serial", help="explicit emulator-PORT")
    args = parser.parse_args()
    adb = ["adb", "-s", args.serial]

    def run(*command):
        return subprocess.check_output([*adb, *command], text=True, timeout=10)

    def console(*command):
        output = run("emu", *command)
        if "OK" not in output.splitlines():
            raise RuntimeError(output)
        return output

    if not re.fullmatch(r"emulator-\d+", args.serial):
        parser.error("An isolated Android emulator is required")
    if not console("avd", "name").splitlines()[0].startswith("Speech051_Pocket125"):
        parser.error("This test uses the Speech051_Pocket125 disposable AVD")

    run_id = uuid.uuid4().hex
    number = "5550125"
    case = "com.webnovel.mobile.PocketSpeechDeviceTest#virtualModemInterruptsAndHangupWaitsForExplicitPlay"
    runner = "com.webnovel.mobile.inboxqa.test/androidx.test.runner.AndroidJUnitRunner"
    with subprocess.Popen([*adb, "shell", "am", "instrument", "-w", "-r", "-e", "class", case,
                           "-e", "virtualModem", "true", "-e", "runId", run_id, runner],
                          stdout=subprocess.PIPE, text=True) as process:
        ringing = False
        try:
            for marker, action in [("ring", "call"), ("answer", "accept"), ("hangup", "cancel")]:
                deadline = time.monotonic() + 60
                while f"{run_id} {marker}" not in run("logcat", "-d", "-s", "Pocket125:I", "*:S"):
                    if process.poll() is not None:
                        raise RuntimeError(process.stdout.read())
                    if time.monotonic() > deadline:
                        raise TimeoutError(f"Waiting for virtual modem stage {marker}")
                    time.sleep(0.2)
                console("gsm", action, number)
                ringing = action != "cancel"
                print(f"Emulator modem: {action}", flush=True)
            output, _ = process.communicate(timeout=45)
            print(output)
            if process.returncode or not re.search(r"^OK \(1 test\)$", output, re.M):
                raise RuntimeError("Call acceptance failed")
        finally:
            if ringing:
                console("gsm", "cancel", number)
            if process.poll() is None:
                process.terminate()


if __name__ == "__main__":
    main()
