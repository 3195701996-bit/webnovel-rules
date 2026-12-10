"""Owner-only remote directories and cancellable staging of one selected work."""
from contextlib import closing, contextmanager, suppress
import json
import os
from pathlib import Path
import socket
import tempfile
import sqlite3
from threading import Lock
import time
from uuid import uuid4

from flask import Blueprint, g, jsonify, make_response, render_template, request

from engine import private_dav as dav, private_s3, private_smb, book_transfer as pack
from engine.local_books import import_local_novel
from server import state, transfer_api as packages
from server.net_api import _is_loopback

bp = Blueprint("dav_files", __name__)
TTL = 15 * 60
_active_sockets = {}
_socket_lock = Lock()


@bp.before_request
def owner():
    if not (_is_loopback() or g.get("authenticated_owner")):
        raise dav.DavError("请从本机或登录后的站点管理私有目录", 403)


@bp.after_request
def private(response):
    response.cache_control.no_store = True
    return response


@bp.errorhandler(pack.TransferError)
@bp.errorhandler(dav.DavError)
def invalid(exc):
    return jsonify(error=str(exc)), exc.status


@bp.errorhandler(OSError)
@bp.errorhandler(sqlite3.Error)
def storage(_exc):
    return jsonify(error="无法读写本地私有目录设置或暂存文件"), 503


def directory():
    return Path(state.DATA_DIR) / "private-dav"


def staged(token):
    return directory() / (token + ".part")


@contextmanager
def db():
    folder = directory()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "connections.sqlite3"
    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(path, timeout=15)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute("""CREATE TABLE IF NOT EXISTS roots(id TEXT PRIMARY KEY,name TEXT NOT NULL,
                     url TEXT NOT NULL, username TEXT NOT NULL, password TEXT NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS transfers(id TEXT PRIMARY KEY,root TEXT NOT NULL,
                     path TEXT NOT NULL,etag TEXT NOT NULL,size INTEGER,state TEXT NOT NULL,
                     result TEXT,expires REAL NOT NULL)""")
        conn.execute("""CREATE TABLE IF NOT EXISTS s3_roots(root TEXT PRIMARY KEY,bucket TEXT NOT NULL,
                     prefix TEXT NOT NULL,region TEXT NOT NULL,session TEXT NOT NULL)""")
        conn.execute("CREATE TABLE IF NOT EXISTS smb_roots(root TEXT PRIMARY KEY)")
        yield conn


def discard(conn, where, values):
    rows = conn.execute("SELECT id,state,result FROM transfers WHERE " + where, values).fetchall()
    ids = [r["id"] for r in rows]
    for row in rows:
        if row["state"] == "reviewed":
            release(json.loads(row["result"])["token"])
        staged(row["id"]).unlink(missing_ok=True)
    conn.execute("DELETE FROM transfers WHERE " + where, values)
    return ids


def collect(conn):
    discard(conn, "expires < ?", (time.time(),))


def lookup(conn, key):
    row = conn.execute("SELECT * FROM roots WHERE id=?", (key,)).fetchone()
    if not row:
        raise dav.DavError("位置已移除", 404)
    s3 = conn.execute("SELECT * FROM s3_roots WHERE root=?", (key,)).fetchone()
    if s3:
        return private_s3.Directory(row["url"], row["username"], row["password"], s3["bucket"],
                                    s3["prefix"], s3["region"], s3["session"])
    if conn.execute("SELECT 1 FROM smb_roots WHERE root=?", (key,)).fetchone():
        return private_smb.Directory(row["url"], row["username"], row["password"])
    return dav.Directory(row["url"], row["username"], row["password"])


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise dav.DavError("请填写有效的目录或文件")
    return data


@bp.get("/private-files")
def page():
    if request.args.get("kind", "webdav") not in ("webdav", "s3", "smb"):
        raise dav.DavError("未知的位置类型")
    return render_template("dav_files.html")


