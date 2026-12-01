"""Authenticated local dictionary management and plain-text lookup."""

import re
import sqlite3

from flask import Blueprint, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from engine import offline_dictionaries as dictionaries
from engine.stardict import DictionaryError, UPLOAD_LIMIT
from server import state

bp = Blueprint("offline_dictionaries", __name__)


@bp.errorhandler(DictionaryError)
def invalid(exc):
    return jsonify(ok=False, error=str(exc)), exc.status


@bp.errorhandler(RequestEntityTooLarge)
def oversized(_exc):
    return jsonify(ok=False, error="词典上传过大"), 413


@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
def unavailable(_exc):
    return jsonify(ok=False, error="本机词典存储暂不可用，请检查空间并重试"), 503


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    response.cache_control.private = True
    return response


def offset():
    value = request.args.get("offset", "0")
    if not re.fullmatch("[0-9]{1,10}", value):
        raise DictionaryError("词条起始位置无效")
    return int(value)


@bp.get("/api/offline-dictionaries")
def listing():
    with dictionaries.database(state.DATA_DIR) as db:
        rows = db.execute("SELECT * FROM dictionaries ORDER BY name,id")
        return jsonify(ok=True, dictionaries=[dict(row) for row in rows])


@bp.post("/api/offline-dictionaries/import")
def install():
    request.max_content_length = UPLOAD_LIMIT
    request.max_form_parts = 4
    if request.mimetype != "multipart/form-data" or set(request.files) != {"files"} or request.form:
        raise DictionaryError("请选择一套 StarDict 文件")
    info, created = dictionaries.install(
        state.DATA_DIR, ((f.filename, f.stream) for f in request.files.getlist("files"))
    )
    return jsonify(ok=True, created=created, dictionary=info), 201 if created else 200


@bp.delete("/api/offline-dictionaries/<ident>")
def remove(ident):
    with dictionaries.database(state.DATA_DIR, True) as db:
        removed = db.execute(
            "DELETE FROM dictionaries WHERE id=?", (dictionaries.valid_id(ident),)
        ).rowcount
    return jsonify(ok=True, removed=bool(removed))


@bp.get("/api/offline-dictionaries/lookup")
def lookup():
    with dictionaries.database(state.DATA_DIR) as db:
        return jsonify(
            ok=True,
            **dictionaries.lookup(db, request.args.get("q", ""), request.args.get("id"), offset()),
        )


@bp.get("/api/offline-dictionaries/<ident>/entries")
def entries(ident):
    with dictionaries.database(state.DATA_DIR) as db:
        return jsonify(ok=True, **dictionaries.export_page(db, ident, offset()))
