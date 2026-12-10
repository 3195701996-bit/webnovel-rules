"""Exercise actual HTTP sessions against two isolated proxy endpoints."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from engine import fetcher as fm, netproxy

Fetcher = getattr(fm, "REAL_FETCHER_CLASS", fm.Fetcher)


@pytest.fixture
def proxy_servers():
    servers = []
    release = threading.Event()
    started = threading.Event()
    hits = []

    def start(label):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append((label, self.path))
                if self.path.endswith("/slow"):
                    started.set()
                    if not release.wait(10):
                        self.send_error(504)
                        return
                payload = f"{label}: chapter body".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append((server, thread))
        return f"http://127.0.0.1:{server.server_port}"

    try:
        yield start, started, release, hits
    finally:
        release.set()
        for server, thread in servers:
            server.shutdown()
            server.server_close()
            thread.join(5)
            assert not thread.is_alive()


@pytest.mark.parametrize("backend", ["cloud", "curl"])
def test_setting_proxy_routes_new_chapters_without_interrupting_old_request(
        tmp_path, monkeypatch, proxy_servers, backend):
    if backend == "curl" and not fm._HAS_CURL:
        pytest.skip("curl_cffi unavailable")
    for name in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY",
                 "HTTPS_PROXY", "ALL_PROXY", "no_proxy", "NO_PROXY", "WR_PROXY"):
        monkeypatch.delenv(name, raising=False)
    # set_proxy writes os.environ directly. Register the absent/old value too,
    # otherwise delenv on an already absent key cannot undo that later write.
    monkeypatch.setenv("WR_PROXY", "")
    monkeypatch.setenv("WR_PROXY_FILE", str(tmp_path / "proxy.txt"))
    monkeypatch.setenv("WR_PROXY_HEALTHCHECK", "0")
    monkeypatch.setattr(netproxy, "_cached", None)
    monkeypatch.setattr(netproxy, "_env_pushed", None)
    monkeypatch.setattr(Fetcher, "_states", {})
    monkeypatch.setattr(Fetcher, "_proxy_good", [])
    monkeypatch.setattr(Fetcher, "_proxy_latency", {})
    monkeypatch.setattr(Fetcher, "_proxy_fails", {})
    monkeypatch.setattr(Fetcher, "_session_pool_size", classmethod(lambda cls: 1))
    monkeypatch.setattr(fm, "_HAS_CURL", backend == "curl")
    start, started, release, hits = proxy_servers
    first, second = start("first"), start("second")
    system = start("system")
    monkeypatch.setenv("http_proxy", system)
    from app import app
    client = app.test_client()
    source = {"bookSourceUrl": "http://8.8.8.8", "concurrentRate": "100/1"}
    fetcher = Fetcher()
    result, errors = [], []

    def old_request():
        try:
            result.append(fetcher.get("http://8.8.8.8/slow", source, retries=1, timeout=8))
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=old_request, daemon=True)
    try:
        assert client.post("/api/net/proxy", json={"proxy": first}).status_code == 200
        worker.start()
        assert started.wait(5), "first request never reached the old proxy"
        assert client.post("/api/net/proxy", json={"proxy": second}).status_code == 200
        assert fetcher.get("http://8.8.8.8/new", source, retries=1, timeout=3) == "second: chapter body"
        assert worker.is_alive(), "old request should still be waiting for its response body"
        release.set()
        worker.join(5)
        assert not worker.is_alive()
        assert not errors
        assert result == ["first: chapter body"]
        assert hits == [("first", "http://8.8.8.8/slow"), ("second", "http://8.8.8.8/new")]
    finally:
        release.set()
        if worker.ident is not None:
            worker.join(10)
        Fetcher.close_all()
