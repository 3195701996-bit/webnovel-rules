"""Browse a reader's own Komga libraries through their account-bound connection."""
import sqlite3

from flask import Blueprint, g, jsonify, render_template, request

from engine import komga_client, komga_progress
from server import dav_files, state
from server.net_api import _is_loopback

bp = Blueprint("home_libraries", __name__)
bp.register_blueprint(dav_files.bp)
PAGE_SIZE = 24


@bp.after_request
def private(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@bp.errorhandler(komga_client.KomgaError)
def invalid(error):
    return jsonify(error=str(error)), error.status


@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
def unavailable(_error):
    return jsonify(error="无法读写家庭书库连接，请检查应用存储。"), 503


@bp.get("/home-libraries")
def home():
    return render_template("home_libraries.html")


@bp.get("/api/home-libraries/connections")
def saved():
    return jsonify(items=komga_client.connections(state.MANGA_STATE_DIR))


def _allow_connection_change():
    if not _is_loopback() and not g.get("authenticated_owner"):
        raise komga_client.KomgaError("请从本机或已登录的 Web 服务管理家庭书库连接。", 403)


@bp.post("/api/home-libraries/connections")
def connect():
    _allow_connection_change()
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise komga_client.KomgaError("请填写服务器地址、连接名称和 API 密钥。")
    client = komga_client.KomgaClient(body.get("base_url"), body.get("api_key"))
    return jsonify(item=client.connect(state.MANGA_STATE_DIR, body.get("name")))


@bp.delete("/api/home-libraries/connections/<connection>")
def remove(connection):
    _allow_connection_change()
    komga_client.forget(state.MANGA_STATE_DIR, connection)
    return jsonify(ok=True)


def _client(connection):
    return komga_client.KomgaClient.from_store(state.MANGA_STATE_DIR, connection)


@bp.get("/api/home-libraries/<connection>/libraries")
def libraries(connection):
    rows = _client(connection).get_json("libraries")
    if not isinstance(rows, list):
        raise komga_client.KomgaError("家庭书库返回的书库列表格式异常。", 502)
    items = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            raise komga_client.KomgaError("家庭书库返回了一条无法识别的书库记录。", 502)
        items.append({"id": komga_client.item_id(row.get("id")), "title": row["name"]})
    pending = komga_progress.pending_count(state.MANGA_STATE_DIR, connection)
    if pending:
        komga_progress.kick(state.MANGA_STATE_DIR, connection)
    return jsonify(items=items, pending_progress=pending)


@bp.post("/api/home-libraries/<connection>/sync-progress")
def sync_progress(connection):
    _client(connection)
    komga_progress.flush(state.MANGA_STATE_DIR, connection)
    return jsonify(pending_progress=komga_progress.pending_count(state.MANGA_STATE_DIR, connection))


def _requested_page():
    raw = request.args.get("page", "1")
    if not raw.isascii() or not raw.isdecimal() or len(raw) > 8 or int(raw) < 1:
        raise komga_client.KomgaError("页码无效。")
    return int(raw)


@bp.get("/api/home-libraries/<connection>/libraries/<library>/series")
def series(connection, library):
    library = komga_client.item_id(library)
    page = _requested_page()
    query = {"library_id": library, "page": page - 1, "size": PAGE_SIZE, "sort": "metadata.titleSort,asc"}
    term = request.args.get("q", "").strip()
    if len(term) > 256:
        raise komga_client.KomgaError("搜索词过长。")
    if term:
        query["search"] = term
    data = _client(connection).get_json("series", query)
    if not isinstance(data, dict) or not isinstance(data.get("content"), list) or type(data.get("totalPages")) != int:
        raise komga_client.KomgaError("家庭书库返回的系列目录格式异常。", 502)
    items = []
    for row in data["content"]:
        if not isinstance(row, dict) or row.get("libraryId") != library:
            raise komga_client.KomgaError("系列与当前书库不匹配，请刷新。", 502)
        ident = komga_client.item_id(row.get("id"))
        meta = row.get("metadata") or {}
        title = meta.get("title") if isinstance(meta, dict) else None
        items.append({"id": ident, "comic_id": connection + "~" + ident,
                      "title": title or row.get("name") or ident,
                      "books": row.get("booksCount")})
    return jsonify(items=items, page=page, pages=data["totalPages"])

@bp.get("/api/home-libraries/<connection>/series/<series_id>/progress")
def series_progress(connection, series_id):
    series_id = komga_client.item_id(series_id)
    page = _requested_page()
    data = _client(connection).get_json(f"series/{series_id}/books", {
        "read_status": ["IN_PROGRESS", "READ"], "page": page - 1,
        "size": PAGE_SIZE, "sort": "metadata.numberSort,asc"})
    if not isinstance(data, dict) or not isinstance(data.get("content"), list) or type(data.get("totalPages")) != int:
        raise komga_client.KomgaError("家庭书库返回的阅读进度格式异常。", 502)
    items = []
    for book in data["content"]:
        if not isinstance(book, dict) or book.get("seriesId") != series_id:
            raise komga_client.KomgaError("服务器进度所属的系列已变化，请刷新目录。", 409)
        ident = komga_client.item_id(book.get("id"))
        progress = book.get("readProgress")
        if not progress:
            continue
        media = book.get("media")
        total = media.get("pagesCount") if isinstance(media, dict) else None
        if not isinstance(progress, dict) or type(total) != int or total < 1:
            raise komga_client.KomgaError("服务器返回了无法定位的册内进度。", 502)
        completed = progress.get("completed") is True
        current = total if completed else progress.get("page")
        if type(current) != int or not 1 <= current <= total:
            raise komga_client.KomgaError("阅读页已移出服务器原册，请先核对目录。", 409)
        meta = book.get("metadata")
        title = meta.get("title") if isinstance(meta, dict) else None
        items.append({"book": ident, "title": title or book.get("name") or ident,
                      "page": current, "total": total, "completed": completed})
    return jsonify(items=items, page=page, pages=data["totalPages"],
                   pending_progress=komga_progress.pending_count(state.MANGA_STATE_DIR, connection))
