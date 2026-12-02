"""Preview a browser share and explicitly save its confirmed range for offline reading."""
import json
from dataclasses import asdict

from flask import Blueprint, jsonify, render_template, request

from engine import web_capture
from engine.app_utils import InvalidProgressStore
from server import shelves, state

bp = Blueprint("web_capture", __name__)


@bp.get("/web-capture")
def page():
    return render_template("web_capture.html")


@bp.errorhandler(web_capture.CaptureError)
def invalid(error):
    return jsonify(ok=False, error=str(error)), error.status


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _input():
    # 200k Unicode scalars may be sent as escaped surrogate pairs in JSON.
    limit = 3 << 20
    if not request.is_json:
        raise web_capture.CaptureError("请提交 JSON 格式的收藏内容", 415)
    raw = request.stream.read(limit + 1)
    if len(raw) > limit:
        raise web_capture.CaptureError("收藏内容过大，请缩小范围", 413)
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):
        raise web_capture.CaptureError("收藏请求格式无效") from None
    if not isinstance(data, dict):
        raise web_capture.CaptureError("请提供网页地址及收藏范围")
    return data


def _draft(data, *, fetch=False):
    return web_capture.prepare(data.get("url"), data.get("title", ""), data.get("scope"),
                               data.get("text", web_capture.NO_TEXT), fetch=fetch)


@bp.post("/api/web-captures/preview")
def preview():
    data = _input()
    capture = _draft(data, fetch=True)
    exact, count = web_capture.previous(state.BOOKS_DIR, capture)
    return jsonify(ok=True, **asdict(capture), revision=capture.revision, existing=exact, versions=count)


@bp.post("/api/web-captures")
def save():
    data = _input()
    capture = _draft(data)
    if data.get("revision") != capture.revision:
        raise web_capture.CaptureError("预览内容已变化，请重新预览后保存", 409)
    try:
        result = capture.import_book(state.BOOKS_DIR)
    except (ValueError, OSError) as exc:
        raise web_capture.CaptureError("无法写入本地书库，请检查可用空间后重试", 500) from exc
    key = result["key"]
    try:
        shelves.add_local_novel_to_later(key, capture.title)
    except (OSError, InvalidProgressStore, shelves.ShelfError):
        return jsonify(ok=False, key=key, error="本地版本已保存，加入稍后读失败。修复分组或存储后可重试。"), 503
    return jsonify(ok=True, **result, reader_url=f"/reader/{key}?catalog=local",
                   detail_url=f"/novel_detail?key={key}&catalog=local"), 201 if result["created"] else 200


@bp.get("/web-capture/chapters")
def chapter_range_page():
    return render_template("chapter_range.html")


@bp.post("/api/chapter-ranges/preview")
def preview_chapter_range():
    from engine import chapter_ranges
    data = _input()
    draft = chapter_ranges.preview(data.get("start_url"), data.get("end_url"), data.get("title", ""))
    return jsonify(ok=True, **draft)


@bp.post("/api/chapter-ranges")
def save_chapter_range():
    from engine import chapter_ranges
    data = _input()
    try:
        result = chapter_ranges.save(state.BOOKS_DIR, data.get("book"), data.get("revision"))
    except OSError as exc:
        raise web_capture.CaptureError("本地章节保存失败，请检查存储后重试", 503) from exc
    key = result["key"]
    return jsonify(ok=True, **result, revision=data["revision"], reader_url=f"/reader/{key}?catalog=local",
                   detail_url=f"/novel_detail?key={key}&catalog=local"), 201 if result["created"] else 200
