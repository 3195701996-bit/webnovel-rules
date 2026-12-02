"""Desktop SMTP configuration and one-shot subscriptions for the shared download queue."""
import json
import logging
import re
import time
from contextlib import contextmanager
from pathlib import Path

from flask import Blueprint, abort, g, jsonify, render_template, request

from engine import config, task_mail
from server import runtime, state
from server.net_api import _is_loopback

from server import reader_mail

bp = Blueprint("task_mail", __name__)
bp.register_blueprint(reader_mail.bp)


@bp.before_request
def owner():
    if config.IS_MOBILE and request.blueprint == bp.name:
        abort(404)
    if not (_is_loopback() or getattr(g, "authenticated_owner", False)):
        return jsonify(error="请从自托管主机或登录后的浏览器管理邮件提醒"), 403


@bp.after_request
def private(response):
    response.headers["Cache-Control"] = "no-store"
    return response


@contextmanager
def current_task(key):
    if key.startswith("manga_"):
        manager = state._manga_dl
        with manager._lock:
            job = manager._tasks.get(key[6:])
            yield job, (job or {}).get("title") or key
    else:
        with state._lock:
            job = state._tasks.get(key)
            title = ((job or {}).get("progress") or {}).get("book_name")
            yield job, title or (state._task_title(job) if job else key)


def recover():
    manga = None

    def disk(key, expected):
        nonlocal manga
        job = None
        if key.startswith("manga_"):
            if manga is None:
                try:
                    with open(state.MANGA_TASKS_FILE, encoding="utf-8") as stream:
                        manga = json.load(stream)
                except FileNotFoundError:
                    manga = {}
                if not isinstance(manga, dict):
                    raise ValueError("无法读取漫画任务快照")
            job = manga.get(key[6:])
        elif re.fullmatch(r"[\w-]+", key):
            try:
                job = json.loads((Path(state.TASKS_DIR) / (key + ".json")).read_text(encoding="utf-8"))
            except FileNotFoundError:
                pass
        if job is not None and not isinstance(job, dict):
            raise ValueError("无法读取下载任务快照")
        if not job or task_mail.generation(job) != expected:
            with current_task(key) as (live, _):
                if live and task_mail.generation(live) == expected:
                    # A newly queued generation can be visible before its first snapshot commits.
                    raise BlockingIOError("等待任务落盘")
        return job

    task_mail.reconcile(state.DATA_DIR, disk)


def worker(stop):
    recovery = 0
    while not stop.is_set() and not config.IS_MOBILE:
        try:
            if time.monotonic() >= recovery:
                recovery = time.monotonic() + 30
                recover()
            if task_mail.dispatch(state.DATA_DIR):
                continue
        except Exception:
            logging.getLogger(__name__).exception("任务邮件待恢复，请检查本地存储")
        stop.wait(2)


@bp.get("/settings/task-mail")
def page():
    return render_template("task_mail.html", task=request.args.get("task", ""))


@bp.get("/api/task-mail")
def overview():
    cfg, rows = task_mail.view(state.DATA_DIR)
    data = {"config": cfg, "notices": rows, "task": None, "worker_enabled": runtime.worker_enabled("task-mail")}
    key = request.args.get("task", "")
    if key:
        with current_task(key) as (job, title):
            if job:
                data["task"] = {"id": key, "title": title, "generation": task_mail.generation(job),
                                "status": job.get("status"), "available": bool(task_mail.generation(job))
                                and job.get("status") in task_mail.ACTIVE}
    return jsonify(data)


@bp.post("/api/task-mail/config")
def settings():
    try:
        task_mail.configure(state.DATA_DIR, request.get_json(silent=True))
    except ValueError as exc:
        return jsonify(error=str(exc)), 400
    return jsonify(ok=True)


@bp.post("/api/task-mail/watch")
def watch():
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or not isinstance(data.get("task"), str):
        return jsonify(error="请选择下载任务"), 400
    key = data["task"]
    with current_task(key) as (job, title):
        if not job:
            return jsonify(error="任务已移除"), 404
        try:
            task_mail.subscribe(state.DATA_DIR, key, job, title, data.get("generation"))
        except ValueError as exc:
            return jsonify(error=str(exc)), 409
    return jsonify(ok=True)


@bp.post("/api/task-mail/notices/<ident>")
def action(ident):
    data = request.get_json(silent=True)
    try:
        task_mail.change(state.DATA_DIR, ident, data.get("action") if isinstance(data, dict) else "")
    except ValueError as exc:
        return jsonify(error=str(exc)), 409
    return jsonify(ok=True)
