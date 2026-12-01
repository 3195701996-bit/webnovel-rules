"""Durable, exact editions for user-confirmed cache cleaning batches."""
import hashlib
import re
import sqlite3
import uuid
import zlib
from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from .app_utils import atomic_write_text, cache_key_of, text_write_lock
from .cleaning_rules import ReviewError

_SCHEMA = """
    CREATE TABLE IF NOT EXISTS batch(id TEXT PRIMARY KEY, created_at TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS pending_txt(batch TEXT PRIMARY KEY, error TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS edition(sha TEXT PRIMARY KEY, contents BLOB NOT NULL);
    CREATE TABLE IF NOT EXISTS chapter(
        batch TEXT NOT NULL, id TEXT NOT NULL, position INTEGER NOT NULL, name TEXT NOT NULL,
        before_sha256 TEXT NOT NULL, after_sha256 TEXT NOT NULL, phase TEXT NOT NULL,
        error TEXT NOT NULL DEFAULT '', PRIMARY KEY(batch,id));
"""


@contextmanager
def store(directory, *, create=False):
    folder = Path(directory) / '.reclean-originals'
    path = folder / 'checkpoints.sqlite3'
    if folder.is_symlink() or any(Path(str(path) + ext).is_symlink() for ext in ('', '-journal', '-wal', '-shm')):
        raise ReviewError('批次存档路径异常', 409)
    if not create and not path.exists():
        yield None
        return
    try:
        if create:
            folder.mkdir(exist_ok=True)
        uri = path.resolve().as_uri() + ('?mode=rwc' if create else '?mode=rw')
        with closing(sqlite3.connect(uri, uri=True)) as db:
            db.row_factory = sqlite3.Row
            if create:
                db.executescript(_SCHEMA)
            yield db
    except sqlite3.Error as exc:
        raise ReviewError('无法读写清洗批次，请检查存储后重试', 503) from exc


def _save_edition(db, text):
    raw = text.encode()
    sha = hashlib.sha256(raw).hexdigest()
    if not db.execute('SELECT 1 FROM edition WHERE sha=?', (sha,)).fetchone():
        db.execute('INSERT INTO edition VALUES (?,?)', (sha, zlib.compress(raw, 1)))
    return sha


def read_edition(db, sha):
    row = db.execute('SELECT contents FROM edition WHERE sha=?', (sha,)).fetchone()
    if row:
        try:
            raw = zlib.decompress(row[0])
            if hashlib.sha256(raw).hexdigest() == sha:
                return raw.decode()
        except (TypeError, UnicodeError, zlib.error):
            pass
    raise ReviewError('批次正文快照缺失或校验失败', 409)


def prepare(db, editions):
    """Commit every selected preimage and output before the first cache replacement."""
    batch = uuid.uuid4().hex
    with db:
        db.execute('INSERT INTO batch VALUES (?,?)', (batch, datetime.now(timezone.utc).isoformat()))
        for row, before, after in editions:
            db.execute('INSERT INTO chapter VALUES (?,?,?,?,?,?,?,?)',
                       (batch, row['id'], row['index'], row['name'], _save_edition(db, before),
                        _save_edition(db, after), 'planned', ''))
    return batch


def mark(db, batch, ident, phase, error=''):
    with db:
        if phase == 'writing':
            db.execute('INSERT OR IGNORE INTO pending_txt(batch) VALUES (?)', (batch,))
        db.execute('UPDATE chapter SET phase=?,error=? WHERE batch=? AND id=?', (phase, error, batch, ident))


def export_result(directory, batch, error):
    with store(directory) as db, db:
        if error:
            db.execute('INSERT OR REPLACE INTO pending_txt VALUES (?,?)', (batch, error))
        else:
            # The merger rebuilt the complete current catalog while its lock was held.
            db.execute('DELETE FROM pending_txt')


def chapters(db, batch):
    info = db and db.execute('SELECT created_at FROM batch WHERE id=?', (batch,)).fetchone()
    if not info:
        raise ReviewError('找不到这次清洗批次，请刷新历史', 404)
    rows = db.execute('SELECT * FROM chapter WHERE batch=? ORDER BY position', (batch,)).fetchall()
    return info['created_at'], rows