@bp.route("/api/private-files", methods=["GET", "POST"])
def roots():
    if request.method == "POST":
        data = body()
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 100 or not name.isprintable():
            raise dav.DavError("请填写位置名称")
        kind = data.get("kind", "webdav")
        credentials = (data.get("url"), data.get("username"), data.get("password"))
        if kind == "s3":
            settings = (data.get("bucket"), data.get("prefix",""), data.get("region","us-east-1"), data.get("session",""))
            client = private_s3.Directory(*credentials, *settings)
        elif kind == "smb":
            client = private_smb.Directory(*credentials)
        elif kind == "webdav":
            client = dav.Directory(*credentials)
        else:
            raise dav.DavError("未知的位置类型")
        page = client.page([], "")
        ident = uuid4().hex
        with db() as conn:
            conn.execute("INSERT INTO roots VALUES(?,?,?,?,?)",
                         (ident, name.strip(), *credentials))
            if kind == "s3":
                conn.execute("INSERT INTO s3_roots VALUES(?,?,?,?,?)", (ident, *settings))
            elif kind == "smb":
                conn.execute("INSERT INTO smb_roots VALUES(?)", (ident,))
        return jsonify(id=ident, name=name.strip(), **page), 201
    kind = request.args.get("kind", "webdav")
    if kind not in ("webdav", "s3", "smb"):
        raise dav.DavError("未知的位置类型")
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        collect(conn)
        rows = conn.execute("""SELECT id,name FROM roots LEFT JOIN s3_roots s3 ON s3.root=id
                               LEFT JOIN smb_roots smb ON smb.root=id
                               WHERE CASE WHEN s3.root IS NOT NULL THEN 's3'
                                 WHEN smb.root IS NOT NULL THEN 'smb' ELSE 'webdav' END = ?
                               ORDER BY name,id""", (kind,))
        return jsonify(items=[dict(row) for row in rows])


@bp.delete("/api/private-files/<key>")
def forget(key):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        tokens = discard(conn, "root=?", (key,))
        conn.execute("DELETE FROM s3_roots WHERE root=?", (key,))
        conn.execute("DELETE FROM smb_roots WHERE root=?", (key,))
        conn.execute("DELETE FROM roots WHERE id=?", (key,))
    for token in tokens:
        interrupt(token)
    return jsonify(ok=True)


@bp.post("/api/private-files/<key>/browse")
def browse(key):
    data = body()
    with db() as conn:
        client = lookup(conn, key)
    return jsonify(client.page(client.path_parts(data.get("path")), data.get("cursor", "")))


def release(token):
    try:
        packages.discard_package(token)
    except pack.TransferError as exc:
        if exc.status != 404:
            raise


@bp.post("/api/private-files/<key>/save-book")
def save_book(key):
    with db() as conn:
        client = lookup(conn, key)
    if not isinstance(client, dav.Directory):
        raise dav.DavError("单书转移包只能保存至 WebDAV 位置")
    meta, files, summary = packages._export_snapshot()
    if request.args.get("revision") != summary["revision"]:
        raise pack.TransferError("作品或记录已变化，请重新预览", 409)
    title = "".join(c if c.isprintable() and c not in '/\\%?#:*"<>|' else "_" for c in meta["title"])
    # Leave room in the remote filesystem's filename for the revision and suffix.
    title = title.encode("utf-8")[:160].decode("utf-8", "ignore").strip(" .") or "作品"
    name = f"{title}-{summary['revision'][:12]}.wnbook"
    with tempfile.TemporaryFile() as out:
        length = packages.write_export(out, meta, files, summary)
        if length > pack.MAX_BYTES:
            raise pack.TransferError("转移包超过单书容量限制", 413)
        client.save_package(name, out, length)
    return jsonify(name=name, bytes=length)


def file_limit(name):
    return pack.MAX_BYTES if dav.extension(name) == ".wnbook" else dav.MAX_FILE


@bp.post("/api/private-files/<key>/select")
def select(key):
    data = body()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        client = lookup(conn, key)
        path = client.path_parts(data.get("path"))
        if not path or dav.extension(path[-1]) not in client.formats:
            raise dav.DavError("请选择此位置支持的作品格式")
        size = data.get("size")
        if size is not None and (type(size) is not int or not 0 <= size <= file_limit(path[-1])):
            raise dav.DavError("所选文件超过容量限制或长度无效", 413)
        tag = data.get("etag", "")
        if tag != dav.strong_tag(tag):
            raise dav.DavError("文件版本无效")
        collect(conn)
        if conn.execute("SELECT count(*) FROM transfers WHERE state != 'imported'").fetchone()[0] >= 8:
            raise dav.DavError("已有暂存文件，请取消或完成后重试", 429)
        token = uuid4().hex
        conn.execute("INSERT INTO transfers VALUES(?,?,?,?,?,'selected',NULL,?)",
                     (token, key, json.dumps(path), tag, size, time.time() + TTL))
    return jsonify(token=token), 201


def transfer(conn, token):
    row = conn.execute("SELECT * FROM transfers WHERE id=? AND expires>=?", (token, time.time())).fetchone()
    if not row:
        raise dav.DavError("取回已取消或已过期，请重新选择", 410)
    return row


@contextmanager
def track_socket(token, sock):
    with _socket_lock:
        _active_sockets[token] = sock
    try:
        # Cancellation may have committed while the TCP connection was opening.
        with db() as conn:
            transfer(conn, token)
        yield
    finally:
        with _socket_lock:
            _active_sockets.pop(token, None)


