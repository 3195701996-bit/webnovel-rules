"""Chapter-specific pairings with tracks already confirmed on the local audiobook shelf."""
from pathlib import Path
import sqlite3

from flask import Blueprint, jsonify, render_template, request

from engine import novel_audio_pair as pairing
from server import novel_api, state

bp = Blueprint("novel_audio_pair", __name__)


@bp.get("/novel-audio-pair")
def reader():
    return render_template("novel_audio_pair.html")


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


@bp.route("/api/books/<key>/audio-pair", methods=["GET", "PUT", "DELETE"])
def audio_pair(key):
    directory = Path(novel_api.BOOKS_DIR) / state._safe_seg(key, "书籍")
    saved = state.load_book_state(str(directory / "_state.json"))
    if not saved:
        return jsonify(error="所选本地版次不存在"), 404
    url = request.args.get("chapter_url", "")
    try:
        page = pairing.chapter(directory, saved, url)
        version, pair = pairing.load_pair(directory, url)
        if request.method in {"PUT", "DELETE"}:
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
            else:
                pair = None
            version = pairing.store_pair(directory, url, version, pair)
        status = "unpaired"
        if pair:
            if pair["edition"] != page["edition"] or pair["revision"] != page["revision"]:
                status = "text_conflict"
            else:
                status = "ready" if _track(pair["track_id"]) else "missing_track"
        result = jsonify(**page, version=version, pair=pair, status=status)
        result.cache_control.no_store = True
        return result
    except pairing.Failure as exc:
        return jsonify(error=str(exc)), exc.status
    except (OSError, sqlite3.Error):
        return jsonify(error="配对存储不可用，请检查后重试"), 503
