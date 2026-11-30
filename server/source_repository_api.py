"""Manage user-selected, locally cached source repositories."""
from flask import Blueprint, jsonify, render_template, request
import requests

from engine import opds, source_repository as repository
from engine.urlsec import DNSResolveUnavailable, PinUnavailable

bp = Blueprint("source_repositories", __name__)


@bp.get("/sources/repositories")
def page():
    return render_template("source_repositories.html")


@bp.get("/api/sources/repositories")
def listing():
    return jsonify(saved=repository.snapshots(), presets=repository.PRESETS)


def _require_object(data):
    if not isinstance(data, dict):
        raise ValueError("请提供仓库信息")


@bp.route("/api/sources/repositories", methods=["POST"])
def refresh():
    data = request.get_json(silent=True)
    _require_object(data)
    return jsonify(repository.refresh(data.get("url")))


@bp.get("/api/sources/repositories/<key>")
def show(key):
    return jsonify(repository.describe(key))


@bp.delete("/api/sources/repositories/<key>")
def remove(key):
    repository.forget(key)
    return jsonify(ok=True)


@bp.route("/api/sources/repositories/<key>/action", methods=["POST"])
def action(key):
    data = request.get_json(silent=True)
    _require_object(data)
    return jsonify(repository.act(key, data.get("generation"), data.get("index"),
                                  data.get("expected"), data.get("action")))


@bp.route("/api/sources/<uid>/rollback", methods=["POST"])
def rollback(uid):
    from engine.source_versions import rollback_uid
    data = request.get_json(silent=True)
    _require_object(data)
    rollback_uid(uid, data.get("revision"))
    return jsonify(ok=True, message="已撤回本次更新")


@bp.errorhandler(ValueError)
def invalid(error):
    return jsonify(error=str(error)), 409 if isinstance(error, repository.Conflict) else 400


@bp.errorhandler(FileNotFoundError)
def missing(error):
    return jsonify(error="仓库不存在，请重新订阅"), 404


@bp.errorhandler(opds.CatalogUnavailable)
@bp.errorhandler(requests.RequestException)
@bp.errorhandler(DNSResolveUnavailable)
@bp.errorhandler(PinUnavailable)
def unavailable(error):
    return jsonify(error="读取仓库失败，可打开上次保存的清单"), 502
