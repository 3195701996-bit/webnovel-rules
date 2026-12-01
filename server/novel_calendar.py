"""Per-book calendar consent. Both endpoints use the normal application auth gates."""
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from flask import Blueprint, Response, jsonify, request, url_for

from engine import novel_calendar
from engine.app_utils import atomic_write
from engine.novel_daily_plan import PlanError
from engine.txt_catalog import CatalogConflict, catalog_change

from . import state

bp = Blueprint("novel_calendar", __name__)
SETTINGS = "_calendar_subscription.json"
MAX_BYTES = 4096


def _zone(key):
    if (not isinstance(key, str) or len(key) > 128 or key in ("localtime", "posixrules")
            or key.startswith(("posix/", "right/"))
            or not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", key)):
        raise PlanError("订阅时区无效")
    try:
        return ZoneInfo(key)
    except (ZoneInfoNotFoundError, ValueError):
        raise PlanError("订阅时区不可用") from None


def _settings(directory):
    path = directory / SETTINGS
    if path.is_symlink():
        raise ValueError("invalid settings")
    if not path.exists():
        return {
            "revision": uuid5(NAMESPACE_URL, "daily-calendar/" + directory.name).hex,
            "calendar_id": None, "timezone": None,
        }
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("invalid settings")
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if (not isinstance(data, dict) or set(data) != {"revision", "calendar_id", "timezone"}
            or not all(isinstance(data[k], str) and re.fullmatch("[0-9a-f]{32}", data[k])
                       for k in ("revision", "calendar_id"))
            or (data["timezone"] is not None and not isinstance(data["timezone"], str))):
        raise ValueError("invalid settings")
    return data


@contextmanager
def _book(key):
    state._safe_seg(key, "书籍")
    if key.startswith(".") or any(ord(c) < 32 for c in key):
        raise PlanError("本机没有这本书", 404, "unavailable")
    directory = Path(state.BOOKS_DIR).absolute() / key
    if directory.is_symlink() or not directory.is_dir():
        raise PlanError("本机没有这本书", 404, "unavailable")
    try:
        with catalog_change(directory):
            yield directory
    except PlanError:
        raise
    except CatalogConflict:
        raise PlanError("书籍目录已变化，请重新打开", 409, "conflict") from None
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, OverflowError, RecursionError):
        raise PlanError("本书的日历记录暂不可用，请检查本地存储", 503, "unavailable") from None


@bp.errorhandler(PlanError)
def _error(exc):
    return jsonify(exc.body), exc.status


@bp.after_request
def _private(response):
    response.cache_control.private = response.cache_control.no_store = True
    response.vary.add("Cookie")
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


def _command():
    if request.content_length is not None and request.content_length > MAX_BYTES:
        raise PlanError("订阅参数过大", 413)
    raw = request.stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise PlanError("订阅参数过大", 413)
    try:
        data = json.loads(raw) if request.is_json else None
    except (ValueError, RecursionError):
        data = None
    if (not isinstance(data, dict) or type(data.get("enabled")) is not bool
            or not isinstance(data.get("revision"), str) or not data["revision"].strip()
            or set(data) != ({"enabled", "revision", "timezone"} if data["enabled"] else {"enabled", "revision"})):
        raise PlanError("订阅参数无效")
    return data


@bp.route("/api/books/<book_key>/daily-plan/calendar-subscription", methods=["GET", "POST"])
def subscription(book_key):
    command = _command() if request.method == "POST" else None
    with _book(book_key) as directory:
        saved = _settings(directory)
        if command is not None:
            if command["revision"] != saved["revision"]:
                raise PlanError("订阅设置已变化，请重新加载", 409, "conflict")
            zone = _zone(command["timezone"]) if command["enabled"] else None
            key = zone.key if zone else None
            if key != saved["timezone"]:
                calendar_id = saved["calendar_id"] or uuid4().hex
                if zone:
                    # Confirm the feed can be generated before publishing consent.
                    novel_calendar.content(directory, calendar_id, datetime.now(zone).date())
                saved = {"calendar_id": calendar_id, "timezone": key, "revision": uuid4().hex}
                atomic_write(directory / SETTINGS, saved)
        enabled = saved["timezone"] is not None
        if enabled:
            _zone(saved["timezone"])  # Never echo a damaged setting as a public timezone name.
        url = url_for(".feed", book_key=book_key) if enabled else None
        return jsonify(enabled=enabled, revision=saved["revision"], timezone=saved["timezone"], url=url)


@bp.get("/api/books/<book_key>/daily-plan/schedule.ics")
def feed(book_key):
    with _book(book_key) as directory:
        saved = _settings(directory)
        if saved["timezone"] is None:
            raise PlanError("日历订阅未启用", 404, "unavailable")
        zone = _zone(saved["timezone"])
        calendar = novel_calendar.content(directory, saved["calendar_id"], datetime.now(zone).date())
    return Response(calendar, content_type="text/calendar; charset=utf-8")
