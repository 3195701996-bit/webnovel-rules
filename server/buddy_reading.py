"""Local file exchange of edition-specific reading notes."""

from contextlib import contextmanager
import json
import sqlite3

from flask import Blueprint, Response, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge
from engine import buddy_notes as notes, novel_recap
from engine.novel_locations import LocationError
from engine.txt_catalog import catalog_change, CatalogConflict
from server.private_reading import requested as private_request
from server.novel_recap import _open, _catalog

bp = Blueprint("buddy_reading", __name__)
MAX_BODY = 512 << 10


@bp.errorhandler(LocationError)
def invalid(exc):
    return jsonify(ok=False, error=str(exc)), exc.status


@bp.errorhandler(CatalogConflict)
def changed(_exc):
    return jsonify(ok=False, error="本书目录已变化，请重新打开共读"), 409


@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
def storage_error(_exc):
    return jsonify(ok=False, error="无法读取或保存本机共读记录，请检查存储后重试"), 503


@bp.before_request
def check_private():
    if private_request():
        raise LocationError("当前为无痕阅读，请退出后查看共读留言", 409)


@bp.errorhandler(RequestEntityTooLarge)
def oversized(_exc):
    return jsonify(ok=False, error="共读文件超过 512 KiB，请分批导出"), 413


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    return response


def _body():
    request.max_content_length = MAX_BODY
    try:
        data = request.get_json(silent=True)
    except RecursionError:
        raise LocationError("共读文件结构无效") from None
    if not isinstance(data, dict):
        raise LocationError("请选择有效的共读 JSON 文件或留言")
    return data


@contextmanager
def _gate(key):
    directory = _open(key)
    with catalog_change(directory), novel_recap._database(directory) as reads:
        yield notes.ReadingGate(directory, _catalog(directory), reads)


@bp.get("/api/books/<key>/buddy-notes")
def listing(key):
    page = request.args.get("position_page", "1")
    if not page.isascii() or not page.isdecimal() or len(page) > 6:
        raise LocationError("共读位置页码无效")
    with _gate(key) as gate:
        return jsonify(ok=True, **notes.listing(gate, request.args.get("chapter_url", ""), int(page)))


@bp.post("/api/books/<key>/buddy-notes")
def create(key):
    data = _body()
    with _gate(key) as gate:
        return jsonify(ok=True, id=notes.create(gate, data))


@bp.post("/api/books/<key>/buddy-notes/export")
def export(key):
    data = _body()
    with _gate(key) as gate:
        contents = json.dumps(notes.export(gate, data), ensure_ascii=False, separators=(",", ":")).encode()
    if len(contents) > MAX_BODY:
        raise LocationError("所选留言合计超过 512 KiB，请分批导出", 413)
    return Response(
        contents,
        mimetype="application/json",
        headers={"Content-Disposition": 'attachment; filename="buddy-notes.json"'},
    )


@bp.post("/api/books/<key>/buddy-notes/preview")
@bp.post("/api/books/<key>/buddy-notes/import")
def receive(key):
    data = _body()
    with _gate(key) as gate:
        return jsonify(ok=True, **notes.receive(gate, data, request.path.endswith("/import")))


@bp.delete("/api/books/<key>/buddy-notes/<ident>")
def remove(key, ident):
    with _gate(key) as gate:
        notes.remove(gate, request.args.get("edition"), ident)
    return jsonify(ok=True)
