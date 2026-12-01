"""Local management of non-executable manga source declarations."""

from flask import Blueprint, jsonify, render_template, request
from engine.manga import source_packages as packages

bp = Blueprint("manga_source_packages", __name__)


@bp.errorhandler(packages.PackageError)
def package_error(exc):
    return jsonify(ok=False, code=exc.code, error=str(exc)), exc.status


@bp.get("/manga-source-packages")
def page():
    return render_template("manga_source_packages.html")


@bp.get("/api/manga-source-packages")
def installed():
    return jsonify(
        ok=True, items=[packages.describe(row) for row in packages.listing()]
    )


def change(action, source=None):
    from server.state import _manga_dl

    if not request.is_json:
        raise packages.PackageError("invalid_json", "请选择 JSON 声明文件", 400)
    raw = request.stream.read(packages.MAX_PACKAGE + 8193)
    if len(raw) > packages.MAX_PACKAGE + 8192:
        raise packages.PackageError("too_large", "声明包超过大小限制", 413)
    body = packages.parse(raw)
    data, status = _manga_dl.change_source_package(action, body, source)
    return jsonify(data), status


@bp.post("/api/manga-source-packages/preview")
def preview():
    return change("preview")


@bp.post("/api/manga-source-packages/install")
def install():
    return change("install")


@bp.post("/api/manga-source-packages/<source>/state")
def state(source):
    return change("state", source)
