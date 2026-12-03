"""Chapter-specific pairings with tracks already confirmed on the local audiobook shelf."""
from pathlib import Path
import sqlite3

from flask import Blueprint, jsonify, render_template, request

from engine import audio_alignment, novel_audio_pair as pairing
from server import novel_api, state

bp = Blueprint("novel_audio_pair", __name__)


@bp.get("/novel-audio-pair")
def reader():
    return render_template("novel_audio_pair.html", can_generate=bool(audio_alignment.model_directory()))


def _track(key):
    from server import audiobooks
    if not isinstance(key, str) or not audiobooks.KEY.fullmatch(key):
        return None
    row = audiobooks.saved(key)
    if row is None:
        return None
    book = audiobooks.model(row)
    path = audiobooks.blob(row["blob"])
    return book if path.is_file() and path.stat().st_size == book["size"] else None


def _track_path(track):
    from server import audiobooks
    row = audiobooks.saved(track["id"])
    if row is None:
        raise pairing.Failure("所选音轨已移除", 409)
    return audiobooks.blob(row["blob"])


@bp.post("/api/books/<key>/audio-pair/draft")
def generate_draft(key):
    request.max_content_length = 16 << 10
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return jsonify(error="请提供录音与分析范围"), 400
    directory = Path(novel_api.BOOKS_DIR) / state._safe_seg(key, "书籍")
    saved = state.load_book_state(str(directory / "_state.json"))
    if not saved:
        return jsonify(error="所选本地版次不存在"), 404
    try:
        page = pairing.chapter(directory, saved, request.args.get("chapter_url", ""))
        if page["edition"] != body.get("edition") or page["revision"] != body.get("revision"):
            raise pairing.Failure("原文章节已变化，请重新载入", 409)
        track = _track(body.get("track_id"))
        if not track:
            raise pairing.Failure("所选音轨缺失，请重新选择", 409)
        draft = audio_alignment.generate(page, track, _track_path(track), body.get("start_ms"), body.get("end_ms"))
        return jsonify(draft), 200, {"Cache-Control": "no-store"}
    except pairing.Failure as exc:
        return jsonify(error=str(exc)), exc.status


@bp.route("/api/books/<key>/audio-pair", methods=["GET", "PUT", "DELETE", "PATCH"])
def audio_pair(key):
    directory = Path(novel_api.BOOKS_DIR) / state._safe_seg(key, "书籍")
    saved = state.load_book_state(str(directory / "_state.json"))
    if not saved:
        return jsonify(error="所选本地版次不存在"), 404
    url = request.args.get("chapter_url", "")
    try:
        page = pairing.chapter(directory, saved, url)
        version, pair = pairing.load_pair(directory, url)
        if request.method != "GET":
            request.max_content_length = pairing.LIMIT
            body = request.get_json(silent=True)
            if not isinstance(body, dict):
                raise pairing.Failure("请提供配对数据")
            if body.get("edition") != page["edition"] or body.get("version") != version:
                raise pairing.Failure("版次或配对已变化，请重新载入核对", 409)
            if request.method == "PUT":
                if body.get("revision") != page["revision"]:
                    raise pairing.Failure("原文版本已变化，请重新核对段落", 409)
                track = _track(body.get("track_id"))
                if not track:
                    raise pairing.Failure("所选音轨未导入或原文件缺失", 409)
                pair = pairing.make_pair(page, body, track)
                if body.get("reviewed_draft") is True:
                    audio_alignment.verify_track(_track_path(track), track["id"])
            elif request.method == "PATCH":
                if body.get("action") != "undo_draft":
                    raise pairing.Failure("无法执行这项配对操作")
            else:
                pair = None
            pairing.store_pair(directory, url, version, pair, undo=request.method == "PATCH",
                               keep_previous=request.method == "PUT" and body.get("reviewed_draft") is True)
            version, pair = pairing.load_pair(directory, url)
        status = "unpaired"
        if pair:
            if pair["edition"] != page["edition"] or pair["revision"] != page["revision"]:
                status = "text_conflict"
            else:
                status = "ready" if _track(pair["track_id"]) else "missing_track"
        result = jsonify(**page, version=version, pair=pair, status=status,
                         can_undo_draft=pairing.can_undo_draft(directory, url, version))
        result.cache_control.no_store = True
        return result
    except pairing.Failure as exc:
        return jsonify(error=str(exc)), exc.status
    except (OSError, sqlite3.Error):
        return jsonify(error="配对存储不可用，请检查后重试"), 503
