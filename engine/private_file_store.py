"""Device-owned file connections and immutable-version comic catalog records."""
from contextlib import closing, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3

from .private_dav import DavError


@contextmanager
def database(data_dir):
    folder = Path(data_dir) / "private-dav"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "connections.sqlite3"
    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(path, timeout=15)) as conn, conn:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute("CREATE TABLE IF NOT EXISTS roots(id TEXT PRIMARY KEY,name TEXT NOT NULL,"
                     "url TEXT NOT NULL,username TEXT NOT NULL,password TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS transfers(id TEXT PRIMARY KEY,root TEXT NOT NULL,"
                     "path TEXT NOT NULL,etag TEXT NOT NULL,size INTEGER,state TEXT NOT NULL,"
                     "result TEXT,expires REAL NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS s3_roots(root TEXT PRIMARY KEY,bucket TEXT NOT NULL,"
                     "prefix TEXT NOT NULL,region TEXT NOT NULL,session TEXT NOT NULL)")
        conn.execute("CREATE TABLE IF NOT EXISTS smb_roots(root TEXT PRIMARY KEY)")
        conn.execute("CREATE TABLE IF NOT EXISTS comic_books(id TEXT PRIMARY KEY,root TEXT NOT NULL,"
                     "path TEXT NOT NULL,etag TEXT NOT NULL,size INTEGER NOT NULL,catalog TEXT NOT NULL)")
        yield conn


def location(conn, key):
    from . import private_dav, private_s3, private_smb
    row = conn.execute("SELECT * FROM roots WHERE id=?", (key,)).fetchone()
    if not row:
        raise DavError("位置已移除；已缓存的页仍可阅读，未缓存页需重新连接", 404)
    extra = conn.execute("SELECT * FROM s3_roots WHERE root=?", (key,)).fetchone()
    if extra:
        return private_s3.Directory(row["url"], row["username"], row["password"], extra["bucket"],
                                    extra["prefix"], extra["region"], extra["session"])
    cls = private_smb.Directory if conn.execute("SELECT 1 FROM smb_roots WHERE root=?", (key,)).fetchone() else private_dav.Directory
    return cls(row["url"], row["username"], row["password"])


def add_comic(data_dir, root, path, etag, size):
    from . import private_comic, private_dav
    from .remote_file import MAX_ARCHIVE
    if not etag or etag != private_dav.strong_tag(etag):
        raise DavError("逐页阅读需要可核对的文件版本，请刷新目录", 409)
    if type(size) is not int or not 0 < size <= MAX_ARCHIVE:
        raise DavError("逐页画册长度无效或超过 1 GiB", 413)
    with database(data_dir) as conn:
        client = location(conn, root)
    path = client.path_parts(path)
    if not path or private_dav.extension(path[-1]) != ".cbz":
        raise DavError("逐页阅读请选择 CBZ 画册")
    if not hasattr(client, "open_random"):
        raise DavError("此位置暂未接入逐页读取，可先取回整本", 409)
    catalog = private_comic.catalog(client, path, etag, size)
    encoded = json.dumps([root, path, etag, size], ensure_ascii=False)
    ident = hashlib.sha256(encoded.encode()).hexdigest()
    with database(data_dir) as conn:
        conn.execute("BEGIN IMMEDIATE")
        location(conn, root)  # Forgetting a location during network I/O wins.
        conn.execute("INSERT INTO comic_books VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET catalog=excluded.catalog",
                     (ident, root, json.dumps(path), etag, size, json.dumps(catalog)))
    return dict(id=ident, source="private_cbz", **catalog)


def comic(data_dir, ident):
    if not isinstance(ident, str) or not re.fullmatch(r"[0-9a-f]{64}", ident):
        raise DavError("私有画册标识无效", 404)
    with database(data_dir) as conn:
        row = conn.execute("SELECT * FROM comic_books WHERE id=?", (ident,)).fetchone()
    if row is None:
        raise DavError("画册尚未添加，请从私有目录重新打开", 404)
    result = dict(row)
    try:
        result["path"], result["catalog"] = json.loads(row["path"]), json.loads(row["catalog"])
        if (not isinstance(result["path"], list) or not isinstance(result["catalog"], dict)
                or not isinstance(result["catalog"].get("chapters"), list)):
            raise ValueError()
    except (ValueError, TypeError):
        raise DavError("画册目录记录无法读取，请从私有目录重新打开", 409) from None
    return result
