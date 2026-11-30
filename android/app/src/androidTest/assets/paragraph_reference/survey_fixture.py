"""Test-library setup shared by desktop pytest and the APK's embedded interpreter."""
import json
import shutil
import socket
from contextlib import ExitStack, contextmanager
from functools import wraps
from pathlib import Path
from unittest.mock import patch

from flask import has_request_context, request
from requests import Session

from engine.app_utils import cache_key_of
from server import novel_api


@contextmanager
def _no_source_network(book_key):
    """Deny HTTP, DNS and socket dials from this book's Flask handlers.

    The gateway's real inbound loopback connection and unrelated workers keep running.
    Record attempts even if a source adapter catches the exception and serves a cache.
    """
    attempts = []
    transports = [(Session, "send"), (socket, "getaddrinfo"), (socket.socket, "connect"),
                  (socket.socket, "connect_ex"), (socket.socket, "sendto")]
    try:
        from curl_cffi.requests import Session as CurlSession
    except ImportError:  # Android ships the requests transport.
        pass
    else:
        transports.append((CurlSession, "request"))

    def guarded(original):
        @wraps(original)
        def call(*args, **kwargs):
            if has_request_context() and (request.view_args or {}).get("book_key") == book_key:
                attempts.append((request.path, original.__name__))
                raise AssertionError(f"Unexpected source network operation: {attempts[-1]}")
            return original(*args, **kwargs)
        return call

    with ExitStack() as restore:
        for owner, name in transports:
            original = getattr(owner, name)
            restore.enter_context(patch.object(owner, name, guarded(original)))
        yield
        assert not attempts, attempts


def _bookmark_snapshot():
    path = Path(novel_api.DATA_DIR, "novel_bookmarks.json")
    if path.exists():
        stat = path.stat()
        return stat.st_ino, stat.st_mtime_ns, path.read_bytes()
    return None


@contextmanager
def mounted_survey(fixture_json):
    survey = json.loads(fixture_json)
    key = survey["bookKey"]
    directory = Path(novel_api.BOOKS_DIR, key)
    directory.mkdir(parents=True)  # Exclusive ownership. Never replace an existing book.
    state_path = directory / "_state.json"
    try:
        state = survey["state"]
        chapter, = state["chapters"]
        cache = directory / (cache_key_of(chapter["url"]) + ".cache")
        cache.write_text(survey["content"], encoding="utf-8")
        state["completed"] = [chapter["url"]]
        state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        novel_api.invalidate_book_state(str(state_path))
        before = _bookmark_snapshot()
        with _no_source_network(key):
            yield
        assert _bookmark_snapshot() == before, "Reference operation wrote novel_bookmarks.json"
    finally:
        shutil.rmtree(directory)
        novel_api.invalidate_book_state(str(state_path))
