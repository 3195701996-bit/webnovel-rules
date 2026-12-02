"""Owner UI for one time-limited, local-only MCP connection."""
from collections import OrderedDict
import secrets
import sqlite3
from threading import Lock
import time
from urllib.parse import urlsplit

from flask import Blueprint, abort, redirect, render_template, request, url_for

from engine import novel_annotations as marks
from server import assistant_mcp as mcp, assistant_scope as scope
from server.net_api import _is_loopback

bp = Blueprint("assistant_access", __name__, url_prefix="/settings/assistant")
_drafts = OrderedDict()
_lock = Lock()


@bp.before_request
def local_owner():
    forwarded = any(k in request.headers for k in ("Forwarded", "X-Forwarded-For", "X-Forwarded-Host", "X-Real-IP"))
    if not _is_loopback() or urlsplit(request.host_url).hostname not in ("localhost", "127.0.0.1", "::1") or forwarded:
        abort(403)
    if request.method == "POST" and (request.content_length or 0) > 32 * 1024:
        abort(413)


@bp.after_request
def private(response):
    response.headers.update({"Cache-Control": "no-store", "Referrer-Policy": "same-origin",
                             "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff"})
    return response


def page(**data):
    return render_template("assistant_access.html", mobile=request.args.get("mobile"), **data)


@bp.errorhandler(ValueError)
def invalid(exc):
    return page(problem=str(exc)), 400


@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
def failed(_exc):
    return page(problem="无法读取书库或建立本机连接，请重新核对。"), 503


@bp.get("")
def settings():
    conn = mcp.active()
    if conn:
        return page(conn=conn, remaining=max(1, int(conn.remaining() + 59) // 60))
    return page(books=sorted(scope.library().values(), key=lambda b: (b.title.casefold(), b.id)))


@bp.post("/review")
def review():
    ids = request.form.getlist("edition")
    if not 1 <= len(ids) <= 20 or len(set(ids)) != len(ids):
        raise ValueError("请选择 1 到 20 个书目版本")
    available = scope.library()
    if not all(i in available for i in ids):
        raise ValueError("书目已变化，请重新选择版本")
    books = tuple(available[i] for i in ids)
    token = secrets.token_urlsafe(24)
    notes = {b.id: list(scope.choices(b)) for b in books}
    with _lock:
        while len(_drafts) >= 8:
            _drafts.popitem(last=False)
        _drafts[token] = (time.monotonic() + 300, books)
    return page(review=books, notes=notes, draft=token)


@bp.post("/connect")
def connect():
    with _lock:
        draft = _drafts.pop(request.form.get("draft", ""), None)
    if not draft or draft[0] <= time.monotonic():
        raise ValueError("确认页已失效，请重新选择作品")
    minutes = request.form.get("minutes", type=int)
    selected = request.form.getlist("note")
    if minutes not in (5, 15, 30, 60) or len(selected) > 32 or len(set(selected)) != len(selected):
        raise ValueError("请选择有效时长及最多 32 条笔记")
    pending = set(selected)
    permissions = []
    for book in draft[1]:
        live, data = scope.current(book)
        if not live or live.metadata() != book.metadata():
            raise ValueError("所选书目已变化，请重新核对")
        notes = []
        for selection in selected:
            if not selection.startswith(book.id + "/"):
                continue
            parts = selection.split("/")
            if len(parts) != 3 or not data:
                raise ValueError("笔记选择无效")
            _, ident, revision = parts
            item = marks.get_item(book.directory, data, ident)
            if item["revision"] != revision:
                raise ValueError("笔记已修改，请重新核对")
            notes.append((ident, revision, item["title"] + " · " + (item["note"] or item["quote"])[:80]))
            pending.remove(selection)
        permissions.append(scope.Permission(book, tuple(notes)))
    if pending:
        raise ValueError("笔记不属于所选版本")
    conn, secret = mcp.open_connection(tuple(permissions), minutes)
    config = {"mcpServers": {"reader": {"type": "http", "url": conn.url, "headers": {"Authorization": "Bearer " + secret}}}}
    return page(conn=conn, remaining=minutes, client_config=config, secret=secret)


@bp.post("/revoke")
def revoke():
    mcp.revoke(request.form.get("connection"))
    return redirect(url_for(".settings", mobile=request.args.get("mobile")), code=303)
