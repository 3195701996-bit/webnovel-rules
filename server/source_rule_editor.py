"""Inspect editable source fields without changing installed rules during preview."""

from flask import Blueprint, jsonify, render_template, request

from engine import source_rule_editor as editor

bp = Blueprint("source_rule_editor", __name__)


@bp.errorhandler(editor.EditorError)
def invalid(error):
    return jsonify(error=str(error)), error.status


@bp.errorhandler(OSError)
def storage_unavailable(_error):
    return jsonify(error="无法读写书源文件，请检查应用存储后重试。"), 503


@bp.before_request
def limit_request_size():
    request.max_content_length = 8 << 20


def require_object(data):
    if not isinstance(data, dict):
        raise editor.EditorError("请提交有效的规则对象。")


@bp.get("/sources/<uid>/rule-editor")
def page(uid):
    return render_template("source_rule_editor.html", uid=uid)


@bp.get("/api/sources/<uid>/rule-editor")
def load(uid):
    return jsonify(editor.load(uid))


@bp.post("/api/sources/<uid>/rule-preview")
def preview(uid):
    data = request.get_json(silent=True)
    require_object(data)
    return jsonify(
        editor.preview(
            uid,
            data.get("stage"),
            data.get("rules"),
            data.get("url"),
            data.get("sample"),
        )
    )


@bp.post("/api/sources/<uid>/rule-editor")
def save(uid):
    data = request.get_json(silent=True)
    require_object(data)
    return jsonify(
        editor.save(uid, data.get("revision"), data.get("stage"), data.get("rules"))
    )
