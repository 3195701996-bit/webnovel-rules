"""Small local receipts shared by the cover writer, file check and offline reader."""

from collections import OrderedDict
import hashlib
import json
from pathlib import Path
import threading
import uuid

from engine.app_utils import atomic_write
from server import state


def key(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()


def area(name):
    root = Path(state.MANGA_STATE_DIR).resolve() / "file-health"
    directory = root / name
    if root.is_symlink() or directory.is_symlink():
        raise ValueError("检查记录目录包含链接")
    return directory


_cover_lock = threading.Lock()
_fallback = OrderedDict()


def cover_result(source, cid, extension):
    # If the state disk also fills up, keep recent write failures available in
    # this process. A successful write clears a previous failure for this work.
    try:
        path = area("cover-errors") / key(state.manga_identity_source(source), cid)
        with _cover_lock:
            try:
                if extension:
                    atomic_write(str(path), {"extension": extension, "revision": uuid.uuid4().hex})
                else:
                    path.unlink(missing_ok=True)
            except OSError:
                _fallback[path] = (extension, uuid.uuid4().hex)
                _fallback.move_to_end(path)
                if len(_fallback) > 256:
                    _fallback.popitem(last=False)
            else:
                _fallback.pop(path, None)
    except ValueError:
        pass


def cover_failure(source, cid):
    path = area("cover-errors") / key(state.manga_identity_source(source), cid)
    with _cover_lock:
        if path in _fallback:
            return _fallback[path]
        if path.is_symlink():
            raise ValueError("封面写入记录包含链接")
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None, None
        return data["extension"], data["revision"]


def _version_file(source, cid, chapter):
    return area("reader-versions") / key(state.manga_identity_source(source), cid, chapter)


def mark_repaired(source, cid, chapter, job):
    atomic_write(str(_version_file(source, cid, chapter)), job)


def reader_version(source, cid, chapter):
    try:
        path = _version_file(source, cid, chapter)
        if path.is_symlink():
            return ""
        token = json.loads(path.read_text(encoding="utf-8"))
        return uuid.UUID(hex=token).hex
    except (OSError, ValueError, TypeError, AttributeError):
        return ""
