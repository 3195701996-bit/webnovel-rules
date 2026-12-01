"""Opt-in, on-demand summaries of text displayed by the local reader."""

import sqlite3
from pathlib import Path

from flask import Blueprint, jsonify, request

from engine import novel_recap
from engine.app_utils import InvalidProgressStore, read_progress_map
from engine.novel_locations import LocationError
from engine.txt_catalog import CatalogConflict, catalog_change
from server import novel_api, state

bp = Blueprint("novel_recap", __name__)


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    return response


@bp.errorhandler(LocationError)
def invalid(error):
    return jsonify(ok=False, error=str(error)), error.status


@bp.errorhandler(CatalogConflict)
def changed(_error):
    return jsonify(ok=False, error="本书目录已变化，请重新打开。"), 409


@bp.errorhandler(InvalidProgressStore)
@bp.errorhandler(sqlite3.Error)
@bp.errorhandler(OSError)
def unavailable(_error):
    return jsonify(ok=False, error="本机阅读记录暂时无法读取，请检查存储后重试。"), 503


def _open(key):
    directory = Path(novel_api.BOOKS_DIR) / state._safe_seg(key, "书籍")
    if directory.is_symlink() or not directory.is_dir():
        raise LocationError("本机没有这本书。", 404)
    return directory


def _catalog(directory):
    path = directory / "_state.json"
    value = None if path.is_symlink() else state.load_book_state(str(path))
    if not isinstance(value, dict) or not isinstance(value.get("chapters"), list):
        raise LocationError("无法读取本书目录。", 409)
    return value


@bp.post("/api/books/<book_key>/recap/passages")
def passages(book_key):
    request.max_content_length = 64 << 10
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise LocationError("请提供已读正文片段。")
    directory = _open(book_key)
    with catalog_change(directory):
        novel_recap.record(
            directory,
            _catalog(directory),
            data.get("chapter_url"),
            data.get("revision"),
            data.get("passages"),
        )
    return jsonify(ok=True)


@bp.get("/api/books/<book_key>/recap")
def recap(book_key):
    directory = _open(book_key)
    with catalog_change(directory):
        progress = read_progress_map(novel_api.BOOK_PROGRESS_FILE).get(book_key, {})
        if not isinstance(progress, dict):
            raise InvalidProgressStore("续读位置格式无效")
        return jsonify(novel_recap.build(directory, _catalog(directory), progress))
