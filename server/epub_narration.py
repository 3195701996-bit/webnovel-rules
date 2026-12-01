"""Serve the narration timeline and seekable audio from a verified local publication."""

from contextlib import ExitStack
from pathlib import Path
from zipfile import BadZipFile

from flask import Response, jsonify, request, url_for

from engine import epub_narration, publisher_layout
from server import novel_api, state


def _work(key):
    directory = Path(novel_api.BOOKS_DIR) / state._safe_seg(key, "书籍")
    saved = state.load_book_state(str(directory / "_state.json"))
    if not isinstance(saved, dict) or not saved:
        raise FileNotFoundError
    return directory, saved


def _error(exc):
    if isinstance(exc, FileNotFoundError):
        return state._err_json("这本书的 EPUB 原件或音轨已缺失", 404)
    if isinstance(exc, OSError):
        return state._err_json("无法读取本地旁白文件，请检查存储后重试", 503)
    return state._err_json(str(exc) or "无法读取此书的同步旁白", 409)


def timeline(key):
    documents = request.args.getlist("document")
    if len(documents) != 1 or not documents[0]:
        return state._err_json("请选择原书中的一个文档", 400)
    try:
        result = epub_narration.timeline(*_work(key), documents[0])
    except (ValueError, OSError, BadZipFile, RecursionError) as exc:
        return _error(exc)
    for cue in result["cues"]:
        cue["src"] = url_for(
            "novel.api_narration_audio", book_key=key, track=cue.pop("track")
        )
    response = jsonify(result)
    response.cache_control.no_store = True
    return response


def _audio_bytes(stream, remaining):
    while remaining:
        block = stream.read(min(remaining, 128 << 10))
        if not block:
            raise OSError("旁白音轨意外中断")
        remaining -= len(block)
        yield block


def audio(key, track):
    stack = ExitStack()
    try:
        archive, digest, types, _, _ = stack.enter_context(
            publisher_layout.open_publication(*_work(key))
        )
        path = epub_narration.tracks(digest, types).get(track)
        if path is None:
            raise FileNotFoundError
        try:
            member = archive.getinfo(path)
        except KeyError as exc:
            raise FileNotFoundError from exc
        if member.flag_bits & 1 or not member.file_size:
            raise ValueError("音轨缺失或受保护")
        size = member.file_size
        if request.if_none_match.contains(track):
            response = Response(status=304)
            response.set_etag(track)
            return response
        start, stop = 0, size
        partial = request.headers.get("Range") and (
            not request.headers.get("If-Range") or request.if_range.etag == track
        )
        if partial:
            bounds = request.range.range_for_length(size) if request.range else None
            if not bounds:
                return Response(
                    status=416,
                    headers={
                        "Content-Range": f"bytes */{size}",
                        "Accept-Ranges": "bytes",
                    },
                )
            start, stop = bounds
        headers = {
            "Accept-Ranges": "bytes",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, no-cache",
        }
        if partial:
            headers["Content-Range"] = f"bytes {start}-{stop - 1}/{size}"
        if request.method == "HEAD":
            response = Response(
                status=206 if partial else 200,
                content_type=types[path],
                headers=headers,
            )
        else:
            stream = stack.enter_context(archive.open(member))
            if start:
                stream.seek(start)
            response = Response(
                _audio_bytes(stream, stop - start),
                status=206 if partial else 200,
                content_type=types[path],
                headers=headers,
            )
            response.call_on_close(stack.pop_all().close)
        response.content_length = stop - start
        response.set_etag(track)
        return response
    except (ValueError, OSError, BadZipFile, NotImplementedError) as exc:
        return _error(exc)
    finally:
        stack.close()
