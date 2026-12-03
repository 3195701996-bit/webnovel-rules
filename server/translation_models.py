"""Install pinned public language packs. No endpoint accepts reader text."""
from functools import cache, lru_cache
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from flask import Blueprint, abort, g, jsonify, make_response, render_template, send_file
import requests

from engine import config
from server import state
from server.net_api import _is_loopback

bp = Blueprint("translation_models", __name__)
CDN = "https://firefox-settings-attachments.cdn.mozilla.net/"


@cache
def manifest():
    return json.loads((Path(config.HUB_DIR) / "engine" / "translation_models.json").read_text("utf-8"))


def local_file(asset):
    return Path(state.DATA_DIR) / "translation-models" / asset["hash"]


@lru_cache(maxsize=32)
def file_digest(path, fingerprint):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(256 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ready(asset):
    path = local_file(asset)
    try:
        st = path.stat()
        return st.st_size == asset["size"] and file_digest(path, (st.st_ino, st.st_ctime_ns)) == asset["hash"]
    except FileNotFoundError:
        return False


def install_asset(asset):
    if ready(asset):
        return
    destination = local_file(asset)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as out:
        pending = Path(out.name)
    try:
        with requests.get(CDN + asset["location"], stream=True, timeout=(10, 45), allow_redirects=False) as res:
            if res.status_code != 200:
                raise ValueError("下载服务未返回语言包")
            digest = hashlib.sha256()
            with pending.open("wb") as out:
                for chunk in res.iter_content(256 * 1024):
                    if out.tell() + len(chunk) > asset["size"]:
                        raise ValueError("语言包超过预期长度")
                    digest.update(chunk)
                    out.write(chunk)
            if pending.stat().st_size != asset["size"] or digest.hexdigest() != asset["hash"]:
                raise ValueError("语言包校验失败")
        pending.replace(destination)
    finally:
        pending.unlink(missing_ok=True)


@bp.get("/api/translation-models")
def inventory():
    return jsonify({pair: {"ready": all(map(ready, assets.values())),
                           "bytes": sum(a["size"] for a in assets.values()),
                           "parts": list(assets)}
                    for pair, assets in manifest().items()})


@bp.post("/api/translation-models/<pair>/install")
def install(pair):
    if not (_is_loopback() or g.get("authenticated_owner")):
        return jsonify(error="请在运行书库的设备上安装语言包"), 403
    assets = manifest().get(pair)
    if assets is None:
        abort(404)
    try:
        for asset in assets.values():
            install_asset(asset)
    except (OSError, requests.RequestException, ValueError):
        return jsonify(error="语言包下载或校验失败，请检查网络和存储后重试"), 503
    return jsonify(ok=True)


@bp.get("/api/translation-models/<pair>/<part>")
def asset(pair, part):
    item = manifest().get(pair, {}).get(part)
    if not item or not ready(item):
        abort(404)
    return send_file(local_file(item), mimetype="application/octet-stream", conditional=True,
                     etag=item["hash"])


@bp.get("/paragraph-translation")
def reader():
    response = make_response(render_template("paragraph_translation.html"))
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; worker-src 'self'; "
        "connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
    )
    response.headers["Referrer-Policy"] = "no-referrer"
    return response
