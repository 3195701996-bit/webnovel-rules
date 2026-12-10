"""Exercise the download routes and the actual image transport against a gated HTTP body."""
import gzip
import io
import json
import select
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest
from PIL import Image
from urllib3.response import HTTPResponse

from engine.manga import Chapter, ComicDetails, MangaAdapter
from engine.manga import download_manager as dm, downloader


def jpeg(color):
    buf = io.BytesIO()
    Image.new("RGB", (1200, 1800), color).save(buf, format="JPEG")
    return buf.getvalue()


def idle(manager, key):
    with manager._lock:
        worker = manager._threads.get(key)
    if worker is not None:
        worker.join(8)
        assert not worker.is_alive(), manager.status(key)
    return manager.status(key)


@pytest.fixture(params=["requests", "curl"])
def slow_origin(request, monkeypatch):
    backend = request.param
    if backend == "curl":
        pytest.importorskip("curl_cffi")
    first = jpeg("yellow")
    fresh = jpeg("green")
    stale = jpeg("red") + bytes(256 * 1024)
    chunk = 32 * 1024
    # urllib3 1.x has no read1 API and delivers fixed-size chunks.
    step = 16 * 1024 if backend == "requests" and not hasattr(HTTPResponse, "read1") else 1
    prefix, advance, disconnected = threading.Event(), threading.Event(), threading.Event()
    late_tail, tail_sent = threading.Event(), threading.Event()
    last_page, finish = threading.Event(), threading.Event()
    hits = []
    clock = time.monotonic()
    trace = []

    def record(event):
        trace.append((round(time.monotonic() - clock, 3), event))

    # Signal when the client has actually consumed the prefix. The HTTP reader,
    # cancellation checks and the session pool are real on both backends.
    class ObservedBody(io.BytesIO):
        def write(self, data):
            size = super().write(data)
            if self.tell() == chunk and self.getvalue() == stale[:chunk]:
                record("old prefix received")
                prefix.set()
            return size

    monkeypatch.setattr(downloader, "BytesIO", ObservedBody)

    class Origin(BaseHTTPRequestHandler):
        def do_GET(self):
            hits.append(self.path)
            slow = self.path == "/1.jpg" and hits.count(self.path) == 1
            body = first if self.path == "/0.jpg" else fresh
            if self.path == "/1.jpg":
                body = stale if slow else gzip.compress(fresh)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            if self.path == "/1.jpg" and not slow:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if slow:
                self.wfile.write(body[:chunk])
                record(f"old body {chunk} B sent")
                if not advance.wait(10):
                    return
                self.wfile.write(body[chunk:chunk + step])
                if select.select([self.connection], [], [], 5)[0]:
                    try:
                        eof = not self.connection.recv(1)
                    except ConnectionResetError:
                        eof = True
                    if eof:
                        record(f"old connection closed after {chunk + step} B of {len(body)}")
                        disconnected.set()
                if not late_tail.wait(10):
                    return
                try:
                    self.wfile.write(body[chunk + step:])
                except OSError:
                    pass
                record("old tail attempted")
                tail_sent.set()
            else:
                if self.path == "/2.jpg":
                    last_page.set()
                    if not finish.wait(10):
                        return
                self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Origin)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    origin = "http://127.0.0.1:%d" % server.server_port

    monkeypatch.setattr(downloader, "_curl_engine_available", lambda: backend == "curl")
    monkeypatch.setattr(downloader, "url_is_public_resolved",
                        lambda url: (url.startswith(origin + "/"), "fixture only"))

    def pin(session, url, proxy=None):
        assert url.startswith(origin + "/") and not proxy
        return True

    monkeypatch.setattr(downloader, "pin_requests_session", pin)
    monkeypatch.setattr(downloader, "pin_curl_session", pin)
    monkeypatch.setattr(downloader._netproxy, "current_proxy", lambda: "")
    try:
        yield SimpleNamespace(origin=origin, prefix=prefix, advance=advance, closed=disconnected,
                              late_tail=late_tail, tail_sent=tail_sent, last_page=last_page,
                              finish=finish, first=first, fresh=fresh, hits=hits, record=record)
    finally:
        for event in (advance, late_tail, finish):
            event.set()
        server.shutdown()
        server.server_close()
        thread.join()
        print(backend, trace)


