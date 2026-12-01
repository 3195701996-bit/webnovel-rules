"""Replay offline pages only to the Komga account and series that supplied them."""

import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager

from engine.manga.position import history_page
from engine.komga_client import KomgaClient, KomgaError, _database, item_id, split_work

_guard = threading.Lock()
_workers = {}


@contextmanager
def _positions(directory):
    with _database(directory) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS positions (
            connection TEXT NOT NULL, book TEXT NOT NULL, series TEXT NOT NULL,
            page INTEGER NOT NULL, revision TEXT NOT NULL, pending INTEGER NOT NULL, changed REAL NOT NULL,
            PRIMARY KEY(connection, book))""")
        db.execute("""CREATE TABLE IF NOT EXISTS progress_leases (
            connection TEXT PRIMARY KEY, owner TEXT NOT NULL, expires REAL NOT NULL)""")
        yield db


def record(directory, comic, book, position, stamp):
    connection, series = split_work(comic)
    item_id(book)
    page = history_page(position)
    if not page:
        return
    with _positions(directory) as db:
        db.execute(
            """INSERT INTO positions(connection,book,series,page,revision,pending,changed) VALUES(?,?,?,?,?,1,?)
            ON CONFLICT(connection,book) DO UPDATE SET series=excluded.series,page=excluded.page,changed=excluded.changed,
            revision=CASE WHEN positions.page=excluded.page AND positions.series=excluded.series
                          THEN positions.revision ELSE excluded.revision END,
            pending=CASE WHEN positions.page=excluded.page AND positions.series=excluded.series
                         THEN positions.pending ELSE 1 END
            WHERE excluded.changed>=positions.changed""",
            (connection, book, series, page, uuid.uuid4().hex, stamp),
        )
    kick(directory, connection)


def pending_count(directory, connection):
    with _positions(directory) as db:
        return db.execute(
            "SELECT COUNT(*) FROM positions WHERE connection=? AND pending=1",
            (item_id(connection),),
        ).fetchone()[0]


def flush(directory, connection):
    """Read back current server state before writing, including after an ambiguous acknowledgement."""
    token = uuid.uuid4().hex
    with _positions(directory) as db:
        if not db.execute(
            "SELECT 1 FROM positions WHERE connection=? AND pending=1 LIMIT 1",
            (connection,),
        ).fetchone():
            return
        acquired = db.execute(
            """INSERT INTO progress_leases VALUES(?,?,?)
            ON CONFLICT(connection) DO UPDATE SET owner=excluded.owner,expires=excluded.expires
            WHERE progress_leases.expires<=?""",
            (connection, token, time.time() + 90, time.time()),
        ).rowcount
    if not acquired:
        return
    try:
        client = KomgaClient.from_store(directory, connection)
        if client.account()[0] != connection:
            raise KomgaError("服务器返回了其他账号，原账号的进度仍在本机。", 409)
        after = ""
        problem = None
        while True:
            with _positions(directory) as db:
                renewed = db.execute(
                    "UPDATE progress_leases SET expires=? WHERE connection=? AND owner=?",
                    (time.time() + 90, connection, token),
                ).rowcount
                if not renewed:
                    return
                row = db.execute(
                    """SELECT book,series,page,revision FROM positions WHERE connection=?
                    AND pending=1 AND book>? ORDER BY book LIMIT 1""",
                    (connection, after),
                ).fetchone()
            if not row:
                break
            after = row["book"]
            try:
                _send_position(directory, client, connection, row)
            except KomgaError as error:
                if error.status not in (404, 409):
                    raise
                problem = error
                continue
            with _positions(directory) as db:
                db.execute(
                    "UPDATE positions SET pending=0 WHERE connection=? AND book=? AND revision=? "
                    "AND EXISTS(SELECT 1 FROM connections WHERE id=?)",
                    (connection, row["book"], row["revision"], connection),
                )
        if problem:
            raise problem
    finally:
        with _positions(directory) as db:
            db.execute(
                "DELETE FROM progress_leases WHERE connection=? AND owner=?",
                (connection, token),
            )


def _send_position(directory, client, connection, row):
    book = client.get_json("books/" + row["book"])
    if (
        not isinstance(book, dict)
        or book.get("id") != row["book"]
        or book.get("seriesId") != row["series"]
    ):
        raise KomgaError("原册的系列标识已变化，进度留在本机。", 409)
    media = book.get("media")
    total = media.get("pagesCount") if isinstance(media, dict) else None
    page = row["page"]
    if type(total) != int or not 1 <= page <= total:
        raise KomgaError("原册页数已变化，请核对本地阅读位置。", 409)
    remote = book.get("readProgress") or {}
    if not isinstance(remote, dict):
        raise KomgaError("家庭书库的阅读记录格式异常。", 502)
    completed = page == total
    if (
        remote.get("completed") is True
        if completed
        else remote.get("page") == page and not remote.get("completed")
    ):
        return
    with _positions(directory) as db:
        current = db.execute(
            """SELECT 1 FROM positions WHERE connection=? AND book=? AND revision=?
            AND EXISTS(SELECT 1 FROM connections WHERE id=?)""",
            (connection, row["book"], row["revision"], connection),
        ).fetchone()
    if current:
        client.set_page(row["book"], page, completed)


def kick(directory, connection):
    """Coalesce position changes. Reopening this account also retries a failed sync."""
    key = (str(directory), connection)
    with _guard:
        if key in _workers:
            _workers[key] = True
            return
        _workers[key] = False

    def run():
        try:
            while True:
                try:
                    flush(directory, connection)
                except (KomgaError, OSError, sqlite3.Error):
                    pass  # Kept on disk for reconnect or explicit retry.
                with _guard:
                    if not _workers[key]:
                        del _workers[key]
                        return
                    _workers[key] = False
        except BaseException:
            with _guard:
                _workers.pop(key, None)
            raise

    worker = threading.Timer(0.5, run)
    worker.daemon = True
    worker.start()
