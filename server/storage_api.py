# -*- coding: utf-8 -*-
"""存储管理接口（路线 §7 P1-2）。

  GET  /api/storage        占用明细（分类 + 逐书/逐作品/逐源）
  POST /api/storage/clear  选择性清理（必须显式给出 scope，不做隐式"清空所有"）

为什么单独一个蓝图：存储清点是**读多写少、与爬取无关**的能力，
放在 novel_api/manga_api 里会让那两个模块继续膨胀；这里只依赖 server.storage。
"""
import os

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, url_for

from engine import config

from server import background_operations, storage

bp = Blueprint("storage", __name__)


@bp.get("/api/background-operations")
def background_status():
    return background_operations.listing()


def _desktop_storage_owner():
    from server.net_api import _is_loopback
    return _is_loopback() or getattr(g, "authenticated_owner", False)


@bp.route("/settings/manga-cache", methods=["GET", "POST"])
def manga_cache_settings():
    if config.IS_MOBILE:
        abort(404)
    if not _desktop_storage_owner():
        abort(403)
    from engine.desktop_manga_cache import locations
    registry = locations(os.path.abspath(config.DATA_DIR))
    error = None
    if request.method == "POST":
        try:
            if request.form.get("action") == "cancel":
                registry.cancel(request.form.get("token"))
            elif request.form.get("mode") in ("copy", "switch"):
                if request.form.get("current") != registry.bound:
                    raise ValueError("当前缓存位置已变化，请刷新页面")
                registry.schedule(request.form.get("location"), request.form["mode"] == "copy")
            else:
                raise ValueError("请选择切换方式")
        except (ValueError, OSError) as exc:
            error = str(exc)
        else:
            return redirect(url_for("storage.manga_cache_settings"), code=303)
    status = registry.status()
    response = render_template("manga_cache_settings.html", status=status, error=error)
    return response, 400 if error else 200, {"Cache-Control": "no-store"}


@bp.route("/api/storage")
def api_storage_usage():
    return jsonify(storage.usage())


@bp.route("/api/backup/scope")
def api_backup_scope():
    """备份范围报告（"完整备份范围明确"）：包含什么、明确不含什么，各自带真实体积"""
    return jsonify(storage.backup_scope())


@bp.route("/api/storage/clear", methods=["POST"])
def api_storage_clear():
    data = request.get_json(silent=True) or {}
    if not isinstance(data, dict):
        return jsonify(ok=False, error="请选择要清理的项目"), 400
    if data.get("scope") == "manga_cache" and not config.IS_MOBILE:
        from engine.desktop_manga_cache import DEFAULT, locations
        registry = locations(os.path.abspath(config.DATA_DIR))
        if registry.bound != DEFAULT:
            if not _desktop_storage_owner():
                abort(403)
            if not registry.available(registry.read(), registry.bound):
                return jsonify(ok=False, error="缓存盘不可用，请重新接入后重启服务"), 409
    res = storage.clear(data)
    # 参数问题 → 400（客户端要能区分"没删成"与"删了 0 字节"）
    return jsonify(res), (200 if res.get("ok") else 400)


@bp.post("/api/storage/retention/preview")
def cache_retention_preview():
    from server.cache_retention import handle
    return handle("preview")


@bp.put("/api/storage/retention/policy")
def cache_retention_policy():
    from server.cache_retention import handle
    return handle("policy")


@bp.post("/api/storage/retention/apply")
def cache_retention_apply():
    from server.cache_retention import handle
    return handle("apply")
