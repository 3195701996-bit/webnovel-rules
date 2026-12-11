"""Browse public OPDS catalogs and import a single selected publication."""
import re
import sqlite3
from urllib.parse import urlsplit

from flask import Blueprint, g, jsonify, render_template, request
import requests

from engine import opds, opds_connections
from engine.local_books import import_local_novel
from engine.opds_epub_audience import require_available_epub
from engine.urlsec import DNSResolveUnavailable, PinUnavailable
from server import manga_api, novel_api, state
from server.net_api import _is_loopback

bp = Blueprint("opds", __name__)


def _owner():
    if not (_is_loopback() or g.get("authenticated_owner")):
        raise opds_connections.ConnectionError("请从本机或登录后的站点管理私人书目", 403)


@bp.after_request
def private_response(response):
    response.cache_control.no_store = True
    return response


@bp.errorhandler(opds_connections.ConnectionError)
def private_error(error):
    return jsonify(error=str(error)), error.status


@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
def storage_error(_error):
    return jsonify(error="无法读写书目连接或本地书库，请检查应用存储"), 503


@bp.get("/api/opds/connections")
def private_connections():
    _owner()
    return jsonify(items=opds_connections.connections(state.DATA_DIR))


@bp.post("/api/opds/connections")
def save_private_connection():
    _owner()
    return jsonify(item=opds_connections.save(state.DATA_DIR, request.get_json(silent=True)))


@bp.delete("/api/opds/connections/<connection>")
def remove_private_connection(connection):
    _owner()
    raw = request.get_json(silent=True)
    if raw is None:
        value = request.args.get("revision", "")
        revision = int(value) if value.isascii() and value.isdecimal() and len(value) < 12 else None
    else:
        _require_object(raw)
        revision = raw.get("revision")
    opds_connections.forget(state.DATA_DIR, connection, revision)
    return jsonify(ok=True)


def _client(raw):
    if "connection" not in raw:
        return None
    _owner()
    return opds_connections.get(state.DATA_DIR, raw.get("connection"), raw.get("revision"))


@bp.get("/opds")
def page():
    return render_template("opds.html")


@bp.get("/api/opds/catalogs")
def catalogs():
    return jsonify(catalogs=opds.CATALOGS)


@bp.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 400


@bp.errorhandler(opds.CatalogUnavailable)
def unavailable(error):
    return jsonify(error=str(error)), 502


@bp.errorhandler(requests.RequestException)
@bp.errorhandler(PinUnavailable)
@bp.errorhandler(DNSResolveUnavailable)
def disconnected(error):
    return jsonify(error="连接书目服务失败，请检查网络后重试"), 502


def _require_object(raw):
    if not isinstance(raw, dict):
        raise ValueError("请提供书目地址")


@bp.route("/api/opds/browse", methods=["POST"])
def browse():
    raw = request.get_json(silent=True)
    _require_object(raw)
    client = _client(raw)
    if raw.get("query") and (not isinstance(raw["query"], str) or len(raw["query"]) > 500):
        raise ValueError("搜索词过长或无效")
    if client:
        return jsonify(client.browse(raw.get("url"), raw.get("query", "")))
    url = opds.address("", raw.get("url"))
    if raw.get("query"):
        term = raw["query"]
        if not isinstance(term, str) or len(term) > 500:
            raise ValueError("搜索词过长或无效")
        url = opds.search_catalog(url, term)
    with opds.resource(url, 5 << 20, 30) as (final, _, body):
        return jsonify(opds.read_feed(body.read(), final))


@bp.post("/api/opds/stream")
def open_stream():
    from server.iiif_api import library
    body = request.get_json(silent=True)
    _require_object(body)
    if _client(body):
        raise ValueError("私人书目请先取回 EPUB、TXT 或 CBZ 文件，再从书架离线阅读")
    key = library().open_stream(url=body.get("url"), mime=body.get("mime"), count=body.get("count"),
                                title=body.get("title"), last_read=body.get("last_read"))
    return jsonify(key=key)


@bp.route("/api/opds/import", methods=["POST"])
def acquire():
    raw = request.get_json(silent=True)
    _require_object(raw)
    fmt = raw.get("format")
    if fmt not in ("txt", "epub", "cbz"):
        raise ValueError("当前可导入 EPUB、TXT 和 CBZ")
    title = raw.get("title")
    title = re.sub(r'[/\\\x00-\x1f]', "_", title)[:120] if isinstance(title, str) else ""
    name = (title.strip() or "书目作品") + "." + fmt
    client = _client(raw)
    url = client.require(raw.get("url")) if client else opds.address("", raw.get("url"))
    if not url:
        raise ValueError("书目和文件需要有效的公网 HTTP 或 HTTPS 地址")
    tag_source = "opds:" + urlsplit(url).hostname
    opds.require_available_acquisition(url)
    with (client.resource if client else opds.resource)(url, 256 << 20, 120) as (_, media, body):
        prefix = body.read(512).lstrip().lower()
        body.seek(0)
        if media in ("text/html", "application/xhtml+xml") or prefix.startswith((b"<!doctype html", b"<html")):
            raise ValueError("来源返回了网页，请重新选择可下载的文件")
        if fmt == "cbz":
            from engine.manga.local_cbz import require_available_catalog_cbz
            require_available_catalog_cbz(body)
            return manga_api.import_cbz_stream(name, body, tag_source=tag_source)
        try:
            if fmt == "epub":
                require_available_epub(body)
            result = import_local_novel(novel_api.BOOKS_DIR, name, body, tag_source=tag_source)
        except OSError:
            return jsonify(error="写入书库失败，请检查剩余空间后重试"), 503
    return jsonify(ok=True, **result), 201 if result["created"] else 200
