"""Desktop chapter selection, cancellation and local audio downloads."""
import json
import re
from pathlib import Path

from flask import Blueprint, jsonify, render_template, request, send_file

from engine import chapter_audio as audio, config, reading_mind_map
from engine.app_utils import cache_key_of, chapter_cache_valid
from engine.novel_locations import LocationError, ambiguous_cache_keys, chapter_urls
from server.novel_annotations import _book
from server.state import _safe_seg

bp = Blueprint("chapter_audio", __name__)


@bp.errorhandler(LocationError)
def invalid(error):
    return jsonify(error=str(error)), error.status


@bp.errorhandler(OSError)
def storage_error(error):
    return jsonify(error="无法读写本机导出目录。请检查磁盘空间和权限后重试。"), 503


def _root(key):
    return Path(config.DATA_DIR) / "chapter_audio_exports" / audio.digest(key)


def _job(key, ident):
    if not re.fullmatch("[a-f0-9]{64}", ident):
        raise LocationError("找不到这次导出。", 404)
    folder = _root(key) / ident
    try:
        plan = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise LocationError("找不到这次导出，请重新选章。", 404)
    with _book(key, annotations=False) as (directory, saved):
        if audio.edition_id(directory.name, saved) != plan["edition"]:
            raise LocationError("作品版本已变化，请重新选章。", 409)
    return folder, plan


def _input():
    request.max_content_length = 128 << 10
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise LocationError("请提供选章信息。")
    return data


@bp.get("/books/<key>/chapter-audio")
def page(key):
    return render_template("chapter_audio.html", book_key=_safe_seg(key, "书籍"))


@bp.get("/api/books/<key>/chapter-audio")
def catalog(key):
    with _book(key, annotations=False) as (directory, saved):
        result = reading_mind_map.catalog(directory, saved, request.args.get("page", 1), request.args.get("q", ""))
        ambiguous = ambiguous_cache_keys(chapter_urls(saved["chapters"]))
        for row in result["items"]:
            cache_key = cache_key_of(row["url"])
            if cache_key in ambiguous:
                row["unavailable"] = "缓存对应多个章节"
            elif not chapter_cache_valid(directory / (cache_key + ".cache")):
                row["unavailable"] = "本地正文不可用"
    if request.args.get("voices") == "1":
        result["voices"], result["notice"] = audio.voices()
    return jsonify(result)


@bp.post("/api/books/<key>/chapter-audio")
def start(key):
    body = _input()
    voices, notice = audio.voices()
    if not voices:
        raise LocationError(notice, 503)
    if body.get("voice") not in [v["name"] for v in voices]:
        raise LocationError("请选择当前主机中的声音。")
    with _book(key, annotations=False) as (directory, saved):
        plan = audio.selection(directory, saved, body.get("edition"), body.get("chapters"), body["voice"])
    ident = audio.digest(plan)
    folder = _root(key) / ident
    attempt = audio.begin(folder, plan)
    return jsonify(job=ident, attempt=attempt, tracks=audio.status(folder, plan))


@bp.get("/api/books/<key>/chapter-audio/<ident>")
def read_job(key, ident):
    folder, plan = _job(key, ident)
    return jsonify(tracks=audio.status(folder, plan))


@bp.post("/api/books/<key>/chapter-audio/<ident>/next")
def advance(key, ident):
    folder, plan = _job(key, ident)

    def text(track):
        with _book(key, annotations=False) as (directory, saved):
            return audio.current_text(directory, saved, plan, track)

    ready = audio.advance(folder, plan, _input().get("attempt"), text)
    return jsonify(tracks=audio.status(folder, plan), busy=not ready)


@bp.post("/api/books/<key>/chapter-audio/<ident>/cancel")
def cancel(key, ident):
    folder, plan = _job(key, ident)
    audio.stop(folder, _input().get("attempt"))
    return jsonify(tracks=audio.status(folder, plan))


@bp.get("/api/books/<key>/chapter-audio/<ident>/<int:index>.m4b")
def download(key, ident, index):
    folder, plan = _job(key, ident)
    for track in plan["tracks"]:
        if track["index"] == index and audio.product(folder, track).is_file():
            return send_file(audio.product(folder, track), mimetype="audio/mp4", as_attachment=True,
                             download_name=audio.track_name(track) + ".m4b")
    raise LocationError("此章尚未完成。", 404)


@bp.delete("/api/books/<key>/chapter-audio/cache")
def clear(key):
    with _book(key, annotations=False):
        audio.clear_book(_root(key))
    return jsonify(ok=True)
