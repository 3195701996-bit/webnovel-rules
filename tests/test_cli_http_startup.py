"""Real desktop CLI startup, access checks, streaming uploads and shutdown."""
from concurrent.futures import ThreadPoolExecutor, wait
from contextlib import closing, contextmanager
from http.client import HTTPConnection
from io import BufferedReader
import json
import os
from pathlib import Path
import re
import shutil
import signal
import socket
import subprocess
import sys
from threading import Event
import time

import pytest

ROOT = Path(__file__).resolve().parents[1]

# A Python audit hook observes reverse lookups without replacing socket functions.
CHILD = """
import json, os, sys, threading
from pathlib import Path

def audit(event, args):
    if event == 'socket.gethostbyaddr':
        Path('reverse-dns-attempt').touch()
        raise AssertionError('unexpected reverse DNS')

sys.addaudithook(audit)
import app
assert Path(app.__file__).resolve().parent == Path.cwd()
app.main()
# Check before Python's TemporaryDirectory exit finalizers can hide a leak on POSIX.
assert not list((Path(os.environ['WR_DATA_DIR']) / 'books').glob('.import-*'))
status = app.runtime_status()
print('CLI_STOP ' + json.dumps(dict(
    state=status['state'], reason=status['stop_reason'], port=status['port'],
    prewarm_port=os.environ['PORT'], debug=app.app.debug,
    workers=[t.name for t in threading.enumerate() if t.name.startswith('wr-')],
)))
"""


def wait_for(check, description, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = check()
        if result:
            return result
        time.sleep(0.025)
    pytest.fail(description)


def stop_signal():
    return signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM


@contextmanager
def shelf(tmp_path, *, host=None, requested_port=0, debug=False):
    # main() really purges __pycache__ in its source directory and its parent.
    # Give it both directories and import the real source without using the checkout.
    source = tmp_path / "instance" / "app"
    source.mkdir(parents=True)
    shutil.copy2(ROOT / "app.py", source)
    for folder in ("engine", "server", "templates"):
        shutil.copytree(ROOT / folder, source / folder, ignore=shutil.ignore_patterns("__pycache__"))
    markers = [directory / "__pycache__" / "marker" for directory in (source, source.parent, tmp_path)]
    for marker in markers:
        marker.parent.mkdir()
        marker.touch()

    env = {key: value for key, value in os.environ.items()
           if key != "PYTHONPATH" and not key.startswith(("WR_", "FLASK_", "WERKZEUG_"))}
    data = tmp_path / "data"
    env.update(WR_DATA_DIR=str(data), WR_SOURCES_DIR=str(tmp_path / "sources"),
               WR_DISABLE_BACKGROUND="1", WR_BG_TASK_WATCHDOG="1", PYTHONIOENCODING="utf-8",
               TMPDIR=str(tmp_path), TEMP=str(tmp_path), TMP=str(tmp_path))
    args = [sys.executable, "-Bu", "-c", CHILD, "--port", str(requested_port)]
    if host:
        args.extend(["--host", host])
    if debug:
        args.append("--debug")
    log_path = tmp_path / "server.log"
    with log_path.open("wb") as log:
        process = subprocess.Popen(args, cwd=source, env=env, stdout=log, stderr=subprocess.STDOUT,
                                   creationflags=subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0)
        try:
            def bound_port():
                output = log_path.read_text(encoding="utf-8")
                assert process.poll() is None, output
                match = re.search(r"webnovel_rules 启动: http://([^\s]+):(\d+)", output)
                if match:
                    expected_host = host or "127.0.0.1"
                    assert match[1] == (f"[{host}]" if ":" in expected_host else expected_host)
                    assert int(match[2]) > 0
                    return int(match[2])

            port = wait_for(bound_port, f"CLI did not report its bound port: {log_path}", timeout=20)
            assert [marker.exists() for marker in markers] == [False, False, True]
            yield process, port, data
        finally:
            try:
                if process.poll() is None:
                    process.send_signal(stop_signal())
                process.wait(timeout=15)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)
        output = log_path.read_text(encoding="utf-8")
        assert process.returncode == 0, output
        assert 'HTTP request(s) still exiting' not in output, output
        assert not (source / "reverse-dns-attempt").exists()
        match = re.search(r"^CLI_STOP (.+)$", output, re.MULTILINE)
        assert match, output
        assert json.loads(match[1]) == dict(state="stopped", reason="cli_exit", port=port,
                                             prewarm_port=str(port), debug=debug, workers=[])


def get(host, port, path, headers=None):
    with closing(HTTPConnection(host, port, timeout=5)) as conn:
        conn.request("GET", path, headers=headers or {})
        reply = conn.getresponse()
        return reply.status, reply.read()


