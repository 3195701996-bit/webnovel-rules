"""Device cursors over confirmed additions in committed favorite catalog snapshots."""
import hashlib
import json
import logging
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from server import manga_inbox


class ExpiredCursor(ValueError):
    pass


def database_path(favorite_file):
    return Path(favorite_file).parent / "_notification_cursors.sqlite3"


def local_epoch(favorite_file):
    """A device has to request a starting cursor before checks record notification candidates."""
    path = database_path(favorite_file)
    try:
        if path.is_file():
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                if db.execute("select 1 from sqlite_master where name='generation'").fetchone():
                    row = db.execute("select epoch from generation").fetchone()
                    return row[0] if row else None
    except (OSError, sqlite3.Error) as exc:
        # The inbox and auto-download do not depend on this optional device ledger.
        logging.getLogger(__name__).warning("无法读取本机通知记录：%s", type(exc).__name__)
    return None


def _sync(db, favorite_file, favorites, epoch):
    """Keep sequence numbers through renames, catalog reordering and favorite undo."""
    db.execute("create temp table current (sub text primary key)")
    for sub, book in favorites.items():
        db.execute("insert into current values (?)", (sub,))
        path = manga_inbox.snapshot_path(favorite_file, book["identity_source"], book["comic_id"], book["subscription"])
        revision = manga_inbox.file_revision(path)
        committed = book["revision"]
        stamp = json.dumps([revision, committed])
        if db.execute("select 1 from catalogs where sub=? and stamp=?", (sub, stamp)).fetchone():
            continue
        snapshot = manga_inbox.load_snapshot(path, book["subscription"]) if revision else {}
        if snapshot and snapshot.get("notification_revision") != committed:
            # The snapshot write precedes the favorite record's atomic commit.
            # Keep the last committed projection if the second write has not succeeded.
            continue
        db.execute("update events set visible=0 where sub=? and visible=1", (sub,))
        eligible = manga_inbox.notification_ids(snapshot, epoch)
        for idx, row in enumerate(snapshot.get("chapters", [])):
            chapter_id = row["id"]
            event = snapshot["added"].get(chapter_id)
            if chapter_id not in eligible or not event or event[0] != "new":
                continue
            identity = ([sub, snapshot["release_revision"], row["release_slot"]]
                        if row.get("release_slot") else [sub, chapter_id])
            event_id = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()
            db.execute("""insert into events(event_id,sub,chapter_id,label,idx,visible)
                          values (?,?,?,?,?,1) on conflict(event_id) do update set
                          chapter_id=excluded.chapter_id,label=excluded.label,idx=excluded.idx,visible=1""",
                       (event_id, sub, chapter_id, row["name"] or chapter_id, idx))
        db.execute("insert or replace into catalogs values (?,?)", (sub, stamp))


def feed(favorite_file, load_favorites, after, limit):
    directory = Path(favorite_file).parent
    directory.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database_path(favorite_file), timeout=10)) as db, db:
        db.execute("begin immediate")
        db.execute("create table if not exists generation (epoch text primary key)")
        db.execute("create table if not exists catalogs (sub text primary key, stamp text not null)")
        db.execute("""create table if not exists events (seq integer primary key, event_id text unique,
                   sub text, chapter_id text, label text, idx integer, visible integer not null)""")
        db.execute("create index if not exists events_by_subscription on events(sub, visible)")
        row = db.execute("select epoch from generation").fetchone()
        epoch = row[0] if row else uuid.uuid4().hex
        if not row:
            db.execute("insert into generation values (?)", (epoch,))
        # Read the current memberships inside the transaction. Concurrent readers cannot
        # replay an older catalog over a newer projection.
        favorites = load_favorites()
        _sync(db, favorite_file, favorites, epoch)
        head = db.execute("select coalesce(max(seq),0) from events").fetchone()[0]
        items = []
        more = False
        next_seq = head
        if after is not None:
            generation, seq = after
            if generation != epoch or seq > head:
                raise ExpiredCursor("本地通知记录已更换，请重新建立起点")
            rows = db.execute("""select seq,event_id,sub,chapter_id,label,idx from events
                              where seq>? and visible=1 and sub in (select sub from current)
                              order by seq limit ?""", (seq, limit + 1)).fetchall()
            more = len(rows) > limit
            for number, event_id, sub, chapter, label, idx in rows[:limit]:
                book = favorites[sub]
                items.append(dict(source=book["source"], comic_id=book["comic_id"], title=book["title"],
                                  event_id=event_id, chapter_id=chapter, label=label, index=idx,
                                  cursor=f"{epoch}.{number}"))
            if more:
                next_seq = rows[limit - 1][0]
        return dict(ok=True, items=items, cursor=f"{epoch}.{next_seq}", has_more=more)
