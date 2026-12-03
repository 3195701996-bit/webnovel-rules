"""User-confirmed display metadata lives separately from crawler-owned catalogs."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import json
import os
import re

from .app_utils import atomic_write, text_write_lock
from .epub_assets import ASSET_NAME

FILENAME = '_metadata.json'


@contextmanager
def edition_write_lock(path):
    # Use the same edition lock in the single-book and batch writers, including
    # when the two windows are handled by different service processes.
    from .txt_catalog import catalog_change
    with catalog_change(Path(path).parent), text_write_lock(path):
        yield


def valid_bulk_receipts(receipts):
    # Only ownership is stored alongside the edition. Values stay in the library batch log.
    return isinstance(receipts, dict) and all(
        isinstance(batch, str) and re.fullmatch(r"[0-9a-f]{32}", batch)
        and isinstance(fields, list) and 0 < len(fields) <= 3
        and all(isinstance(f, str) and f in ("author", "series", "description") for f in fields)
        and len(fields) == len(set(fields))
        for batch, fields in receipts.items()
    )


def _valid_record(saved, book_url):
    if not isinstance(saved, dict):
        return False
    manual = saved.get('metadata')
    external = saved.get('catalog_fields', {})
    limits = {'name': 300, 'author': 300, 'intro': 8000, 'series': 300, 'epub_cover': 70}
    return (type(saved.get('version')) is int and saved['version'] == 1 and bool(book_url)
            and saved.get('book_url') == book_url and isinstance(manual, dict)
            and valid_bulk_receipts(saved.get('bulk_receipts', {}))
            and isinstance(external, dict) and not set(manual) - {'name', 'author'}
            and not set(external) - limits.keys()
            and all(isinstance(v, str) and len(v) <= 300 for v in manual.values())
            and (bool(manual.get('name', '').strip()) or (not manual and bool(external or saved.get('bulk_receipts'))))
            and all(isinstance(v, str) and v.strip() and len(v) <= limits[k] for k, v in external.items())
            and ('epub_cover' not in external or bool(ASSET_NAME.fullmatch(external['epub_cover']))))


def overlay_metadata(state_path, state, *, include_catalog=True):
    if not isinstance(state, dict) or not isinstance(state.get('book'), dict):
        return state
    try:
        with open(os.path.join(os.path.dirname(state_path), FILENAME), encoding='utf-8') as stream:
            saved = json.load(stream)
        if not _valid_record(saved, state['book'].get('book_url')):
            return state
        fields = saved.get('metadata')
        if not isinstance(fields, dict):
            return state
        fields = {key: value for key, value in fields.items()
                  if key in ('name', 'author') and isinstance(value, str) and value.strip()}
        if include_catalog:
            fields.update(saved.get('catalog_fields', {}))
        return dict(state, book=dict(state['book'], **fields))
    except (OSError, ValueError, TypeError, AttributeError):
        return state


def metadata_snapshot(state_path):
    with open(state_path, 'rb') as stream:
        raw = stream.read()
    state = json.loads(raw)
    if not isinstance(state, dict) or not isinstance(state.get('book'), dict):
        raise ValueError('书籍元数据格式异常')
    sidecar = os.path.join(os.path.dirname(state_path), FILENAME)
    try:
        with open(sidecar, 'rb') as stream:
            extra = stream.read()
    except FileNotFoundError:
        extra = None
    if extra is not None:
        saved = json.loads(extra)
        if not _valid_record(saved, state['book'].get('book_url')):
            raise ValueError('已有元数据记录异常，已保留原件')
    revision = hashlib.sha256(raw + b'\x00metadata\x00' + (extra or b'')).hexdigest()
    return overlay_metadata(state_path, state), revision


def save_metadata(state_path, revision, fields):
    if (not isinstance(fields, dict) or not fields or set(fields) - {'name', 'author'}
            or any(not isinstance(value, str) or not value.strip() or len(value) > 300
                   for value in fields.values())):
        raise ValueError('只允许非空书名和作者，每项最多300字符')
    fields = {key: ' '.join(value.split()) for key, value in fields.items()}
    if any(value.lower().startswith(('http://', 'https://')) for value in fields.values()):
        raise ValueError('网址不能作为修复后的书名或作者')
    with edition_write_lock(state_path):
        state, current = metadata_snapshot(state_path)
        if revision != current:
            raise RuntimeError('本地信息已变化，请重新预览')
        info = state.get('book') if isinstance(state, dict) else None
        if not isinstance(info, dict) or not isinstance(info.get('book_url'), str):
            raise ValueError('书籍元数据格式异常')
        sidecar = os.path.join(os.path.dirname(state_path), FILENAME)
        if os.path.islink(sidecar):
            raise ValueError('元数据记录不能是符号链接')
        # Preserve previously confirmed fields, even if this preview changes only one.
        with open(state_path, encoding='utf-8') as stream:
            original = overlay_metadata(state_path, json.load(stream), include_catalog=False)['book']
        merged = {key: original.get(key, '') for key in ('name', 'author')}
        merged.update(fields)
        # A later source repair supersedes external values only for the fields it confirms.
        saved = {'version': 1, 'book_url': info['book_url'], 'metadata': merged}
        if os.path.isfile(sidecar):
            with open(sidecar, encoding='utf-8') as stream:
                previous = json.load(stream)
                external = previous.get('catalog_fields', {})
            if previous.get('bulk_receipts'):
                saved['bulk_receipts'] = previous['bulk_receipts']
            remaining = {k: v for k, v in external.items() if k not in fields}
            if remaining:
                saved['catalog_fields'] = remaining
        atomic_write(sidecar, saved)
        return merged