@pytest.mark.parametrize("debug", [False, True])
def test_cli_serves_without_reverse_dns_and_preserves_access_boundary(tmp_path, debug):
    with shelf(tmp_path, debug=debug) as (process, port, _):
        host = "127.0.0.1"
        status, body = get(host, port, "/api/health")
        runtime = json.loads(body)["runtime"]
        assert status == 200 and runtime["state"] == "ready"
        assert runtime["workers"] == ["task-watchdog"]
        status, body = get(host, port, "/library")
        assert status == 200 and b"<!DOCTYPE html>" in body
        for name in ("Forwarded", "X-Forwarded-For", "X-Real-IP"):
            value = "for=203.0.113.7" if name == "Forwarded" else "203.0.113.7"
            status, body = get(host, port, "/api/books", {name: value})
            assert status == 403
            assert json.loads(body)["error"] == "远程访问私人书库需要机主访问密码"
        if debug and os.name != "nt":
            process.send_signal(signal.SIGINT)
            process.wait(timeout=15)


def test_cli_reports_ipv6_port(tmp_path):
    if not socket.has_ipv6:
        pytest.skip("IPv6 unavailable")
    with socket.socket(socket.AF_INET6) as probe:
        try:
            probe.bind(("::1", 0))
        except OSError:
            pytest.skip("IPv6 loopback unavailable")
    with shelf(tmp_path, host="::1") as (_, port, _):
        assert get("::1", port, "/api/health")[0] == 200


def test_cli_restarts_on_explicit_port(tmp_path):
    with shelf(tmp_path / "first") as (_, port, _):
        assert get("127.0.0.1", port, "/api/health")[0] == 200
    with shelf(tmp_path / "second", host="127.0.0.1", requested_port=port) as (_, rebound, _):
        assert rebound == port
        assert get("127.0.0.1", rebound, "/api/health")[0] == 200


def wait_for_prefix(data, length):
    def written():
        return any(p.stat().st_size >= length
                   for p in (data / "books").glob(".import-*/book/original.txt"))
    wait_for(written, "the importer did not write the first upload chunk")


@pytest.mark.parametrize("chunked", [False, True], ids=["content-length", "chunked"])
def test_cli_finishes_streaming_upload_during_graceful_shutdown(tmp_path, chunked):
    prefix = b"Streaming text.\n" * 16384  # one 256 KiB importer read
    tail = b"The end.\n"
    with shelf(tmp_path) as (process, port, data):
        def listener_closed():
            with socket.socket() as probe:
                probe.settimeout(.2)
                return probe.connect_ex(("127.0.0.1", port)) != 0

        def chunks():
            yield prefix
            wait_for_prefix(data, len(prefix))
            process.send_signal(stop_signal())
            wait_for(listener_closed, "listener still accepting during shutdown", timeout=4)
            yield tail

        headers = {} if chunked else {"Content-Length": str(len(prefix) + len(tail))}
        with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
            conn.request("POST", "/api/books/import?filename=sample.txt",
                         body=chunks(), headers=headers, encode_chunked=chunked)
            reply = conn.getresponse()
            assert reply.status == 201 and json.load(reply)["ok"]
        process.wait(timeout=15)
        original, = (data / "books").glob("local_*/original.txt")
        assert original.read_bytes() == prefix + tail


def test_cli_accepts_large_declared_upload_and_cleans_up_stalled_client(tmp_path):
    with shelf(tmp_path) as (process, port, data):
        prefix = b"x" * (256 << 10)
        with closing(HTTPConnection("127.0.0.1", port, timeout=5)) as conn:
            conn.putrequest("POST", "/api/books/import?filename=large.txt")
            conn.putheader("Content-Length", str((1 << 30) + 1))
            conn.endheaders(prefix)
            wait_for_prefix(data, len(prefix))
            # Leave the client connected with an incomplete body throughout shutdown.
            process.send_signal(stop_signal())
            process.wait(timeout=15)
        assert not list((data / "books").glob(".import-*"))
        assert not list((data / "books").glob("local_*"))


def test_cli_input_keeps_partial_reads_and_cancels_without_socket_shutdown():
    from server.cli_http import _RequestInput

    cancelled = Event()
    client, server = socket.socketpair()
    with client, server, ThreadPoolExecutor(max_workers=1) as worker:
        server.settimeout(3)
        with BufferedReader(_RequestInput(server, cancelled)) as stream:
            client.sendall(b"partial")
            line = worker.submit(stream.readline)
            # Leave a partial line in the buffer across two receive polls.
            assert not wait([line], timeout=0.5).done
            client.sendall(b" line\n")
            assert line.result(timeout=1) == b"partial line\n"
            assert server.gettimeout() == 3

            client.sendall(b"x")
            body = worker.submit(stream.read, 2)
            # The reader is waiting for another byte. Keep the peer connected.
            assert not wait([body], timeout=0.25).done
            cancelled.set()
            with pytest.raises(ConnectionAbortedError):
                body.result(timeout=1)
            assert server.gettimeout() == 3


def test_cli_input_expires_when_peer_remains_idle():
    from server.cli_http import _RequestInput

    cancelled = Event()
    client, server = socket.socketpair()
    with client, server, ThreadPoolExecutor(max_workers=1) as worker:
        server.settimeout(0.5)
        with BufferedReader(_RequestInput(server, cancelled)) as stream:
            started = time.monotonic()
            read = worker.submit(stream.read, 1)
            try:
                assert wait([read], timeout=2).done
                with pytest.raises(TimeoutError):
                    read.result()
                assert time.monotonic() - started >= 0.5
            finally:
                cancelled.set()
