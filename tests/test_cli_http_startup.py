"""Exercise the real CLI when reverse DNS is unavailable, without opening external sockets."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, ProxyHandler, Request

import pytest

ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def shelf(tmp_path):
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        port = probe.getsockname()[1]
    env = {k:v for k,v in os.environ.items() if not k.startswith('WR_')}
    env.update(WR_DATA_DIR=str(tmp_path / 'data'), WR_SOURCES_DIR=str(tmp_path / 'sources'),
               WR_DISABLE_BACKGROUND='1', WR_DEFER_INIT='1', PYTHONUNBUFFERED='1')
    script = """import socket
def no_reverse_dns(*args, **kwargs):
    raise AssertionError('Unexpected reverse DNS during local startup')
socket.getfqdn = no_reverse_dns
import app
app.main()
"""
    with (tmp_path / 'server.log').open('wb') as log:
        process = subprocess.Popen([sys.executable, '-c', script, '--host', '127.0.0.1', '--port', str(port)],
                                   cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT)
        try:
            yield process, f'http://127.0.0.1:{port}'
        finally:
            process.terminate()
            process.wait(timeout=10)


def test_cli_serves_without_reverse_dns_and_preserves_access_boundary(tmp_path):
    local = build_opener(ProxyHandler({}))
    with shelf(tmp_path) as (process, base):
        deadline = time.monotonic() + 15
        while True:
            assert process.poll() is None, (tmp_path / 'server.log').read_text()
            try:
                with local.open(base + '/api/health', timeout=1) as reply:
                    data = json.load(reply)
                break
            except URLError:
                if time.monotonic() >= deadline:
                    pytest.fail((tmp_path / 'server.log').read_text())
                time.sleep(.05)
        assert data['ok'] and data['runtime']['state'] == 'ready'
        with local.open(base + '/library', timeout=3) as reply:
            assert reply.status == 200 and b'<!DOCTYPE html>' in reply.read()
        # Do not let the WSGI host strip the evidence the application needs to
        # reject proxied access to an instance without its owner's password.
        for name in ('Forwarded', 'X-Forwarded-For', 'X-Real-IP'):
            req = Request(base + '/api/books', headers={name:'203.0.113.7'})
            with pytest.raises(HTTPError) as denied:
                local.open(req, timeout=3)
            assert denied.value.code == 403
