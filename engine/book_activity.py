"""Per-edition dated evidence. Queries never initialize the ledger or update a cursor."""
import base64
from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import time

from engine.reading_stats import StatsError, zone


class ActivityError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def millis():
    return time.time_ns() // 1_000_000


def valid_ms(n):
    return type(n) is int and 0 < n < 253402214400000


def seconds(value):
    if type(value) not in (int, float) or not 0 < value < 253402214400:
        return None
    at = int(value * 1000)
    return at if valid_ms(at) else None


def legacy_local(value):
    # Older download records stored server wall time only. An ambiguous or
    # nonexistent DST wall time cannot prove a unique instant.
    try:
        wall = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
        dates = {wall.replace(fold=fold).timestamp() for fold in (0, 1)}
        valid = [v for v in dates if datetime.fromtimestamp(v) == wall]
        return seconds(valid[0]) if len(valid) == 1 else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def work_identity(work):
    return json.dumps([work["kind"], work["source"], work["key"]], ensure_ascii=False, separators=(",", ":"))


LABEL = {"added": "加入书库", "download": "最近一次下载入库", "progress": "最近保存进度",
         "session": "开始阅读", "reread": "从头重读", "annotation": "写下划线或批注", "bookmark": "添加书签"}


class Page:
    def __init__(self, work, order, timezone, limit, cursor):
        self.work = work_identity(work)
        self.prefix = sha256(self.work.encode()).hexdigest() + ":"
        if order not in ("asc", "desc") or not re.fullmatch(r"[0-9]{1,3}", limit) or not 1 <= int(limit) <= 100:
            raise ActivityError("排序或每页条数无效")
        self.limit, self.desc = int(limit), order == "desc"
        self.direction = "DESC" if self.desc else "ASC"
        try:
            self.tz = zone(timezone)
        except StatsError as exc:
            raise ActivityError(str(exc)) from exc
        self.scope = [self.prefix, order, timezone]
        self.after = None
        if cursor:
            try:
                if len(cursor) > 1024:
                    raise ValueError
                scope, ms, ident = json.loads(base64.b64decode(cursor, altchars=b"-_", validate=True))
                if scope != self.scope or not valid_ms(ms) or not isinstance(ident, str) or not ident.startswith(self.prefix):
                    raise ValueError
                self.after = (ms, ident)
            except (ValueError, TypeError, RecursionError):
                raise ActivityError("游标无效或与本次查询不符") from None
        self.events = []
        self.title = ""

    def add(self, kind, suffix, at, detail=""):
        if valid_ms(at):
            ident = self.prefix + kind + ":" + suffix
            if not self.after or (self.desc and (at, ident) < self.after) or (not self.desc and (at, ident) > self.after):
                self.events.append(dict(id=ident, type=kind, at_ms=at, label=LABEL[kind], detail=detail))

    def window(self, namespace):
        # Each source's SQL index orders the timestamp and its own stable suffix.
        if not self.after:
            return "", ()
        at, full = self.after
        prefix = self.prefix + namespace + ":"
        op = "<" if self.desc else ">"
        if full.startswith(prefix):
            return f" AND (at_ms,id) {op} (?,?)", (at, full[len(prefix):])
        include_equal = prefix < full if self.desc else prefix > full
        return f" AND at_ms {op}{'=' if include_equal else ''} ?", (at,)

    def result(self):
        rows = sorted(self.events, key=lambda e: (e["at_ms"], e["id"]), reverse=self.desc)
        page = rows[:self.limit]
        cursor = None
        if len(rows) > self.limit:
            last = page[-1]
            cursor = base64.urlsafe_b64encode(json.dumps([self.scope, last["at_ms"], last["id"]]).encode()).decode()
        for event in page:
            event["day"] = datetime.fromtimestamp(event["at_ms"] / 1000, self.tz).date().isoformat()
        return dict(events=page, next_cursor=cursor, empty_reason="no_dated_evidence" if not page and not self.after else None)


LEDGER = "book-activity.sqlite3"


def record(directory, work, session_id, at, mode):
    if (not isinstance(session_id, str) or not re.fullmatch(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", session_id)
            or not valid_ms(at) or at > millis() + 300000 or mode not in ("read", "reread")):
        raise ActivityError("会话标识、发生时间或阅读方式无效")
    ident, kind = session_id.lower(), "session" if mode == "read" else "reread"
    values = (work_identity(work), kind, at)
    with closing(sqlite3.connect(Path(directory) / LEDGER, timeout=8)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, work TEXT, kind TEXT, at_ms INTEGER)")
        db.execute("CREATE INDEX IF NOT EXISTS session_page ON sessions(work,kind,at_ms,id)")
        if not db.execute("INSERT OR IGNORE INTO sessions VALUES(?,?,?,?)", (ident, *values)).rowcount:
            if db.execute("SELECT work,kind,at_ms FROM sessions WHERE id=?", (ident,)).fetchone() != values:
                raise ActivityError("会话标识已用于另一条活动", 409)


def read_sessions(directory, page):
    path = Path(directory) / LEDGER
    if not path.exists():
        return
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        # A concurrent first writer can have created the SQLite file while its
        # schema and first event are still uncommitted. This snapshot is empty.
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' LIMIT 1").fetchone():
            return
        for kind in ("session", "reread"):
            clause, args = page.window(kind)
            rows = db.execute("SELECT id,at_ms FROM sessions WHERE work=? AND kind=?" + clause +
                              f" ORDER BY at_ms {page.direction},id {page.direction} LIMIT ?",
                              (page.work, kind, *args, page.limit + 1))
            for ident, at in rows:
                page.add(kind, ident, at)
