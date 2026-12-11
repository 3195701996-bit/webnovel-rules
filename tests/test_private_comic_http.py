"""Real HTTP sockets for range failures; independent services tested separately."""
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from threading import Event, Thread
import time
from types import SimpleNamespace

from PIL import Image
import pytest

from engine import private_comic, private_dav
from test_private_comic import sample


@contextmanager
def http_book(tmp_path, mode=""):
    target, original = sample(SimpleNamespace(share=tmp_path))
    raw = target.read_bytes()
    etag = '"' + hashlib.sha256(raw).hexdigest() + '"'
    release, prefix = Event(), Event()
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            calls.append(dict(path=self.path, range=self.headers.get("Range"),
                              etag=self.headers.get("If-Match"), auth=self.headers.get("Authorization")))
            first, last = map(int, self.headers.get("Range", "bytes=0-0")[6:].split("-"))
            status = {"ignored": 200, "changed": 412, "shorter": 416, "redirect": 302,
                      "denied": 403}.get(mode, 206)
            self.send_response(status)
            self.send_header("ETag", '"new"' if mode == "tag" else etag)
            self.send_header("Content-Range", f"bytes {first}-{last}/{len(raw) + (mode == 'range')}")
            data = raw[first:last + 1]
            self.send_header("Content-Length", str(len(data) + (mode == "length")))
            if mode == "encoded":
                self.send_header("Content-Encoding", "gzip")
            if mode == "redirect":
                self.send_header("Location", "https://example.invalid/never-follow")
            self.end_headers()
            try:
                if mode == "ignored":
                    # If the client waits for a whole 200 body, this test fails.
                    release.wait(5)
                elif mode == "stall":
                    self.wfile.write(data[:16]); self.wfile.flush(); prefix.set()
                    release.wait(10)
                    self.wfile.write(data[16:])
                else:
                    self.wfile.write(data[:8] if mode == "truncated" else data)
            except (BrokenPipeError, ConnectionResetError):
                pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as service:
        runner = Thread(target=service.serve_forever, daemon=True); runner.start()
        directory = private_dav.Directory(f"http://127.0.0.1:{service.server_port}/", "fixture", "local-only")
        try:
            yield directory, target, etag, original, calls, prefix, release
        finally:
            release.set(); service.shutdown(); runner.join()


def test_http_index_and_page_only_read_the_selected_ranges(tmp_path):
    with http_book(tmp_path) as (directory, target, etag, original, calls, *_):
        meta = private_comic.catalog(directory, [target.name], etag, target.stat().st_size)
        index_bytes = sum(int(c["range"].split("-")[1]) - int(c["range"][6:].split("-")[0]) + 1 for c in calls)
        assert index_bytes < 4096
        calls.clear()
        page = private_comic.page(directory, [target.name], etag, target.stat().st_size,
                                  meta["chapters"][0]["id"], 1)
        assert page[0] == original and Image.open(BytesIO(page[0])).size == (128, 128)
        assert all(c["etag"] == etag and c["auth"] == directory.auth for c in calls)
        assert sum(int(c["range"].split("-")[1]) - int(c["range"][6:].split("-")[0]) + 1 for c in calls) < len(original) + 8192


@pytest.mark.parametrize("mode,status", [("ignored",409), ("changed",409), ("shorter",409),
    ("tag",409), ("range",409), ("length",502), ("encoded",502), ("truncated",502),
    ("redirect",409), ("denied",403)])
def test_bad_range_responses_do_not_become_cached_pages(tmp_path, mode, status):
    with http_book(tmp_path, mode) as (directory, target, etag, original, calls, *_):
        start = time.monotonic()
        with pytest.raises(private_dav.DavError) as error:
            private_comic.catalog(directory, [target.name], etag, target.stat().st_size)
        assert error.value.status == status
        assert len(calls) == 1  # no full-file fallback, redirect, or retry storm
        if mode == "ignored":
            assert time.monotonic() - start < 2


def test_http_socket_body_cancel_is_not_delayed_until_read_timeout(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from engine.manga.private_archive import PrivateArchive
    from engine.manga.downloader import ImageRequestCancelled
    cancelled = Event()
    with http_book(tmp_path, "stall") as (directory, target, etag, original, calls, prefix, release):
        with ThreadPoolExecutor(1) as pool:
            future = pool.submit(private_comic.catalog, directory, [target.name], etag, target.stat().st_size,
                                 lambda sock: PrivateArchive()._watch(sock, cancelled.is_set))
            assert prefix.wait(3)
            cancelled.set()
            try:
                with pytest.raises(ImageRequestCancelled):
                    future.result(timeout=2)
            finally:
                release.set()


@pytest.mark.parametrize("value,expected", [('opaque', '"opaque"'), ('"opaque"', '"opaque"'),
    ('W/"opaque"', ''), ('W/opaque', ''), ('', ''), ('a"b', ''), ('bad\r\nvalue', '')])
def test_dav_property_normalizes_opaque_values_without_promoting_weak_tags(value, expected):
    assert private_dav.property_tag(value) == expected
