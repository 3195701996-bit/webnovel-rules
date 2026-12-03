"""Install pinned public language packs. No endpoint accepts reader text."""
from flask import Blueprint, abort, g, jsonify, make_response, render_template, send_file
import requests

from engine import translation_packs as packs
from server import state
from server.net_api import _is_loopback

bp = Blueprint("translation_models", __name__)
# Existing readers and verification tools import the published pack manifest here.
manifest = packs.manifest


@bp.get("/api/translation-models")
def inventory():
    return jsonify(packs.inventory(state.DATA_DIR))


@bp.post("/api/translation-models/<pair>/install")
def install(pair):
    if not (_is_loopback() or g.get("authenticated_owner")):
        return jsonify(error="请在运行书库的设备上安装语言包"), 403
    if pair not in packs.manifest():
        abort(404)
    try:
        packs.install(state.DATA_DIR, pair)
    except (OSError, requests.RequestException, ValueError):
        return jsonify(error="语言包下载或校验失败，请检查网络和存储后重试"), 503
    return jsonify(ok=True)


@bp.get("/api/translation-models/<pair>/<part>")
def asset(pair, part):
    path = packs.verified_path(state.DATA_DIR, pair, part)
    if not path:
        abort(404)
    return send_file(path, mimetype="application/octet-stream", conditional=True,
                     etag=packs.manifest()[pair][part]["hash"])


@bp.get("/paragraph-translation")
def reader():
    response = make_response(render_template("paragraph_translation.html"))
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; "
        "connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
