"""Hand a user-selected local book to a separately installed desktop reader."""
import ipaddress
import os
import subprocess
import sys
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, request
from engine.licensed_epub import preflight

bp = Blueprint('licensed_reading', __name__)
_picker_lock = Lock()
_THORIUM = Path('/Applications/Thorium.app')
_LINUX_THORIUM = Path('/opt/Thorium/thorium')
_ZENITY = Path('/usr/bin/zenity')
_MANUAL = '请在这台设备的授权阅读器中选择“导入出版物”，打开含本人许可的本地 EPUB。'
_PICK = '''try
    set selectedBook to choose file with prompt "选择交给 Thorium 的本人授权 EPUB" of type {"epub", "lcpl"}
    return POSIX path of selectedBook
on error number -128
    return ""
end try'''
_WINDOWS_PICK = '''$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
Add-Type -AssemblyName System.Windows.Forms
$dialog = New-Object System.Windows.Forms.OpenFileDialog
try {
    $dialog.Title = '选择交给 Thorium 的本人授权 EPUB'
    $dialog.Filter = 'EPUB / LCPL|*.epub;*.lcpl'
    $dialog.Multiselect = $false
    $dialog.CheckFileExists = $true
    $dialog.CheckPathExists = $true
    $dialog.RestoreDirectory = $true
    if ($dialog.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) {
        [Console]::Write($dialog.FileName)
    }
} finally {
    $dialog.Dispose()
}'''


def _windows_thorium():
    # Official NSIS installs use these fixed directories. Do not launch a
    # similarly named executable from the working directory or PATH.
    for variable, suffix in (
            ('LOCALAPPDATA', ('Programs', 'Thorium', 'Thorium.exe')),
            ('ProgramFiles', ('Thorium', 'Thorium.exe')),
            ('ProgramFiles(x86)', ('Thorium', 'Thorium.exe'))):
        root = os.environ.get(variable)
        if root and Path(root).is_absolute():
            candidate = Path(root).joinpath(*suffix)
            if candidate.is_file():
                return candidate
    return None


def _windows_powershell():
    root = os.environ.get('SystemRoot')
    if root and Path(root).is_absolute():
        candidate = Path(root) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
        if candidate.is_file():
            return candidate
    return None


def _local():
    try:
        return (ipaddress.ip_address(request.remote_addr).is_loopback
                and urlsplit(request.host_url).hostname in ('127.0.0.1', 'localhost', '::1')
                and not any(k.lower() == 'forwarded' or k.lower().startswith('x-forwarded-')
                            for k in request.headers.keys()))
    except (ValueError, TypeError):
        return False


def _installed():
    if sys.platform == 'darwin':
        return (_THORIUM / 'Contents/MacOS/Thorium').is_file()
    if sys.platform == 'win32':
        return _windows_thorium() is not None and _windows_powershell() is not None
    return (sys.platform.startswith('linux') and bool(os.getenv('DISPLAY') or os.getenv('WAYLAND_DISPLAY'))
            and _LINUX_THORIUM.is_file() and _ZENITY.is_file())


def _choose():
    if sys.platform == 'win32':
        import base64
        powershell = _windows_powershell()
        if powershell is None:
            raise FileNotFoundError('Windows PowerShell is unavailable')
        # The command is constant; no selected filename is evaluated as code.
        encoded = base64.b64encode(_WINDOWS_PICK.encode('utf-16le')).decode('ascii')
        result = subprocess.run(
            [str(powershell), '-NoProfile', '-NonInteractive', '-STA', '-EncodedCommand', encoded],
            check=True, capture_output=True, encoding='utf-8', timeout=120,
            creationflags=0x08000000,  # CREATE_NO_WINDOW: only the native picker is shown.
        )
        return result.stdout
    if sys.platform.startswith('linux'):
        result = subprocess.run([str(_ZENITY), '--file-selection', '--title=选择交给 Thorium 的本人授权 EPUB',
                                 '--file-filter=EPUB / LCPL | *.epub *.EPUB *.lcpl *.LCPL'],
                                capture_output=True, text=True, timeout=120)
        if result.returncode == 1:
            return ''
        result.check_returncode()
        return result.stdout.removesuffix('\n')
    result = subprocess.run(['/usr/bin/osascript', '-e', _PICK], check=True,
                            capture_output=True, text=True, timeout=120)
    return result.stdout.removesuffix('\n')


def _open(path):
    if sys.platform.startswith('linux') or sys.platform == 'win32':
        windows = sys.platform == 'win32'
        reader = _windows_thorium() if windows else _LINUX_THORIUM
        if reader is None:
            raise FileNotFoundError('Thorium is unavailable')
        options = {'creationflags': 0x08000000} if windows else {'start_new_session': True}
        process = subprocess.Popen([str(reader), path], stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **options)
        try:
            code = process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            return
        if code:
            raise subprocess.CalledProcessError(code, process.args)
        return
    subprocess.run(['/usr/bin/open', '-a', str(_THORIUM), path], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)


@bp.get('/api/licensed-reading')
def availability():
    return jsonify(available=_local() and _installed(), guidance=_MANUAL)


@bp.post('/api/licensed-reading')
def open_licensed():
    if (not _local() or request.headers.get('Origin') != request.host_url.rstrip('/')
            or request.headers.get('X-Local-Book') != 'choose' or request.content_length
            or request.headers.get('Transfer-Encoding')):
        return jsonify(message='请从本机书架选择文件。'), 403
    if not _installed():
        return jsonify(message=_MANUAL), 409
    if not _picker_lock.acquire(blocking=False):
        return jsonify(message='请先完成已打开的文件选择。'), 409
    try:
        path = _choose()
        if not path:
            return jsonify(message='已取消选书。')
        if not Path(path).is_absolute() or Path(path).suffix.lower() not in {'.epub', '.lcpl'}:
            return jsonify(message='请选择本机 EPUB 文件。'), 400
        reason = preflight(path)
        if reason:
            return jsonify(message=reason), 422
        if Path(path).suffix.lower() != '.epub':
            return jsonify(message='请选择扩展名为 EPUB 的完整授权书。'), 422
        _open(path)
        return jsonify(message='已请求 Thorium 打开并核验许可。下次可在 Thorium 书库中继续阅读。')
    except (OSError, subprocess.SubprocessError):
        return jsonify(message='未能完成本机选书或打开操作。请重试，或直接在 Thorium 中打开。'), 503
    finally:
        _picker_lock.release()
