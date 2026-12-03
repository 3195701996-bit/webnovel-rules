"""Opt-in publisher recordings. An edition and its playhead belong to one feed episode."""
import hashlib
import json
import os
import sqlite3
import time
from uuid import uuid4

import requests
from flask import Blueprint, jsonify, request
from urllib3.exceptions import HTTPError

from engine import audiobook_media, opds
from engine.urlsec import DNSResolveUnavailable, PinUnavailable
from server import audiobooks

bp = Blueprint("enclosures", __name__)
HAS_AUDIO = """(EXISTS(SELECT 1 FROM rss_enclosures e WHERE e.feed=articles.feed AND e.id=articles.id)
                OR EXISTS(SELECT 1 FROM rss_audio_editions v WHERE v.feed=articles.feed AND v.id=articles.id))"""


def migrate(db):
    db.execute("""CREATE TABLE IF NOT EXISTS rss_enclosures(feed TEXT, id TEXT, url TEXT NOT NULL,
                  format TEXT NOT NULL, size INTEGER, revision TEXT NOT NULL, PRIMARY KEY(feed,id),
                  FOREIGN KEY(feed,id) REFERENCES articles(feed,id) ON DELETE CASCADE) WITHOUT ROWID""")
    db.execute("""CREATE TABLE IF NOT EXISTS rss_audio_editions(feed TEXT, id TEXT, book TEXT, revision TEXT NOT NULL,
                  PRIMARY KEY(feed,id,book), FOREIGN KEY(feed,id) REFERENCES articles(feed,id) ON DELETE CASCADE)
                  WITHOUT ROWID""")


def store_declarations(db, fid, items):
    for row in items:
        key = (fid, row["id"])
        item = row.get("enclosure")
        if not item:
            db.execute("DELETE FROM rss_enclosures WHERE feed=? AND id=?", key)
            continue
        revision = hashlib.sha256(json.dumps([item["url"], item["format"], item["size"]]).encode()).hexdigest()
        db.execute("""INSERT INTO rss_enclosures VALUES(?,?,?,?,?,?) ON CONFLICT(feed,id) DO UPDATE SET
                      url=excluded.url,format=excluded.format,size=excluded.size,revision=excluded.revision
                      WHERE revision!=excluded.revision""", (*key, item["url"], item["format"], item["size"], revision))


class AudioError(ValueError):
    def __init__(self, message, status):
        super().__init__(message)
        self.status = status


@bp.errorhandler(AudioError)
def failure(exc):
    return jsonify(error=str(exc)), exc.status


@bp.errorhandler(OSError)
@bp.errorhandler(sqlite3.Error)
def storage_error(_exc):
    return jsonify(error="本地音频存储不可用，请检查本地空间后重试"), 503


def _article(db, key):
    row = db.execute("""SELECT a.title,e.url,e.format,e.size,e.revision FROM articles a
                        LEFT JOIN rss_enclosures e USING(feed,id) WHERE a.feed=? AND a.id=?
                        AND NOT EXISTS (SELECT 1 FROM rss_issue_exclusions x
                                        WHERE x.feed=a.feed AND x.id IN ('',a.id))""", key).fetchone()
    if not row:
        raise AudioError("分集已移除或不可用", 404)
    return row


def _attach(db):
    db.execute("ATTACH DATABASE ? AS audio_shelf", (str(audiobooks.directory() / "shelf.sqlite3"),))


def _description(db, key, row):
    editions = []
    saved = db.execute("SELECT 1 FROM rss_audio_editions WHERE feed=? AND id=? LIMIT 1", key).fetchone()
    if saved and (audiobooks.directory() / "shelf.sqlite3").is_file():
        _attach(db)
        for v in db.execute("""SELECT b.*,v.revision AS enclosure_revision FROM rss_audio_editions v
                               JOIN audio_shelf.books b ON b.id=v.book WHERE v.feed=? AND v.id=?
                               ORDER BY b.imported DESC,b.id""", key):
            book = audiobooks.model(v)
            editions.append({k: book[k] for k in ("id", "size", "format", "duration_ms", "position_ms")} |
                            {"revision": v["enclosure_revision"]})
    current = {k: row[k] for k in ("size", "format", "revision")} if row["url"] else None
    changed = bool(current and editions and all(v["revision"] != current["revision"] for v in editions))
    return {"current": current, "editions": editions, "changed": changed}


