"""Cold-process acceptance. Install the .schedule025qa debug/test APKs on ReaderSchedule025 first."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import sqlite3
import subprocess
import tempfile
from threading import Thread
import time
from urllib.parse import urlsplit

APP = "com.webnovel.mobile.schedule025qa"
ACTIVITY = APP + "/com.webnovel.mobile.MainActivity"
ACTION = "com.webnovel.mobile.FAVORITE_PLAN_WAKE"


class KomgaFixture(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlsplit(self.path).path
        self.server.requests.append(path)
        if self.headers.get("X-API-Key") != "synthetic-025":
            self.send_error(401)
            return
        if path == "/api/v2/users/me":
            data = {"id": "schedule-reader", "email": "reader@example.test"}
        elif path == "/api/v1/series/first":
            data = {"id": "first", "name": "潮汐图志"}
        elif path == "/api/v1/series/first/books":
            data = {"number": 0, "last": True, "content": [
                {"id": "volume1", "seriesId": "first", "name": "第1册", "media": {"pagesCount": 4}}]}
        else:
            self.send_error(404)
            return
        payload = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def wait(check, seconds, reason):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(1)
    raise RuntimeError(reason)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    args = parser.parse_args()

    def adb(*command, check=True):
        return subprocess.run([args.adb, "-s", args.serial, *command], capture_output=True,
                              check=check, timeout=180).stdout.decode().strip()

    assert args.serial.startswith("emulator-") and adb("emu", "avd", "name").splitlines()[0] == "ReaderSchedule025"
    assert APP in adb("shell", "pm", "path", APP)
    assert adb("shell", "pm", "clear", APP) == "Success"
    adb("shell", "input", "keyevent", "KEYCODE_WAKEUP")
    adb("shell", "wm", "dismiss-keyguard")

    def phase(method):
        result = adb("shell", "am", "instrument", "-w", "-r", "-e", "class",
                     "com.webnovel.mobile.FavoriteCheckScheduleDeviceTest#" + method,
                     APP + ".test/androidx.test.runner.AndroidJUnitRunner")
        print(result, flush=True)
        assert "OK (1 test)" in result and "INSTRUMENTATION_STATUS_CODE: -3" not in result

    def armed():
        # Check the active alarm record, excluding history and aggregate statistics.
        listing = adb("shell", "dumpsys", "alarm")
        lines = listing.splitlines()
        return any("RTC_WAKEUP #" in line and APP in line and ACTION in tag
                   for line, tag in zip(lines, lines[1:]))

    def pid():
        return adb("shell", "pidof", APP, check=False)

    def receipts():
        remote = "files/runtime/favorite-check-schedule.sqlite3"
        snapshot = subprocess.run([args.adb, "-s", args.serial, "exec-out", "run-as", APP, "cat", remote],
                                  capture_output=True, check=True).stdout
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "receipts.db"
            path.write_bytes(snapshot)
            with sqlite3.connect(path) as db:
                runs = db.execute("SELECT day,status FROM runs").fetchall()
                if not runs or runs[-1][1] != "done":
                    return None
                return db.execute("SELECT cid,status,attempts FROM jobs ORDER BY cid").fetchall()

    with ThreadingHTTPServer(("127.0.0.1", 0), KomgaFixture) as fixture:
        fixture.requests = []
        Thread(target=fixture.serve_forever, daemon=True).start()
        adb("reverse", "tcp:38825", f"tcp:{fixture.server_port}")
        try:
            phase("editArmAndLeave")
            # Instrumentation teardown can clear pending intents. Enter normally once and
            # leave Home before killing only the process, preserving OS stopped-state semantics.
            adb("shell", "am", "start", "-W", "-n", ACTIVITY)
            wait(armed, 35, "The operating system did not register the alarm")
            adb("shell", "input", "keyevent", "KEYCODE_HOME")
            old = pid()
            assert old.isdigit()
            adb("shell", "run-as", APP, "kill", "-9", old)
            wait(lambda: not pid(), 10, "App still running")
            assert armed() and not receipts()
            print(f"armed, process {old} gone, no daily receipts", flush=True)
            completed = wait(receipts, 900, "Android did not finish the scheduled check")
            print(f"cold receipts {completed}, pid={pid()}, requests={fixture.requests}", flush=True)
            assert [(cid.split("~")[1], status, attempts) for cid, status, attempts in completed] == [
                ("backlog", "skipped", 1), ("first", "succeeded", 1)]
            wait(lambda: "LocalServerService" not in adb("shell", "dumpsys", "activity", "services", APP),
                 45, "Cold job retained the engine binding")
            assert fixture.requests.count("/api/v1/series/first/books") == 1
            assert all("/backlog" not in path and "/outside" not in path for path in fixture.requests)
            assert "android.permission.POST_NOTIFICATIONS: granted=false" in adb("shell", "dumpsys", "package", APP)
            adb("shell", "am", "force-stop", APP)
            assert not armed() and not pid()
            adb("shell", "am", "start", "-W", "-n", ACTIVITY)
            wait(armed, 35, "Reopening after force-stop did not restore the next alarm")
            assert receipts() == completed
            phase("checkReceiptsAndDisable")
            assert not armed()
            print("force-stop, reopen, unchanged daily receipts and disable verified", flush=True)
        finally:
            adb("reverse", "--remove", "tcp:38825", check=False)
            fixture.shutdown()


if __name__ == "__main__":
    main()