def interrupt(token):
    with _socket_lock:
        sock = _active_sockets.get(token)
        if sock is not None:
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)


@bp.post("/api/private-files/transfers/<token>/fetch")
def fetch(token):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = transfer(conn, token)
        if row["state"] != "selected":
            raise dav.DavError("当前取回已开始，请重新核对状态", 409)
        client = lookup(conn, row["root"])
        path = json.loads(row["path"])
        package = dav.extension(path[-1]) == ".wnbook"
        timeout = 1800 if package else 120
        conn.execute("UPDATE transfers SET state='loading',expires=? WHERE id=?", (time.time() + timeout + TTL, token))
        output = staged(token).open("xb")
    review = None
    try:
        with output, client.request("GET", path, row["etag"],
                                    monitor=lambda sock: track_socket(token, sock)) as res:
            if row["etag"] and res.getheader("ETag") != row["etag"]:
                raise dav.DavError("文件版本与目录不符，请刷新目录", 409)
            if row["size"] is None and res.getheader("Content-Length") is None and not res.chunked:
                raise dav.DavError("服务器未提供可核对的文件边界，请检查 DAV 服务", 502)
            media = res.getheader("Content-Type", "").partition(";")[0].strip().lower()
            if media in ("text/html", "application/xhtml+xml"):
                raise dav.DavError("服务器返回了网页，请检查文件权限", 422)
            last_check = 0
            with db() as watch:
                for chunk in dav.blocks(res, file_limit(path[-1]), timeout):
                    if time.monotonic() - last_check >= .15:
                        transfer(watch, token)
                        last_check = time.monotonic()
                    output.write(chunk)
            size = output.tell()
            if not size or row["size"] is not None and size != row["size"]:
                raise dav.DavError("文件为空或与所选版本长度不符，请刷新目录", 409)
        if package:
            with staged(token).open("rb") as stream:
                review = packages.stage_package(stream)
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            transfer(conn, token)
            conn.execute("UPDATE transfers SET state=?,result=?,expires=? WHERE id=?",
                         ("reviewed" if review else "ready", json.dumps(review), time.time() + TTL, token))
        if review:
            staged(token).unlink(missing_ok=True)
        return jsonify(bytes=size, review=review)
    except Exception:
        if review:
            release(review["token"])
        with db() as conn:
            conn.execute("BEGIN IMMEDIATE")
            transfer(conn, token)
            discard(conn, "id=?", (token,))
        raise


@bp.post("/api/private-files/transfers/<token>/cancel")
def cancel(token):
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM transfers WHERE id=? AND state='imported'", (token,)).fetchone():
            raise dav.DavError("此文件已经加入书架", 409)
        discard(conn, "id=?", (token,))
    interrupt(token)
    return jsonify(ok=True)


@bp.post("/api/private-files/transfers/<token>/import")
def publish(token):
    from server import manga_api, novel_api
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = transfer(conn, token)
        if row["state"] == "imported":
            return jsonify(json.loads(row["result"]))
        if row["state"] == "reviewed":
            review = json.loads(row["result"])
            result = packages.commit_package(review["token"], body().get("revision"))
            result["created"] = review["status"] == "new"
            conn.execute("UPDATE transfers SET state='imported',result=? WHERE id=?", (json.dumps(result), token))
            return jsonify(result)
        if row["state"] != "ready":
            raise dav.DavError("请先取回完整文件", 409)
        source = "smb" if conn.execute("SELECT 1 FROM smb_roots WHERE root=?", (row["root"],)).fetchone() else (
            "s3" if conn.execute("SELECT 1 FROM s3_roots WHERE root=?", (row["root"],)).fetchone() else "webdav")
        name = json.loads(row["path"])[-1]
        with staged(token).open("rb") as stream:
            if stream.read(512).lstrip().lower().startswith((b"<!doctype html", b"<html")):
                raise dav.DavError("取回的是网页，请重新选择作品", 422)
            stream.seek(0)
            if dav.extension(name) == ".cbz":
                response = make_response(manga_api.import_cbz_stream(name, stream, tag_source=source))
                if response.status_code >= 400:
                    return response
                result = response.get_json()
            else:
                try:
                    result = dict(ok=True, **import_local_novel(novel_api.BOOKS_DIR, name, stream, tag_source=source))
                except ValueError as exc:
                    raise dav.DavError(str(exc), 422) from exc
        conn.execute("UPDATE transfers SET state='imported',result=? WHERE id=?", (json.dumps(result), token))
    staged(token).unlink(missing_ok=True)
    return jsonify(result)
