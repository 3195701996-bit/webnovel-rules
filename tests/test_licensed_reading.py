"""Local LCP preflight and desktop hand-off. Fixtures are metadata, never valid grants."""
import json
import zipfile

import pytest

from engine import licensed_epub as lcp
from server import licensed_reading as desktop


def epub(path, rights=None, *, missing=False):
    license_doc = {'id': 'metadata-only', 'encryption': {'profile': 'fixture'},
                   'signature': {'value': 'not a signature'}, 'rights': rights or {}}
    with zipfile.ZipFile(path, 'w') as book:
        book.writestr('mimetype', 'application/epub+zip')
        book.writestr('META-INF/encryption.xml', f'<encryption xmlns:ds="http://www.w3.org/2000/09/xmldsig#">'
                      f'<ds:RetrievalMethod Type="{lcp.KEY_TYPE}" URI="license.lcpl#/encryption/content_key"/>'
                      '</encryption>')
        if not missing:
            book.writestr('META-INF/license.lcpl', json.dumps(license_doc))
    return path


@pytest.mark.parametrize('rights,expected', [
    ({'end': '2005-01-01T08:00:00+08:00'}, lcp.EXPIRED),
    ({'start': '2099-01-01T00:00:00Z'}, lcp.FUTURE),
    ({'end': '2005-01-01'}, lcp.INVALID), ({'end': None}, lcp.INVALID),
    ({'end': '2005-01-01T00:00:00Z', 'start': '2099-01-01T00:00:00Z'}, lcp.INVALID),
    ({}, ''),
])
def test_only_preflight_never_grants_access(tmp_path, rights, expected):
    path = epub(tmp_path / 'book.epub', rights)
    before = path.read_bytes()
    assert lcp.preflight(path) == expected
    assert path.read_bytes() == before


def test_missing_corrupt_and_plain_epub(tmp_path):
    path = epub(tmp_path / 'book.epub', missing=True)
    assert lcp.preflight(path) == lcp.MISSING
    path.write_bytes(b'not an epub')
    assert lcp.preflight(path) == lcp.INVALID
    with zipfile.ZipFile(path, 'w') as z:
        z.writestr('mimetype', 'application/epub+zip')
    assert lcp.preflight(path) == lcp.UNSUPPORTED


def test_only_direct_local_shelf_can_prompt(monkeypatch):
    from flask import Flask
    app = Flask(__name__)
    app.register_blueprint(desktop.bp)
    client = app.test_client()
    monkeypatch.setattr(desktop, '_installed', lambda: True)
    monkeypatch.setattr(desktop, '_choose', lambda: pytest.fail('unexpected native dialog'))
    headers = {'Origin': 'http://localhost', 'X-Local-Book': 'choose'}
    for options in [
        {}, {'headers': {'Origin': 'http://localhost'}},
        {'headers': {**headers, 'Origin': 'http://localhost:9000'}},
        {'headers': {**headers, 'Forwarded': 'for=192.0.2.7'}},
        {'headers': headers, 'base_url': 'http://reader.example'},
        {'headers': headers, 'environ_overrides': {'REMOTE_ADDR': '192.0.2.7'}},
        {'headers': headers, 'json': {'file': 'arbitrary.epub'}},
    ]:
        assert client.post('/api/licensed-reading', **options).status_code == 403
    assert not client.get('/api/licensed-reading', base_url='https://reader.example').json['available']
    with desktop._picker_lock:
        assert client.post('/api/licensed-reading', headers=headers).status_code == 409


def test_shelf_chrome_cancel_expired_missing_then_handoff(reader_browser, tmp_path, monkeypatch):
    from playwright.sync_api import expect
    base, page = reader_browser
    expired = epub(tmp_path / 'expired.epub', {'end': '2005-01-01T00:00:00Z'})
    missing = epub(tmp_path / 'missing.epub', missing=True)
    candidate = epub(tmp_path / 'candidate.epub')
    choices = iter(['', str(expired), str(missing), str(candidate)])
    opened = []
    monkeypatch.setattr(desktop, '_installed', lambda: True)
    monkeypatch.setattr(desktop, '_choose', lambda: next(choices))
    monkeypatch.setattr(desktop, '_open', opened.append)
    page.goto(base + '/library?tab=downloaded')
    page.get_by_text('打开本地授权书', exact=True).click()
    panel = page.locator('#licensed-reading')
    for message in ('已取消', '已经到期', '缺少内嵌许可', '已请求 Thorium 打开并核验许可'):
        panel.get_by_role('button').click()
        expect(panel.get_by_role('status')).to_contain_text(message)
    assert opened == [str(candidate)]


def test_standalone_license_never_opens_or_fetches_its_publication(tmp_path):
    doc = {'id': 'sample', 'signature': {'value': 'fixture'}, 'encryption': {'profile': 'fixture'},
           'links': [{'rel': 'publication', 'href': 'https://invalid.example/book.epub'}]}
    path = tmp_path / 'standalone.lcpl'
    path.write_text(json.dumps(doc))
    assert '单独的许可' in lcp.preflight(path)
    doc['rights'] = {'end': '2023-01-20T00:08:15Z'}
    path.write_text(json.dumps(doc))
    assert lcp.preflight(path) == lcp.EXPIRED


