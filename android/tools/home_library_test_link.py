"""Loopback fault switch for HomeLibraryOfflineProgressTest with a real synthetic Komga.

Run with the fixture's HTTP port and a distinct local relay port. adb reverse the
relay port for the embedded engine and the original port for the test observer.
The opt-in native tests use the HomeLibrary086_API35 AVD and a private cache
file named home086-test.json. Its url points to the forwarded relay, direct to
the forwarded Komga. Supply first and second (two test keys for the same user)
and observer (a second user with access to the fixture). The test library
海岸图册 contains 海岸交班簿, two volumes with three teal/orange/navy pages each.
The relay never stores or logs credentials, bodies, or account names.
"""
import argparse
import http.client
import json
import re
import threading
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit


class Link(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def handle_request(self):
        path = urlsplit(self.path).path
        if path.startswith("/__test/"):
            action = path.removeprefix("/__test/")
            with self.server.lock:
                if action in ("up", "down", "hold") and self.command == "POST":
                    self.server.mode = action
                elif action != "status" or self.command != "GET":
                    return self.reply(404, b"", "text/plain")
                result = dict(mode=self.server.mode, writes=dict(self.server.writes))
            return self.reply(200, json.dumps(result).encode(), "application/json")
        if not path.startswith("/api/") or not self.path.startswith("/api/"):
            return self.reply(404, b"", "text/plain")
        with self.server.lock:
            mode = self.server.mode
        if mode == "down" or (mode == "hold" and self.command == "PATCH"):
            return self.reply(503, b"", "text/plain")
        upstream = http.client.HTTPConnection("127.0.0.1", self.server.upstream, timeout=15)
        try:
            size = int(self.headers.get("Content-Length", 0))
            headers = {k: self.headers[k] for k in ("X-API-Key", "Content-Type", "Accept") if k in self.headers}
            upstream.request(self.command, self.path, self.rfile.read(size) if size else None, headers)
            res = upstream.getresponse()
            content = res.read()
            book = re.fullmatch(r"/api/v1/books/([A-Za-z0-9_-]+)/read-progress", path)
            if book and self.command == "PATCH" and 200 <= res.status < 300:
                with self.server.lock:
                    self.server.writes[book[1]] += 1
            self.reply(res.status, content, res.getheader("Content-Type", "application/octet-stream"))
        except OSError:
            self.reply(502, b"", "text/plain")
        finally:
            upstream.close()

    do_GET = do_PATCH = handle_request
    do_POST = handle_request


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("upstream", type=int)
    parser.add_argument("relay", type=int)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.relay), Link) as server:
        server.upstream = args.upstream
        server.mode = "up"
        server.writes = Counter()
        server.lock = threading.Lock()
        server.serve_forever()
