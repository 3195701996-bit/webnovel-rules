"""Local-only real HTTP probe for the Android embedded novel fetcher."""
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from engine import netproxy
from engine.fetcher import Fetcher


def run():
    names = ("WR_PROXY", "WR_PROXY_HEALTHCHECK", "http_proxy", "HTTP_PROXY",
             "https_proxy", "HTTPS_PROXY", "ALL_PROXY", "all_proxy", "NO_PROXY", "no_proxy")
    saved = {name: os.environ.get(name) for name in names}
    pushed = netproxy._env_pushed
    release, started = threading.Event(), threading.Event()
    servers, hits, results, errors = [], [], [], []

    def start(label):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                hits.append([label, self.path])
                if self.path.endswith('/slow'):
                    started.set()
                    assert release.wait(12), 'slow request did not finish'
                payload = (label + ': chapter body').encode()
                self.send_response(200)
                self.send_header('Content-Type', 'text/plain; charset=utf-8')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        servers.append((server, thread))
        return 'http://127.0.0.1:%d' % server.server_port

    source = {'bookSourceUrl': 'http://8.8.8.8', 'concurrentRate': '100/1'}
    fetcher = Fetcher()

    def slow():
        try:
            results.append(fetcher.get('http://8.8.8.8/slow', source, timeout=10, retries=1))
        except Exception as error:
            errors.append(str(error))

    worker = threading.Thread(target=slow, daemon=True)
    try:
        for name in names:
            os.environ.pop(name, None)
        os.environ['WR_PROXY_HEALTHCHECK'] = '0'
        first, second, system = start('first'), start('second'), start('system')
        os.environ['http_proxy'] = system
        netproxy.set_proxy(first, persist=False)
        worker.start()
        assert started.wait(5), 'old request never reached the proxy'
        netproxy.set_proxy(second, persist=False)
        text = fetcher.get('http://8.8.8.8/new', source, timeout=3, retries=1)
        assert text == 'second: chapter body', text
        assert worker.is_alive(), 'old request was interrupted'
        release.set()
        worker.join(5)
        assert not worker.is_alive() and not errors, errors
        assert results == ['first: chapter body'], results
        assert hits == [['first', 'http://8.8.8.8/slow'], ['second', 'http://8.8.8.8/new']], hits
        assert not Fetcher._session_for(source).retired_sessions
        return 'old=first,new=second,system_proxy_hits=0,retired_sessions=0'
    finally:
        release.set()
        if worker.ident is not None:
            worker.join(12)
        for name, value in saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value
        netproxy._env_pushed = pushed
        netproxy._cached = None
        netproxy._HEALTH.update(value=None, ts=0.0, ok=True, err='', fell_back=False)
        netproxy.reset_channel_sessions()
        for server, thread in servers:
            server.shutdown()
            server.server_close()
            thread.join(5)