def test_caller_keeps_descriptor_without_needing_a_reopenable_path(tmp_path):
    path = epub(tmp_path / 'unlinked.epub', missing=True)
    with path.open('rb') as source:
        path.unlink()
        assert lcp.preflight(source.fileno()) == lcp.MISSING
        assert source.fileno() >= 0


def test_official_basic_profile_expired_book_stops_before_launch(monkeypatch):
    from pathlib import Path
    from datetime import datetime

    class AfterLoan(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 3, 23, tzinfo=tz)

    monkeypatch.setattr(lcp, 'datetime', AfterLoan)
    path = Path(__file__).parent / 'fixtures/licensed_reading/expired-basic.epub'
    assert lcp.preflight(path) == lcp.EXPIRED


def test_ambiguous_or_oversized_metadata_stops_before_launch(tmp_path):
    path = epub(tmp_path / 'book.epub', missing=True)
    with zipfile.ZipFile(path, 'a') as book:
        book.writestr('META-INF/license.lcpl', b' ' * (256 * 1024 + 1))
    assert lcp.preflight(path) == lcp.INVALID
    with pytest.warns(UserWarning, match='Duplicate'), zipfile.ZipFile(path, 'a') as book:
        book.writestr('META-INF/license.lcpl', '{}')
    assert lcp.preflight(path) == lcp.INVALID


@pytest.mark.parametrize('platform', ['linux', 'freebsd'])
def test_unsupported_desktop_platform_never_prompts_or_launches(monkeypatch, platform):
    monkeypatch.setattr(desktop.sys, 'platform', platform)
    def unexpected(*args, **kwargs):
        pytest.fail('Unsupported desktop must not invoke a system program')
    monkeypatch.setattr(desktop.subprocess, 'run', unexpected)
    monkeypatch.setattr(desktop.subprocess, 'Popen', unexpected)
    assert not desktop._installed()
    with pytest.raises(OSError, match='not supported'):
        desktop._choose()
    with pytest.raises(OSError, match='not supported'):
        desktop._open('/tmp/unsupported.epub')


def test_windows_availability_requires_reader_and_system_picker(monkeypatch, tmp_path):
    monkeypatch.setattr(desktop.sys, 'platform', 'win32')
    for key in ('LOCALAPPDATA', 'ProgramFiles', 'ProgramFiles(x86)', 'SystemRoot'):
        monkeypatch.delenv(key, raising=False)
    # An executable next to the server must never be picked up through cwd.
    monkeypatch.chdir(tmp_path)
    (tmp_path / 'Thorium.exe').touch()
    assert not desktop._installed()
    local = tmp_path / '本人 AppData'
    reader = local / 'Programs/Thorium/Thorium.exe'
    reader.parent.mkdir(parents=True)
    reader.touch()
    monkeypatch.setenv('LOCALAPPDATA', str(local))
    assert desktop._windows_thorium() == reader
    assert not desktop._installed()
    system = tmp_path / 'Windows'
    picker = system / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    picker.parent.mkdir(parents=True)
    picker.touch()
    monkeypatch.setenv('SystemRoot', str(system))
    assert desktop._installed()
    reader.unlink()
    assert not desktop._installed()


@pytest.mark.parametrize('output', ['', 'C:\\本人书库\\授权书 & $name.epub'])
def test_windows_picker_cancel_and_unicode_are_not_shell_commands(monkeypatch, tmp_path, output):
    import base64
    import subprocess
    monkeypatch.setattr(desktop.sys, 'platform', 'win32')
    picker = tmp_path / 'powershell.exe'
    monkeypatch.setattr(desktop, '_windows_powershell', lambda: picker)
    calls = []

    def run(args, **kwargs):
        calls.append((args, kwargs))
        return subprocess.CompletedProcess(args, 0, stdout=output)

    monkeypatch.setattr(desktop.subprocess, 'run', run)
    assert desktop._choose() == output
    args, options = calls[0]
    assert args[:5] == [str(picker), '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand']
    assert base64.b64decode(args[5]).decode('utf-16le') == desktop._WINDOWS_PICK
    assert options['check'] and options['encoding'] == 'utf-8' and options['timeout'] == 120
    assert not options.get('shell')


def test_windows_handoff_uses_specific_reader_and_preserves_filename(monkeypatch, tmp_path):
    from subprocess import TimeoutExpired, CalledProcessError
    monkeypatch.setattr(desktop.sys, 'platform', 'win32')
    reader = tmp_path / 'Programs/Thorium/Thorium.exe'
    monkeypatch.setattr(desktop, '_windows_thorium', lambda: reader)
    path = 'C:\\本人书库\\我的书 & $(command).epub'
    calls = []

    class Running:
        def __init__(self, args, **options):
            self.args = args
            calls.append((args, options))

        def wait(self, timeout):
            raise TimeoutExpired(self.args, timeout)

    monkeypatch.setattr(desktop.subprocess, 'Popen', Running)
    desktop._open(path)
    assert calls[0][0] == [str(reader), path]
    assert not calls[0][1].get('shell')
    monkeypatch.setattr(Running, 'wait', lambda *a, **kw: 127)
    with pytest.raises(CalledProcessError):
        desktop._open(path)
    monkeypatch.setattr(desktop, '_windows_thorium', lambda: None)
    with pytest.raises(FileNotFoundError):
        desktop._open(path)
