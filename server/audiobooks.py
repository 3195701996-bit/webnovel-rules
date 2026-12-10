"""Private local audio files and their position in the shared shelf."""

import hashlib
import json
import math
import os
import re
import sqlite3
import time
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4
from zipfile import BadZipFile, ZipFile

from flask import Blueprint, Response, jsonify, render_template, request, send_file
from werkzeug.wsgi import wrap_file

from engine import audiobook_media, daisy_audio
from server import state
from server.backup_restore import sync_dir

bp = Blueprint("audiobooks", __name__)
LIMIT = 2 << 30
TTL = 24 * 3600
KEY = re.compile(r"[a-f0-9]{64}")
TOKEN = re.compile(r"[a-f0-9]{32}")


def directory():
    return Path(state.DATA_DIR) / "audiobooks"


@contextmanager
def catalog(*, write=False):
    root = directory()
    if write:
        (root / "media").mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(root / "shelf.sqlite3", timeout=8)) as db, db:
        db.row_factory = sqlite3.Row
        if write:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS books(
                    id TEXT PRIMARY KEY, blob TEXT NOT NULL UNIQUE, meta TEXT NOT NULL,
                    position_ms INTEGER DEFAULT 0, speed REAL DEFAULT 1, revision INTEGER DEFAULT 0,
                    last_played REAL DEFAULT 0, writer TEXT DEFAULT '', sequence INTEGER DEFAULT 0,
                    writer_base INTEGER DEFAULT 0, imported REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS previews(token TEXT PRIMARY KEY, id TEXT NOT NULL, meta TEXT NOT NULL,
                                                    expires REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS pauses(book_id TEXT PRIMARY KEY, at_ms INTEGER NOT NULL);
            """)
            db.execute("BEGIN IMMEDIATE")
        yield db


def model(row, *, summary=False):
    metadata = json.loads(row["meta"])
    if summary:
        for key in ("navigation", "segments", "tracks"):
            metadata.pop(key, None)
    return {
        **metadata,
        **{k: row[k] for k in ("position_ms", "speed", "revision", "last_played")},
    }


def lookup(db, key):
    return db.execute("SELECT * FROM books WHERE id=?", (key,)).fetchone()


def blob(token):
    if not TOKEN.fullmatch(token):
        raise ValueError("本地音频标识无效")
    return directory() / "media" / token


def intact(token, size):
    path = blob(token)
    return path.is_file() and path.stat().st_size == size


def discard(db, token):
    if not db.execute("SELECT 1 FROM books WHERE blob=?", (token,)).fetchone():
        blob(token).unlink(missing_ok=True)
    db.execute("DELETE FROM previews WHERE token=?", (token,))


def cleanup(*, scan=True):
    if not (directory() / "media").is_dir():
        return
    with catalog(write=True) as db:
        now = time.time()
        for (token,) in db.execute(
            "SELECT token FROM previews WHERE expires<=?", (now,)
        ).fetchall():
            discard(db, token)
        if scan:
            known = {
                r[0]
                for r in db.execute(
                    "SELECT blob FROM books UNION SELECT token FROM previews"
                )
            }
            for f in (directory() / "media").iterdir():
                if (
                    TOKEN.fullmatch(f.name.removesuffix(".part"))
                    and f.name not in known
                ):
                    try:
                        modified = f.stat().st_mtime
                    except FileNotFoundError:
                        continue
                    if modified < now - TTL:
                        f.unlink(missing_ok=True)


def error(message, status):
    return jsonify(error=message), status


@bp.errorhandler(OSError)
@bp.errorhandler(sqlite3.Error)
def storage_error(_exc):
    return error("本地有声书存储不可用，请检查磁盘并重试", 503)


@bp.get("/audiobooks/<key>")
def player(key):
    return render_template("audiobook_player.html", key=key)


@bp.get("/api/audiobooks")
def listing():
    books = []
    if (directory() / "shelf.sqlite3").is_file():
        with catalog() as db:
            books = [
                model(r, summary=True)
                for r in db.execute("SELECT * FROM books ORDER BY imported DESC,id")
            ]
    return jsonify(books=books)


@bp.post("/api/audiobooks/preview")
def preview():
    request.max_content_length = LIMIT + (1 << 20)
    upload = request.files.get("file")
    if not upload or not upload.filename:
        return error("请选择本地 MP3、M4B 或 DAISY 2.02 ZIP", 400)
    name = upload.filename.replace("\\", "/").rsplit("/", 1)[-1].strip()
    fmt = Path(name).suffix.lower().lstrip(".")
    if fmt not in {"mp3", "m4b", "zip"} or len(name) > 255 or any(ord(c) < 32 for c in name):
        return error("请选择 MP3、M4B 或 DAISY 2.02 ZIP 文件", 400)
    cleanup(scan=False)
    token = uuid4().hex
    target = blob(token)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(".part")
    digest, size = hashlib.sha256(), 0
    staged = False
    try:
        with temp.open("xb") as stream:
            while block := upload.stream.read(1 << 20):
                size += len(block)
                if size > LIMIT:
                    return error("音频超过 2 GiB 上限", 413)
                digest.update(block)
                stream.write(block)
            stream.flush()
            os.fsync(stream.fileno())
        if fmt == "zip":
            fmt = "daisy"
            publication = daisy_audio.inspect(temp)
        else:
            title, duration, chapters = audiobook_media.inspect(temp, fmt)
            publication = {"title": title, "duration_ms": duration, "chapters": chapters}
        key = digest.hexdigest()
        meta = {
            "id": key,
            **publication,
            "title": publication["title"] or Path(name).stem,
            "filename": name,
            "format": fmt,
            "size": size,
        }
        with catalog(write=True) as db:
            existing = lookup(db, key)
            book = (
                model(existing)
                if existing
                else {
                    **meta,
                    "position_ms": 0,
                    "speed": 1,
                    "revision": 0,
                    "last_played": 0,
                }
            )
            # A published file is immutable. Duplicate previews need only their receipt.
            if not existing or not intact(existing["blob"], size):
                temp.replace(target)
                sync_dir(target.parent)
            db.execute(
                "INSERT INTO previews VALUES (?,?,?,?)",
                (token, key, json.dumps(meta, ensure_ascii=False), time.time() + TTL),
            )
        staged = True
        return jsonify(token=token, existing=bool(existing), book=book)
    except ValueError as exc:
        return error(str(exc), 400)
    finally:
        temp.unlink(missing_ok=True)
        if not staged:
            target.unlink(missing_ok=True)


@bp.delete("/api/audiobooks/preview/<token>")
def cancel(token):
    if not TOKEN.fullmatch(token):
        return error("无效的预览令牌", 400)
    if (directory() / "shelf.sqlite3").exists():
        with catalog(write=True) as db:
            discard(db, token)
    return jsonify(ok=True)


@bp.post("/api/audiobooks/import")
def confirm():
    body = request.get_json(silent=True)
    token = body.get("token") if isinstance(body, dict) else None
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        return error("请先预览本地文件", 400)
    if not (directory() / "shelf.sqlite3").exists():
        return error("预览已取消或过期，请重新选择文件", 409)
    with catalog(write=True) as db:
        stage = db.execute("SELECT * FROM previews WHERE token=?", (token,)).fetchone()
        if not stage or stage["expires"] <= time.time():
            return error("预览已取消或过期，请重新选择文件", 409)
        row = lookup(db, stage["id"])
        created = row is None
        size = json.loads(stage["meta"])["size"]
        if created:
            if not intact(token, size):
                return error("暂存音频不完整，请重新选择原件", 409)
            db.execute(
                "INSERT INTO books(id,blob,meta,imported) VALUES(?,?,?,?)",
                (stage["id"], token, stage["meta"], time.time()),
            )
            row = lookup(db, stage["id"])
        elif row["blob"] != token:
            if intact(row["blob"], size):
                blob(token).unlink(missing_ok=True)
            elif intact(token, size):
                db.execute("UPDATE books SET blob=? WHERE id=?", (token, stage["id"]))
            else:
                return error("本地音频缺失，请重新选择原件", 409)
        elif not intact(token, size):
            return error("本地音频缺失，请重新选择原件", 409)
        return jsonify(ok=True, created=created, book=model(row))


def saved(key):
    if KEY.fullmatch(key) and (directory() / "shelf.sqlite3").is_file():
        with catalog() as db:
            return lookup(db, key)
    return None


@bp.get("/api/audiobooks/<key>")
def detail(key):
    row = saved(key)
    if row is None:
        return error("这部有声书不在本地书架", 404)
    return jsonify(book=model(row))


@bp.get("/api/audiobooks/<key>/audio")
def audio(key):
    row = saved(key)
    if row is None:
        return error("这部有声书不在本地书架", 404)
    meta = json.loads(row["meta"])
    path = blob(row["blob"])
    if not path.is_file() or path.stat().st_size != meta["size"]:
        return error("本地音频缺失或大小已变化", 409)
    if meta["format"] == "daisy":
        return error("请从 DAISY 目录选择录音片段", 400)
    response = send_file(
        path,
        mimetype="audio/mpeg" if meta["format"] == "mp3" else "audio/mp4",
        conditional=True,
        etag=key,
        download_name=meta["filename"],
    )
    response.headers["Accept-Ranges"] = "bytes"
    return response


@bp.get("/api/audiobooks/<key>/tracks/<int:track>")
def daisy_track(key, track):
    row = saved(key)
    if row is None:
        return error("这部有声书不在本地书架", 404)
    meta = json.loads(row["meta"])
    tracks = meta.get("tracks", [])
    if meta["format"] != "daisy" or not 0 <= track < len(tracks):
        return error("所选音轨不存在", 404)
    if not intact(row["blob"], meta["size"]):
        return error("本地 DAISY 原件缺失或大小已变化", 409)
    entry = tracks[track]
    try:
        with ZipFile(blob(row["blob"])) as archive:
            member = archive.getinfo(entry["path"])
            stream = archive.open(member)
    except (KeyError, BadZipFile, ValueError):
        return error("DAISY 原件中的音轨已损坏", 409)
    response = Response(wrap_file(request.environ, stream), mimetype=entry["type"])
    response.content_length = member.file_size
    response.set_etag(f"{key}-{track}")
    response.headers["Accept-Ranges"] = "bytes"
    response.headers["X-Content-Type-Options"] = "nosniff"
    try:
        return response.make_conditional(request, accept_ranges=True, complete_length=member.file_size)
    except Exception:
        stream.close()
        raise


@bp.post("/api/audiobooks/<key>/progress")
def progress(key):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return error("请提供续听位置", 400)
    pos = body.get("position_ms")
    rate = body.get("speed")
    rev = body.get("revision")
    writer, seq = body.get("writer", ""), body.get("sequence", 0)
    paused = body.get("paused")
    if (
        type(pos) is not int
        or type(rev) is not int
        or rev < 0
        or type(rate) not in (float, int)
        or not 0.5 <= rate <= 3
        or not math.isfinite(rate)
        or not isinstance(writer, str)
        or writer
        and not TOKEN.fullmatch(writer)
        or type(seq) is not int
        or not 0 <= seq < 2**53
        or bool(writer) != bool(seq)
        or ("paused" in body and type(paused) is not bool)
    ):
        return error("续听位置、速度或版本无效", 400)
    if not KEY.fullmatch(key) or not (directory() / "shelf.sqlite3").is_file():
        return error("这部有声书不在本地书架", 404)
    with catalog(write=True) as db:
        row = lookup(db, key)
        if row is None:
            return error("这部有声书不在本地书架", 404)
        book = model(row, summary=True)
        if not 0 <= pos <= book["duration_ms"]:
            return error("续听位置超出音轨范围", 400)
        same = (
            bool(writer)
            and row["writer"] == writer
            and row["writer_base"] <= rev <= row["revision"]
        )
        if same and seq <= row["sequence"]:
            return jsonify(ok=True, book=book)
        if row["revision"] != rev and not same:
            return jsonify(error="续听位置已在别处更新，请重新载入", book=book), 409
        if paused is True and 0 < pos < book["duration_ms"]:
            if pos != row["position_ms"]:
                db.execute("DELETE FROM pauses WHERE book_id=?", (key,))
            db.execute(
                "INSERT OR IGNORE INTO pauses VALUES (?,?)",
                (key, int(time.time() * 1000)),
            )
        elif paused is not None or pos != row["position_ms"]:
            db.execute("DELETE FROM pauses WHERE book_id=?", (key,))
        db.execute(
            """UPDATE books SET position_ms=?,speed=?,revision=revision+1,last_played=?,
                      writer=?,sequence=?,writer_base=? WHERE id=?""",
            (
                pos,
                rate,
                time.time() if pos != row["position_ms"] else row["last_played"],
                writer,
                seq,
                row["writer_base"] if same else rev,
                key,
            ),
        )
        return jsonify(ok=True, book=model(lookup(db, key), summary=True))


@bp.post("/api/audiobooks/<key>/resume")
def resume(key):
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return error("请提供续听版本及回听上限", 400)
    revision, limit = body.get("revision"), body.get("limit_ms")
    if (
        type(revision) is not int
        or revision < 0
        or type(limit) is not int
        or limit not in (5000, 15000, 30000)
    ):
        return error("续听版本或回听上限无效", 400)
    if not KEY.fullmatch(key) or not (directory() / "shelf.sqlite3").is_file():
        return error("这部有声书不在本地书架", 404)
    with catalog(write=True) as db:
        row = lookup(db, key)
        if row is None:
            return error("这部有声书不在本地书架", 404)
        book = model(row, summary=True)
        if revision != row["revision"]:
            return jsonify(error="续听位置已在别处更新，请重新载入", book=book), 409
        position = book["position_ms"]
        pause = db.execute(
            "SELECT at_ms FROM pauses WHERE book_id=?", (key,)
        ).fetchone()
        if pause:
            chapter_start = max(
                (c["start_ms"] for c in book["chapters"] if c["start_ms"] <= position),
                default=0,
            )
            elapsed = max(0, int(time.time() * 1000) - pause["at_ms"])
            position = max(chapter_start, position - min(limit, elapsed // 10))
            db.execute("DELETE FROM pauses WHERE book_id=?", (key,))
            # The player writes its actual decoder position after playback starts.
            # Invalidate outstanding writes from the visit that placed this pause.
            db.execute(
                "UPDATE books SET revision=revision+1,writer='',sequence=0,writer_base=0 WHERE id=?",
                (key,),
            )
            book = model(lookup(db, key), summary=True)
        return jsonify(ok=True, book=book, start_ms=position)
