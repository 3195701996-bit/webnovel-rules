"""Preflight a local LCP EPUB. Only the external reading system authenticates licenses."""
import json
import os
import stat
import zipfile
import zlib
from datetime import datetime, timezone

from lxml import etree

MISSING = '这本加密 EPUB 缺少内嵌许可。请向提供方取得含本人许可的完整 EPUB。'
EXPIRED = '文件中注明的许可已经到期。请向提供方取得更新后的授权书。'
FUTURE = '文件中注明的许可尚未生效。'
UNSUPPORTED = '请选择含 Readium LCP 许可的本地 EPUB。普通 EPUB 可从书架直接导入。'
INVALID = '无法识别这本书的授权文件，请重新选择提供方交付的完整 EPUB。'
KEY_TYPE = 'http://readium.org/2014/01/lcp#EncryptedContentKey'


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate license key')
        result[key] = value
    return result


def _metadata(book, name, limit):
    info = book.getinfo(name)
    if info.file_size > limit or info.compress_size > limit or info.flag_bits & 1:
        raise ValueError('invalid metadata member')
    return book.read(info)


def _bound(rights, key):
    if key not in rights:
        return None
    date = datetime.fromisoformat(rights[key].replace('Z', '+00:00'))
    if date.tzinfo is None:
        raise ValueError('timezone required')
    return date


def _license_window(data):
    license_doc = json.loads(data, object_pairs_hook=_unique)
    if not all(isinstance(value, str) and value for value in (
            license_doc['id'], license_doc['signature']['value'], license_doc['encryption']['profile'])):
        return INVALID
    rights = license_doc.get('rights', {})
    if not isinstance(rights, dict):
        return INVALID
    start, end = _bound(rights, 'start'), _bound(rights, 'end')
    now = datetime.now(timezone.utc)
    if start and end and start >= end:
        return INVALID
    if end and now >= end:
        return EXPIRED
    return FUTURE if start and now < start else ''


def preflight(path_or_fd):
    """Return a user-facing stop reason, or '' to offer the file to the reader."""
    try:
        # Android's SAF grant covers the open descriptor. Reopening its filesystem
        # path can lose access under scoped storage.
        source = (os.fdopen(os.dup(path_or_fd), 'rb') if isinstance(path_or_fd, int)
                  else open(path_or_fd, 'rb'))
        with source:
            if not stat.S_ISREG(os.fstat(source.fileno()).st_mode):
                return '请先把授权 EPUB 保存为本机文件，再从书架选择。'
            # Bound ZipFile's central-directory allocation before opening the archive.
            end = zipfile._EndRecData(source)
            if not end:
                source.seek(0)
                # A standalone license can explain an expiry but never launches a download.
                data = source.read((256 << 10) + 1)
                if len(data) > 256 << 10 or not data.lstrip().startswith(b'{'):
                    return INVALID
                return _license_window(data) or '这是单独的许可文件。请从提供方取得含该许可的完整本地 EPUB。'
            if end[zipfile._ECD_SIZE] > 8 << 20 or end[zipfile._ECD_ENTRIES_TOTAL] > 32768:
                return INVALID
            with zipfile.ZipFile(source) as book:
                names = book.namelist()
                if len(set(names)) != len(names):
                    return INVALID
                if ('mimetype' not in names or _metadata(book, 'mimetype', 64) != b'application/epub+zip'
                        or 'META-INF/encryption.xml' not in names):
                    return UNSUPPORTED
                root = etree.fromstring(_metadata(book, 'META-INF/encryption.xml', 2 << 20),
                                        parser=etree.XMLParser(no_network=True, load_dtd=False, resolve_entities=False))
                if not any(node.get('Type') == KEY_TYPE and node.get('URI') == 'license.lcpl#/encryption/content_key'
                           for node in root.iter('{http://www.w3.org/2000/09/xmldsig#}RetrievalMethod')):
                    return UNSUPPORTED
                if 'META-INF/license.lcpl' not in names:
                    return MISSING
                license_data = _metadata(book, 'META-INF/license.lcpl', 256 << 10)
        return _license_window(license_data)
    except (OSError, EOFError, ValueError, TypeError, KeyError, AttributeError, RecursionError,
            RuntimeError, zlib.error, zipfile.BadZipFile, etree.XMLSyntaxError):
        return INVALID
