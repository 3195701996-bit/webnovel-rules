"""Exercise the generic MCP client against the dedicated ReaderMcp096 instrumentation fixture."""
import argparse
import json
from pathlib import Path
import subprocess
import time

APP = "com.webnovel.mobile.mcpqa"
FIXTURE = "cache/mcp096/"
DRIVER = Path(__file__).resolve().parents[2] / "tests/fixtures/assistant_client.cjs"


def run(adb, serial):
    def device(*args, check=True):
        return subprocess.run([adb, "-s", serial, *args], capture_output=True, text=True, check=check)

    if not serial.startswith("emulator-") or device("emu", "avd", "name").stdout.splitlines()[0] != "ReaderMcp096":
        raise SystemExit("仅限 ReaderMcp096 隔离 AVD")
    subprocess.run(["node", "-e", "require('@modelcontextprotocol/sdk/client/index.js')"], cwd=DRIVER.parent, check=True)
    def marker(name, *cmd):
        return device("shell", "run-as", APP, *cmd, FIXTURE + name, check=False)
    for name in ("connection.json", "read", "revoked", "verified"):
        marker(name, "rm", "-f")
    selector = "com.webnovel.mobile.AssistantMcpDeviceTest#localClientReadsOneEditionThenOwnerRevokes"
    test = subprocess.Popen([adb, "-s", serial, "shell", "am", "instrument", "-w", "-e", "class", selector,
                             APP + ".test/androidx.test.runner.AndroidJUnitRunner"], stdout=subprocess.PIPE, text=True)
    def wait(name, seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline and test.poll() is None:
            if marker(name, "test", "-s" if name == "connection.json" else "-e").returncode == 0:
                return
            time.sleep(.25)
        raise RuntimeError("模拟器未达到验收步骤 " + name)
    mapping = None
    try:
        wait("connection.json", 100)
        cfg = json.loads(marker("connection.json", "cat").stdout)["mcpServers"]["reader"]
        from urllib.parse import urlsplit
        url = urlsplit(cfg["url"])
        if url.hostname != "127.0.0.1" or url.scheme != "http" or url.path != "/mcp":
            raise RuntimeError("模拟器返回了非本机 MCP 地址")
        address = "tcp:" + str(url.port)
        device("forward", "--no-rebind", address, address)
        mapping = address
        with subprocess.Popen(["node", str(DRIVER)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
            def call(op, **args):
                client.stdin.write(json.dumps(dict(op=op, **args)) + "\n")
                client.stdin.flush()
                return json.loads(client.stdout.readline())
            try:
                assert call("connect", url=cfg["url"], authorization=cfg["headers"]["Authorization"])["value"]["name"] == "reader-library"
                assert call("list")["value"] == ["search_library"]
                rows = call("call", name="search_library")["value"]
                assert [b["title"] for b in rows] == ["雾港测绘"]
                print("通用 SDK 已检索到唯一授权版本《雾港测绘》，仅开放书目工具", flush=True)
                marker("read", "touch").check_returncode()
                wait("revoked", 30)
                assert call("call", name="search_library")["failed"]
                print("机主在 Android 撤销后，相同客户端再次检索失败", flush=True)
                marker("verified", "touch").check_returncode()
            finally:
                client.stdin.close()
    finally:
        if mapping:
            device("forward", "--remove", mapping)
        try:
            log, _ = test.communicate(timeout=95)
        except subprocess.TimeoutExpired:
            test.terminate()
            log, _ = test.communicate()
        print(log)
    if "OK (1 test)" not in log:
        raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--serial", required=True)
    opts = parser.parse_args()
    run(opts.adb, opts.serial)