def history(directory):
    with store(directory) as db:
        items = [] if db is None else [dict(row) for row in db.execute("""
            SELECT b.id,b.created_at,COUNT(c.id) AS chapter_count FROM batch b
            JOIN chapter c ON c.batch=b.id GROUP BY b.id ORDER BY b.rowid DESC
        """)]
    return {'ok': True, 'items': items}


def diff(directory, batch, ident, page):
    from .cleaning_review import edition_diff

    with store(directory) as db:
        row = db and db.execute('SELECT * FROM chapter WHERE batch=? AND id=?', (batch, ident)).fetchone()
        if not row:
            raise ReviewError('此批次没有所选章节', 404)
        return edition_diff(read_edition(db, row['before_sha256']), read_edition(db, row['after_sha256']),
                            page, [])


def _inspect(db, record, catalog, selected):
    ident = record['id']
    item = {key: record[key] for key in ('id', 'name', 'before_sha256', 'after_sha256')}
    item.update(index=record['position'], status='conflict', current_sha256='', error='')
    item['write_state'] = {'applied': 'applied', 'planned': 'not_applied',
                           'failed': 'not_applied'}.get(record['phase'], 'unconfirmed')
    path = catalog.get(ident)
    if path is None:
        item['error'] = '章节已移出目录或缓存身份不唯一'
        return item, False
    try:
        with text_write_lock(path):
            if path.is_symlink():
                raise ValueError('章节缓存路径异常')
            current = hashlib.sha256(path.read_bytes()).hexdigest()
            item['current_sha256'] = current
            if record['phase'] in ('planned', 'failed') or (
                    record['phase'] == 'writing' and current == item['before_sha256']):
                item.update(status='not_applied', error=record['error'] or '本批次未完成该章改写')
            elif record['phase'] not in ('writing', 'applied'):
                item.update(status='failed', error='批次写入记录异常')
            elif current == item['before_sha256']:
                item['status'] = 'already_before'
            elif current != item['after_sha256']:
                item['error'] = '当前正文与本批次清洗后版本不同，已保留'
            else:
                item['write_state'] = 'applied'
                original = read_edition(db, item['before_sha256'])
                item['status'] = 'ready'
                if selected:
                    with db:
                        db.execute('INSERT OR IGNORE INTO pending_txt(batch) VALUES (?)', (record['batch'],))
                    if record['phase'] == 'writing':
                        # A crash between cache replace and its receipt. Pin the
                        # observed output before replacing it with the preimage.
                        mark(db, record['batch'], ident, 'applied')
                    atomic_write_text(path, original, newline='')
                    item.update(status='already_before', current_sha256=item['before_sha256'])
                    return item, True
    except FileNotFoundError:
        item['error'] = '章节缓存缺失'
    except (ValueError, OSError) as exc:
        item.update(status='failed', error=str(exc))
    return item, False


def detail(directory, catalog, batch, ids=None):
    owners = defaultdict(list)
    for chapter in catalog:
        url = chapter.get('url') if isinstance(chapter, dict) else None
        if isinstance(url, str) and url:
            owners[cache_key_of(url) + '.cache'].append(hashlib.sha256(url.encode()).hexdigest())
    paths = {idents[0]: Path(directory) / filename for filename, idents in owners.items() if len(idents) == 1}
    with store(directory) as db:
        created_at, rows = chapters(db, batch)
        selected = set()
        if ids is not None:
            if (not isinstance(ids, list) or not ids or any(not isinstance(i, str) or
                    not re.fullmatch(r'[0-9a-f]{64}', i) for i in ids)):
                raise ReviewError('请选择此批次中已核对的章节')
            selected = set(ids)
            if not selected <= {row['id'] for row in rows}:
                raise ReviewError('所选章节不属于这次清洗批次', 409)
        items, restored = [], 0
        for row in rows:
            item, changed = _inspect(db, row, paths, row['id'] in selected)
            items.append(item)
            restored += int(changed)
        pending = db.execute('SELECT error FROM pending_txt WHERE batch=?', (batch,)).fetchone()
    result = {'ok': True, 'id': batch, 'created_at': created_at, 'items': items,
              'export_pending': pending is not None, 'export_error': pending['error'] if pending else ''}
    if ids is not None:
        result['restored'] = restored
    return result
