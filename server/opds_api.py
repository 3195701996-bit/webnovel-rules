"""Browse public OPDS catalogs and import a single selected publication."""
import re
from urllib.parse import urlsplit

from flask import Blueprint, jsonify, render_template, request
import requests

from engine import opds
from engine.local_books import import_local_novel
from engine.opds_epub_audience import require_available_epub
from engine.urlsec import DNSResolveUnavailable, PinUnavailable
from server import manga_api, novel_api

bp = Blueprint("opds", __name__)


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
    url = opds.address("", raw.get("url"))
    if not url:
        raise ValueError("书目和文件需要有效的公网 HTTP 或 HTTPS 地址")
    tag_source = "opds:" + urlsplit(url).hostname
    opds.require_available_acquisition(url)
    with opds.resource(url, 256 << 20, 120) as (_, media, body):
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
