"""The complete public transfer budget includes DNS, headers and a stalled body."""
from io import BytesIO
import threading
import time

import pytest
import requests

from engine import opds

URL = 'https://catalog.example/feed'


@pytest.fixture
def transport(monkeypatch):
    calls = []
    closed = []
    class Response:
        status_code = 200
        is_redirect = False
        headers = {'Content-Type': 'application/atom+xml; charset=utf-8'}
        def __enter__(self): return self
        def __exit__(self, *args): closed.append('response')
        def iter_content(self, size): yield b'<feed/>'
    class Session:
        trust_env = True
        proxies = {}
        def __enter__(self): return self
        def __exit__(self, *args): closed.append('session')
        def get(self, url, **options):
            assert self.trust_env is False
            assert options['allow_redirects'] is False
            calls.append(url)
            return Response()
    monkeypatch.setattr(opds.requests, 'Session', Session)
    monkeypatch.setattr(opds, 'proxy_dict', lambda: {})
    monkeypatch.setattr(opds, 'url_is_public_resolved', lambda url: (True, ''))
    monkeypatch.setattr(opds, 'pin_curl_session', lambda session, url: None)
    return Session, Response, calls, closed


def test_success_charset_borrowed_file_and_stream_ownership(transport):
    with opds.resource(URL, 100, 1, include_charset=True) as (final, mime, file):
        assert final == URL and mime == 'application/atom+xml; charset=utf-8'
        assert file.read() == b'<feed/>'
    assert file.closed
    borrowed = BytesIO()
    with opds.resource(URL, 100, 1, output_file=borrowed) as (_, mime, file):
        assert mime == 'application/atom+xml' and file is borrowed
        assert file.read() == b'<feed/>'
    assert not borrowed.closed


@pytest.mark.parametrize('stage', ['dns', 'pin', 'headers', 'body'])
def test_stalled_stage_returns_on_budget_without_late_output(transport, monkeypatch, stage):
    Session, Response, calls, closed = transport
    entered, release, ended = threading.Event(), threading.Event(), threading.Event()
    def stall():
        entered.set()
        try:
            assert release.wait(5)
        finally:
            ended.set()
    if stage == 'dns':
        def dns(url): stall(); return True, ''
        monkeypatch.setattr(opds, 'url_is_public_resolved', dns)
    elif stage == 'pin':
        monkeypatch.setattr(opds, 'pin_curl_session', lambda *args: stall())
    elif stage == 'headers':
        def get(self, url, **kwargs): stall(); calls.append(url); return Response()
        monkeypatch.setattr(Session, 'get', get)
    else:
        def blocks(self, size):
            yield b'prefix'
            stall()
            yield b'late'
        monkeypatch.setattr(Response, 'iter_content', blocks)
    borrowed = BytesIO(b'original')
    started = time.monotonic()
    try:
        with pytest.raises(opds.CatalogUnavailable, match='超时'):
            with opds.resource(URL, 100, .12, output_file=borrowed):
                pytest.fail('partial publication must not be returned')
        assert entered.is_set()
        assert time.monotonic() - started < .65
        at_timeout = borrowed.getvalue()
        if stage != 'body': assert at_timeout == b'original'
    finally:
        release.set()
        assert ended.wait(2)
    end = time.monotonic() + 2
    while 'session' not in closed and time.monotonic() < end: time.sleep(.005)
    assert 'session' in closed
    assert borrowed.getvalue() == at_timeout and not borrowed.closed
    if stage in ('dns', 'pin'): assert not calls  # Expired DNS must not start HTTP later.


def test_saturation_bounds_workers_and_recovers(transport, monkeypatch):
    Session, Response, calls, closed = transport
    slots = threading.BoundedSemaphore(2)
    monkeypatch.setattr(opds, '_PUBLIC_TRANSFER_SLOTS', slots)
    release = threading.Event()
    entered = []
    def dns(url):
        entered.append(url)
        assert release.wait(5)
        return True, ''
    monkeypatch.setattr(opds, 'url_is_public_resolved', dns)
    try:
        for _ in range(2):
            with pytest.raises(opds.CatalogUnavailable):
                with opds.resource(URL, 100, .08): pass
        assert len(entered) == 2
        started = time.monotonic()
        with pytest.raises(opds.CatalogUnavailable, match='超时'):
            with opds.resource(URL, 100, .08): pass
        assert time.monotonic() - started < .6
        assert len(entered) == 2 and not calls
    finally:
        release.set()
        # Wait for both real worker permits; no daemon remains tied to monkeypatches.
        assert slots.acquire(timeout=2)
        assert slots.acquire(timeout=2)
        slots.release(); slots.release()
    monkeypatch.setattr(opds, 'url_is_public_resolved', lambda url: (True, ''))
    with opds.resource(URL, 100, 1) as (_, _, file): assert file.read() == b'<feed/>'


def test_redirects_revalidate_destination_and_preserve_http_error(transport, monkeypatch):
    Session, Response, calls, closed = transport
    validated = []
    def get(self, url, **kwargs):
        calls.append(url)
        response = Response()
        if len(calls) == 1:
            response.is_redirect = True
            response.headers = {'Location': '/next'}
        else:
            response.status_code = 429
            response.headers = {'Retry-After': '9'}
        return response
    monkeypatch.setattr(Session, 'get', get)
    with pytest.raises(opds.ResourceHTTPError) as exc:
        with opds.resource(URL, 100, 1, validate_url=validated.append): pass
    assert validated == calls == [URL, 'https://catalog.example/next']
    assert exc.value.status == 429 and exc.value.retry_after == '9'


def test_private_redirect_and_oversized_body_are_rejected(transport, monkeypatch):
    Session, Response, calls, closed = transport
    def bad(self, url, **kwargs):
        reply = Response(); reply.is_redirect = True
        reply.headers = {'Location': 'http://127.0.0.1/feed'}
        return reply
    monkeypatch.setattr(Session, 'get', bad)
    with pytest.raises(ValueError):
        with opds.resource(URL, 100, 1): pass
    monkeypatch.setattr(Session, 'get', lambda *args, **kwargs: Response())
    with pytest.raises(opds.ResourceTooLarge):
        with opds.resource(URL, 2, 1): pass
    monkeypatch.setattr(Session, 'get', lambda *args, **kwargs: (_ for _ in ()).throw(requests.exceptions.SSLError('bad chain')))
    with pytest.raises(requests.exceptions.SSLError):
        with opds.resource(URL, 100, 1): pass


@pytest.mark.parametrize('stage', ['headers', 'body'])
def test_real_peer_stall_is_bounded_and_worker_releases(stage, monkeypatch):
    """Local transport fixture only: public URL admission stays covered separately."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from urllib.parse import urljoin
    release, entered = threading.Event(), threading.Event()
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
    monkeypatch.setattr(opds, '_PUBLIC_TRANSFER_SLOTS', slots)
    monkeypatch.setattr(opds, 'address', lambda base, href: urljoin(base, href))
    monkeypatch.setattr(opds, 'url_is_public_resolved', lambda url: (True, ''))
    monkeypatch.setattr(opds, 'pin_curl_session', lambda *args: None)
    monkeypatch.setattr(opds, 'proxy_dict', lambda: {})
    try:
        started = time.monotonic()
        with pytest.raises(opds.CatalogUnavailable, match='超时'):
            with opds.resource(f'http://127.0.0.1:{server.server_port}/', 100, .15): pass
        assert entered.is_set() and time.monotonic() - started < .7
    finally:
        release.set()
        assert slots.acquire(timeout=2)
        slots.release()
        server.shutdown(); server.server_close(); thread.join(2)