def _fetch_audio(temp, row, budget):
    with temp.open("x+b") as out:
        try:
            with opds.resource(row["url"], budget, 300, output_file=out,
                               validate_url=opds.require_available_acquisition) as (_, _, stream):
                digest = hashlib.file_digest(stream, "sha256").hexdigest()
        except opds.ResourceTooLarge as exc:
            raise AudioError("音频实际大小超过本集下载上限", 413) from exc
        except ValueError as exc:
            raise AudioError("音频地址不可读取", 422) from exc
        except (requests.RequestException, HTTPError, opds.CatalogUnavailable, DNSResolveUnavailable, PinUnavailable) as exc:
            raise AudioError("无法获取出版方音频，可稍后重试", 502) from exc
        out.flush()
        os.fsync(out.fileno())
    size = temp.stat().st_size
    if row["size"] and size != row["size"]:
        raise AudioError("音频大小与订阅声明不符，请刷新订阅后核对", 409)
    try:
        _, duration, chapters = audiobook_media.inspect(temp, row["format"])
    except ValueError as exc:
        raise AudioError("附件不是可播放的 MP3 或 M4B 文件", 422) from exc
    return digest, size, duration, chapters


@bp.route("/api/rss/<fid>/entries/<eid>/audio", methods=["GET", "POST"])
def episode(fid, eid):
    from server.rss_api import _database

    key = (fid, eid)
    with _database() as db:
        row = _article(db, key)
        if request.method == "GET":
            return jsonify(_description(db, key, row))
    data = request.get_json(silent=True)
    if not isinstance(data, dict) or type(data.get("budget_bytes")) is not int:
        raise AudioError("请输入本集的下载上限", 400)
    budget = data["budget_bytes"]
    if not 0 < budget <= audiobooks.LIMIT:
        raise AudioError("下载上限须在 1 字节至 2 GiB 之间", 400)
    if not row["url"] or data.get("revision") != row["revision"]:
        raise AudioError("音频附件已变化，请重新打开本集核对", 409)
    if row["size"] and row["size"] > budget:
        raise AudioError("预计大小超过本集下载上限", 413)
    token = uuid4().hex
    target = audiobooks.blob(token)
    temp = target.with_suffix(".part")
    committed = False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        digest, size, duration, chapters = _fetch_audio(temp, row, budget)
        book = hashlib.sha256(f"rss-audio\0{fid}\0{eid}\0{digest}".encode()).hexdigest()
        # Initialize the existing player catalog before the two-file atomic transaction.
        with audiobooks.catalog(write=True):
            pass
        with _database(write=True) as db:
            current = _article(db, key)
            if current["revision"] != row["revision"]:
                raise AudioError("下载期间附件已变化，请重新核对", 409)
            _attach(db)
            existing = db.execute("SELECT blob FROM audio_shelf.books WHERE id=?", (book,)).fetchone()
            if not existing or not audiobooks.intact(existing["blob"], size):
                meta = {"id": book, "title": current["title"], "filename": "分集录音." + row["format"],
                        "format": row["format"], "size": size, "duration_ms": duration, "chapters": chapters}
                temp.replace(target)
                audiobooks.sync_dir(target.parent)
                db.execute("""INSERT INTO audio_shelf.books(id,blob,meta,imported) VALUES(?,?,?,?)
                              ON CONFLICT(id) DO UPDATE SET blob=excluded.blob""",
                           (book, token, json.dumps(meta, ensure_ascii=False), time.time()))
            db.execute("""INSERT INTO rss_audio_editions VALUES(?,?,?,?) ON CONFLICT(feed,id,book)
                          DO UPDATE SET revision=excluded.revision""", (*key, book, row["revision"]))
        committed = True
        return jsonify(ok=True, id=book, created=not existing)
    finally:
        temp.unlink(missing_ok=True)
        if not committed:
            target.unlink(missing_ok=True)
