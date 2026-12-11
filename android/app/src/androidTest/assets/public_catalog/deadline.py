"""Isolated embedded-runtime checks; restores every transport hook before returning."""
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urljoin
from engine import opds


def verify():
    original = {key: getattr(opds, key) for key in
                ('address', 'url_is_public_resolved', 'pin_curl_session', 'proxy_dict', '_PUBLIC_TRANSFER_SLOTS')}
    observations = []
    try:
        for stage in ('headers', 'body'):
            entered, release = threading.Event(), threading.Event()
            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args): pass
                def do_GET(self):
                    entered.set()
                    try:
                        if stage == 'headers': release.wait(5)
                        self.send_response(200)
                        self.send_header('Content-Length', '9')
                        self.end_headers()
                        self.wfile.write(b'prefix'); self.wfile.flush()
                        if stage == 'body': release.wait(5)
                        self.wfile.write(b'end')
                    except (BrokenPipeError, ConnectionResetError): pass
            server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            slots = threading.BoundedSemaphore(1)
            opds._PUBLIC_TRANSFER_SLOTS = slots
            # This temporary local producer is intentionally limited to this test process.
            opds.address = lambda base, href: urljoin(base, href)
            opds.url_is_public_resolved = lambda url: (True, '')
            opds.pin_curl_session = lambda *args: None
            opds.proxy_dict = lambda: {}
            try:
                started = time.monotonic()
                try:
                    with opds.resource(f'http://127.0.0.1:{server.server_port}/', 100, .3):
                        raise AssertionError('an incomplete response was published')
                except opds.CatalogUnavailable:
                    pass
                elapsed = time.monotonic() - started
                assert entered.is_set() and elapsed < 1.5, (stage, elapsed)
                observations.append((stage, round(elapsed, 3)))
            finally:
                release.set()
                assert slots.acquire(timeout=3), 'worker failed to release its permit'
                slots.release()
                server.shutdown(); server.server_close(); thread.join(2)
    finally:
        for key, value in original.items(): setattr(opds, key, value)
    return observations


observations = verify()
print('PUBLIC_RESOURCE_DEADLINE', observations)
