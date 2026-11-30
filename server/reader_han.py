"""Serve the installed OpenCC dictionaries without sending chapter text to a converter."""
from functools import lru_cache
from gzip import compress
from hashlib import sha256
from engine import han_display

from flask import Blueprint, Response, abort, jsonify, request


bp = Blueprint("reader_han", __name__)


@lru_cache(maxsize=4)
def _table(mode, gzip):
    data = han_display.table_bytes(mode)
    if gzip:
        data = compress(data, compresslevel=5, mtime=0)
    return data, sha256(data).hexdigest()


@bp.get("/api/reader/han/<mode>.tsv")
def dictionary(mode):
    if mode not in han_display.PREFIX:
        abort(404)
    gzip = request.accept_encodings["gzip"] > 0
    try:
        data, digest = _table(mode, gzip)
    except (ImportError, OSError):
        return jsonify(error="本机字形词典暂时不可用，可重试或阅读原文。"), 503
    response = Response(data, content_type="text/tab-separated-values; charset=utf-8")
    response.vary.add("Accept-Encoding")
    if gzip:
        response.headers["Content-Encoding"] = "gzip"
    response.cache_control.private = True
    response.cache_control.max_age = 86400
    response.set_etag(digest)
    return response.make_conditional(request)
