"""Shared Web and native endpoints for measured foreground reading."""
import json
import sqlite3
import time

from flask import Blueprint, jsonify, render_template, request

from engine import reading_stats as stats
from server import state

bp = Blueprint("reading_stats", __name__)


def now_ms():
    return time.time_ns() // 1_000_000


@bp.errorhandler(stats.StatsError)
def invalid(exc):
    return jsonify(ok=False, error=str(exc)), 400


@bp.errorhandler(sqlite3.Error)
def unavailable(_exc):
    return jsonify(ok=False, error="阅读统计暂时无法读写，请重试"), 503


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    response.cache_control.private = True
    return response


def body():
    if request.content_length and request.content_length > 65536:
        raise stats.StatsError("请求过大")
    raw = request.stream.read(65537)
    if len(raw) > 65536 or not request.is_json:
        raise stats.StatsError("请提供有效长度的 JSON 请求")
    try:
        value = json.loads(raw)
    except (ValueError, UnicodeError, RecursionError):
        raise stats.StatsError("请提供有效 JSON") from None
    if not isinstance(value, dict):
        raise stats.StatsError("请提供 JSON 对象")
    return value


@bp.get("/reading-stats")
def page():
    return render_template("reading_stats.html")


@bp.post("/api/reading-stats/intervals")
def record():
    value = body()
    stats.record(state.DATA_DIR, value.get("intervals"), now_ms())
    return jsonify(ok=True)


@bp.get("/api/reading-stats")
def summary():
    return jsonify(stats.summary(state.DATA_DIR, request.args.get("period", "week"),
                                 request.args.get("tz"), request.args.get("date"), now_ms()))


@bp.put("/api/reading-stats/goal")
def goal():
    value = body()
    minutes = value.get("minutes")
    stats.set_goal(state.DATA_DIR, value.get("tz"), minutes, now_ms())
    return jsonify(ok=True, minutes=minutes)
