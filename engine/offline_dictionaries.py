"""Transactional per-library dictionary index, also readable by Android without WSGI."""

from contextlib import closing, contextmanager
from pathlib import Path
import re
import sqlite3

from . import stardict
from .stardict import DictionaryError


FILE = "offline-dictionaries.sqlite3"
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS dictionaries(id TEXT PRIMARY KEY,name TEXT NOT NULL,word_count INTEGER NOT NULL,synonym_count INTEGER NOT NULL)",
    "CREATE TABLE IF NOT EXISTS entries(dict_id TEXT REFERENCES dictionaries(id) ON DELETE CASCADE,ordinal INTEGER,word TEXT NOT NULL,definition TEXT NOT NULL,PRIMARY KEY(dict_id,ordinal)) WITHOUT ROWID",
    "CREATE TABLE IF NOT EXISTS terms(term TEXT,dict_id TEXT,ordinal INTEGER,PRIMARY KEY(term,dict_id,ordinal),FOREIGN KEY(dict_id,ordinal) REFERENCES entries(dict_id,ordinal) ON DELETE CASCADE) WITHOUT ROWID",
    "CREATE INDEX IF NOT EXISTS dictionary_terms_by_entry ON terms(dict_id,ordinal)",
)


@contextmanager
def database(directory, write=False):
    with closing(sqlite3.connect(Path(directory) / FILE, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version == 0:
            db.execute("BEGIN IMMEDIATE")
            for statement in SCHEMA:
                db.execute(statement)
            db.execute("PRAGMA user_version=1")
            db.commit()
        elif version != 1:
            raise DictionaryError("词典索引版本不兼容", 503)
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def install(directory, files):
    try:
        with stardict.components(files) as (ident, streams, sizes):
            info, sequence, layout = stardict.metadata(streams["ifo"].read(), sizes)
            info["id"] = ident
            with database(directory, True) as db:
                if db.execute("SELECT 1 FROM dictionaries WHERE id=?", (ident,)).fetchone():
                    return info, False
                db.execute(
                    "INSERT INTO dictionaries VALUES(:id,:name,:word_count,:synonym_count)", info
                )
                stardict.populate(db, ident, streams, sizes, info, sequence, layout)
        return info, True
    except UnicodeError as exc:
        raise DictionaryError("词典文字必须是有效 UTF-8") from exc


def valid_id(ident):
    if not re.fullmatch("[0-9a-f]{64}", ident):
        raise DictionaryError("词典标识无效")
    return ident


def require(db, ident):
    if not db.execute("SELECT 1 FROM dictionaries WHERE id=?", (valid_id(ident),)).fetchone():
        raise DictionaryError("这部词典已移除", 404)


def lookup(db, query, ident, offset):
    query = query.strip()
    if not 1 <= len(query) <= 255:
        raise DictionaryError("请选取 1 至 255 个字符")
    sql = """SELECT d.id AS dictionary_id,d.name AS dictionary_name,e.ordinal,e.word,e.definition
             FROM terms t JOIN entries e USING(dict_id,ordinal) JOIN dictionaries d ON d.id=t.dict_id
             WHERE t.term=?"""
    args = [stardict.normalize(query)]
    if ident is not None:
        require(db, ident)
        sql += " AND d.id=?"
        args.append(ident)
    rows = list(db.execute(sql + " ORDER BY d.name,d.id,e.ordinal LIMIT 21 OFFSET ?", [*args, offset]))
    return dict(
        query=query,
        results=[dict(row) for row in rows[:20]],
        next_offset=offset + 20 if len(rows) > 20 else None,
    )


def export_page(db, ident, offset):
    require(db, ident)
    entries = []
    size = 0
    for row in db.execute(
        "SELECT ordinal,word,definition FROM entries WHERE dict_id=? AND ordinal>=? ORDER BY ordinal LIMIT 257",
        (ident, offset),
    ):
        if len(entries) == 256 or size >= 512 * 1024:
            return dict(entries=entries, next_offset=row["ordinal"])
        item = dict(row)
        item["terms"] = [
            r[0]
            for r in db.execute(
                "SELECT term FROM terms WHERE dict_id=? AND ordinal=?", (ident, row["ordinal"])
            )
        ]
        entries.append(item)
        size += len(item["definition"]) + sum(map(len, item["terms"]))
    return dict(entries=entries, next_offset=None)