@pytest.mark.parametrize("action", ["resume", "recheck", "replace"])
def test_pause_while_body_in_flight(tmp_path, monkeypatch, slow_origin, action):
    from app import app
    from server import manga_api, novel_api

    net = slow_origin

    class Source(MangaAdapter):
        key = "slowbody"
        name = "回环慢源"

        def comic_info(self, cid):
            return ComicDetails(cid, "慢响应体", chapters=[Chapter("ch", "单话")])

        def images(self, cid, chapter):
            # Empty initial list exercises the manager's real chapter recheck.
            if self.first_list and action == "recheck":
                self.first_list = False
                return []
            return [f"{net.origin}/{i}.jpg" for i in range(3)]

        first_list = True

    state = tmp_path / "tasks.json"
    library = tmp_path / "library.json"
    manager = dm.DownloadManager(state_file=str(state)).configure(
        downloads_root=str(tmp_path / "downloads"), state_dir=str(tmp_path / "state"),
        library_file=str(library))
    manager._adapter_pool = {Source.key: Source()}
    monkeypatch.setattr(manga_api, "_manga_dl", manager)
    monkeypatch.setattr(dm, "images_resolver", None)
    monkeypatch.setattr(dm, "library_change_hook", None)
    monkeypatch.setenv("WR_MANGA_DL_CONCURRENCY", "1")
    monkeypatch.setattr(novel_api, "_manga_dl", manager)
    client = app.test_client()
    query = "?source=slowbody&cid=book"
    key = "slowbody:book"
    directory = tmp_path / "downloads" / Source.key / "book" / "ch"
    saved = directory / "0000.jpg"
    missing = directory / "0001.jpg"
    start_url = "/api/manga/slowbody/book/download"
    selection = {"chapters": ["ch"]}
    try:
        start = client.post(start_url, json=selection)
        assert start.status_code == 200
        assert net.prefix.wait(8), manager.status(key)
        assert saved.read_bytes() == net.first
        mtime = saved.stat().st_mtime_ns
        assert not missing.exists()
        assert client.post("/api/manga/download/pause" + query).status_code == 200
        assert json.loads(state.read_text())[key]["paused"]
        if action == "replace":
            task_url = "/api/tasks/manga_" + key
            assert client.post(task_url + "/stop").json["stopped"]
            assert client.delete(task_url).json["ok"]
            early = client.post(start_url, json=selection).status_code
        else:
            early = client.post("/api/manga/download/resume" + query).status_code
        net.record(f"pause persisted, immediate {action} {early}, disk pages 1")
        assert early == 409
        net.advance.set()
        assert net.closed.wait(6), "Old client must close before the source releases the tail"
        paused = idle(manager, key)
        net.record(f"worker exited {paused['status']}, GET {net.hits.copy()}")
        persisted = json.loads(state.read_text())
        if action == "replace":
            assert paused["status"] == "idle" and key not in persisted
        else:
            assert paused["status"] == "paused" and not paused["error"]
            assert persisted[key]["status"] == "paused"
        assert net.hits == ["/0.jpg", "/1.jpg"]
        assert not library.exists() and not missing.exists()
        assert not list(directory.glob("*.tmp"))

        if action == "replace":
            assert client.post(start_url, json=selection).json["status"] == "queued"
        else:
            assert client.post("/api/manga/download/resume" + query).json["resumed"]
        assert net.last_page.wait(8)
        assert missing.read_bytes() == net.fresh
        net.record("resumed page 1 published")
        net.late_tail.set()
        assert net.tail_sent.wait(3)
        running = client.get("/api/manga/download/status" + query).json
        net.record(f"after old tail: {running['status']}, {running['images_done']} pages")
        assert running["status"] == "running" and running["images_done"] == 2
        assert missing.read_bytes() == net.fresh
        net.finish.set()
        done = idle(manager, key)
        net.record(f"final {done['status']}, {done['images_done']} pages")
        assert done["status"] == "done" and done["images_done"] == 3
        assert json.loads(state.read_text())[key]["status"] == "done"
        assert json.loads(library.read_text())[0]["images"] == 3
        assert net.hits == ["/0.jpg", "/1.jpg", "/1.jpg", "/2.jpg"]
        assert (saved.read_bytes(), saved.stat().st_mtime_ns) == (net.first, mtime)
        assert missing.read_bytes() == (directory / "0002.jpg").read_bytes() == net.fresh
        assert not list(directory.glob("*.tmp"))
    finally:
        for event in (net.advance, net.late_tail, net.finish):
            event.set()
        idle(manager, key)


@pytest.mark.parametrize("handover", ["cancel", "expired-owner"])
def test_visible_reader_survives_old_image_transfer(tmp_path, monkeypatch, slow_origin, handover):
    net = slow_origin
    cancelled, joined = threading.Event(), threading.Event()
    adapter = SimpleNamespace(key="slow-visible", concurrent=1, image_headers=lambda url: {}, image_url=lambda url: url)
    image = downloader.ImageDownloader(adapter, str(tmp_path), min_interval=0)
    original_wait = downloader._ImageFlight.wait
    results = {}

    def wait(flight, timeout=None):
        joined.set()
        return original_wait(flight, timeout)

    monkeypatch.setattr(downloader._ImageFlight, "wait", wait)
    if handover == "expired-owner":
        monkeypatch.setattr(downloader, "_FLIGHT_WAIT_MIN", 0.15)
        monkeypatch.setattr(downloader, "_FLIGHT_WAIT_FACTOR", 0)

    def get(label, check=None):
        try:
            results[label] = image.get(net.origin + "/1.jpg", "book", "ch", 0,
                                      priority="prefetch" if label == "old" else "interactive", cancel_check=check)
        except Exception as exc:
            results[label] = exc
        finally:
            net.record(label + " caller exited")

    old = threading.Thread(target=get, args=("old", cancelled.is_set))
    visible = threading.Thread(target=get, args=("visible",))
    old.start()
    try:
        assert net.prefix.wait(4)
        visible.start()
        assert joined.wait(2)
        net.record(handover + " requested while old body held")
        if handover == "cancel":
            cancelled.set()
            net.advance.set()
        visible.join(4)
        assert not visible.is_alive() and isinstance(results.get("visible"), tuple), results
        target = tmp_path / "ch/0000.jpg"
        assert target.read_bytes() == net.fresh
        net.record("fresh visible page published")
        net.advance.set()
        assert net.closed.wait(4), "Old transfer must exit without consuming its held tail"
        old.join(3)
        assert not old.is_alive() and isinstance(results["old"], downloader.ImageRequestCancelled)
        net.late_tail.set()
        assert net.tail_sent.wait(2)
        assert target.read_bytes() == net.fresh
        assert image._flight == {} and not list(target.parent.glob("*.tmp"))
        assert net.hits == ["/1.jpg", "/1.jpg"]
        with Image.open(target) as actual:
            assert actual.getpixel((300, 300))[1] > 100
        net.record("late old tail cannot overwrite fresh decoded page")
    finally:
        for event in (cancelled, net.advance, net.late_tail, net.finish):
            event.set()
        old.join(4)
        if visible.ident is not None:
            visible.join(4)
