"""Personal scan books. Images are fetched only from a previously parsed canvas."""
from io import BytesIO

from flask import Blueprint, jsonify, render_template, request, send_file
import requests

from engine import iiif, opds
from engine.urlsec import DNSResolveUnavailable, PinUnavailable
from server import state

bp = Blueprint("iiif", __name__)


def library():
    return iiif.Library(state.DATA_DIR, state.MANGA_DOWNLOADS_DIR)


@bp.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 400


@bp.errorhandler(FileNotFoundError)
def missing(_):
    return jsonify(error="本机未找到扫描册或已保存的大图"), 404


@bp.errorhandler(OSError)
def storage_error(_):
    return jsonify(error="无法读写本机扫描册，请检查存储空间后重试"), 503


@bp.errorhandler(opds.CatalogUnavailable)
@bp.errorhandler(requests.RequestException)
@bp.errorhandler(DNSResolveUnavailable)
@bp.errorhandler(PinUnavailable)
def unavailable(_):
    return jsonify(error="来源资源暂不可用，可重试或查看本机已保存的页"), 502


@bp.get("/iiif")
def reader():
    return render_template("iiif.html")


@bp.get("/api/iiif/books")
def books():
    return jsonify(books=library().list_books())


@bp.post("/api/iiif/open")
def open_book():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError("请输入扫描册清单地址")
    return jsonify(key=library().open(body.get("url")))


@bp.get("/api/iiif/books/<key>")
def book(key):
    return jsonify(library().describe(key))


@bp.put("/api/iiif/books/<key>/position")
def position(key):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        raise ValueError("需要画布标识")
    library().position(key, body.get("canvas"))
    return jsonify(ok=True)


def canvas(lib, key, page):
    p = lib.page(key, page)
    if p is None:
        raise FileNotFoundError
    return p


@bp.post("/api/iiif/books/<key>/pages/<page>/save")
def save(key, page):
    lib = library()
    lib.save(key, canvas(lib, key, page))
    return jsonify(saved=True)


@bp.get("/api/iiif/books/<key>/pages/<page>/<kind>")
def image(key, page, kind):
    lib = library()
    p = canvas(lib, key, page)
    path = lib.file(key, p)
    if kind in ("local", "full") and (receipt := lib.receipt(path)):
        result = send_file(path, mimetype=receipt["mime"])
    elif kind in ("full", "thumbnail"):
        data, mime = lib.image(p, thumb=kind == "thumbnail")
        result = send_file(BytesIO(data), mimetype=mime)
    else:
        raise FileNotFoundError
    result.cache_control.no_store = True
    return result
