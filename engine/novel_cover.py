"""Offline covers for novels whose source metadata contains a public image URL."""
import hashlib
import os
import tempfile
import time
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import requests

from .app_utils import text_write_lock
from .epub_assets import raster_info
from .netproxy import proxy_dict
from .urlsec import pin_curl_session, url_is_public_resolved

MAX_BYTES = 12 << 20


def source_url(book):
    cover = book.get('cover')
    if not isinstance(cover, str) or not cover.strip():
        return ''
    try:
        url = urljoin(book.get('book_url') or '', cover.strip())
        parts = urlsplit(url)
        if parts.scheme in ('https', 'http') and parts.hostname and not (parts.username or parts.password):
            return url
    except ValueError:
        pass
    return ''


def cache_name(url):
    return 'source-cover-' + hashlib.sha256(url.encode()).hexdigest() + '.img'


def cached_cover(directory, url):
    path = Path(directory) / cache_name(url)
    if path.is_symlink():
        raise ValueError('本地封面路径异常')
    if not path.exists():
        return None
    with path.open('rb') as stream:
        data = stream.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError('本地封面文件过大')
    filename, _, _ = raster_info(data, '书源封面')
    return filename, data, ''


def fetch_public_image(url, *, deadline=None, max_bytes=MAX_BYTES):
    deadline = min(deadline or float("inf"), time.monotonic() + 25)
    max_bytes = min(MAX_BYTES, max_bytes)
    with requests.Session() as session:
        session.trust_env = False
        session.proxies.update(proxy_dict() or {})
        for _ in range(6):
            public, reason = url_is_public_resolved(url)
            if not public:
                raise ValueError('无法读取书源封面，' + reason)
            pin_curl_session(session, url)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            with session.get(url, stream=True, allow_redirects=False,
                             timeout=(min(5, remaining), min(8, remaining))) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers['Location'])
                    if not source_url({'cover': url}):
                        raise ValueError('封面跳转地址无效')
                    continue
                if response.status_code != 200:
                    raise ValueError(f'书源封面返回 HTTP {response.status_code}')
                data = bytearray()
                for block in response.iter_content(64 * 1024):
                    if len(data) + len(block) > max_bytes:
                        raise ValueError('书源封面文件过大')
                    if time.monotonic() >= deadline:
                        raise ValueError('获取书源封面超时')
                    data.extend(block)
                return bytes(data)
    raise ValueError('封面请求超时或跳转次数过多')


def _fetch(url):
    return fetch_public_image(url)


def cache_source_cover(directory, url):
    root = Path(directory)
    path = root / cache_name(url)
    if root.is_symlink():
        raise ValueError('本地书籍目录异常')
    # Concurrent taps for the same URL share the first successful write.
    with text_write_lock(path):
        if path.is_symlink():
            raise ValueError('本地封面路径异常')
        try:
            if cached_cover(root, url):
                return
        except ValueError:
            pass  # Replace a damaged cache only after the new image decodes.
        original = root.stat()
        data = _fetch(url)
        raster_info(data, '书源封面')
        if not os.path.samestat(original, root.stat()):
            raise ValueError('本地书籍目录已变化，请重新打开详情')
        temp = tempfile.NamedTemporaryFile(dir=root, delete=False)
        try:
            with temp:
                temp.write(data)
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(temp.name, path)
        finally:
            Path(temp.name).unlink(missing_ok=True)
