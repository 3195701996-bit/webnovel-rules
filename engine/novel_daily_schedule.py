"""Release dates and per-installment read receipts for a local EPUB plan."""
from contextlib import closing
from datetime import date
from pathlib import Path
from uuid import uuid4

from . import novel_daily_plan as daily

PAGE_SIZE = 20


def _date(ordinal):
    if ordinal is None:
        return None
    if not 1 <= ordinal <= date.max.toordinal():
        raise daily.PlanError("份额日期超出日历范围")
    return date.fromordinal(ordinal).isoformat()


def _positive(value, label):
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 12:
        value = int(value)
    if type(value) is not int or not 1 <= value <= 10**12:
        raise daily.PlanError(label + "无效")
    return value


def has_calendar(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='deliveries'").fetchone() is not None


def _legacy_base(plan):
    # Old plans recorded when the first unread portion unlocks, but kept no
    # per-portion completion dates. Leave those historical dates unknown.
    return daily.local_day(plan["ready_on"]).toordinal() - plan["completed"] - 1


def _enable(db, plan):
    base = _legacy_base(plan)
    if plan["completed"] < plan["total"]:
        _date(base + plan["total"])
    db.execute("""CREATE TABLE deliveries (number INTEGER PRIMARY KEY, due INTEGER, was_read INTEGER NOT NULL
                  CHECK(was_read IN (0,1)), CHECK(due IS NOT NULL OR was_read=1))""")
    db.execute("""INSERT INTO deliveries SELECT number, CASE WHEN number > ? THEN ? + number END,
                  number <= ? FROM portions""", (plan["completed"], base, plan["completed"]))
    db.execute("CREATE INDEX delivery_days ON deliveries(was_read, due, number)")
    db.execute("CREATE TABLE calendar_pause (day INTEGER NOT NULL)")


def _first(db):
    return db.execute("SELECT number,due FROM deliveries WHERE was_read=0 ORDER BY due,number LIMIT 1").fetchone()


def _sync_front(db, plan, day):
    # The original daily-plan API describes a contiguous prefix. Advancing
    # past an already-read later issue must not schedule or mark it again.
    first = _first(db)
    plan["completed"] = first["number"] - 1 if first else plan["total"]
    plan["ready_on"] = _date(first["due"]) if first else day.isoformat()
    if not first:
        plan["status"] = "done"


def update_legacy_action(db, plan, day, action):
    """Keep readers using the original controls in sync with the same calendar."""
    if action == "complete":
        db.execute("UPDATE deliveries SET was_read=1 WHERE number=?", (plan["completed"] + 1,))
        _sync_front(db, plan, day)
    elif action == "pause":
        db.execute("INSERT INTO calendar_pause VALUES (?)", (day.toordinal(),))
        plan["status"] = "paused"
    else:
        paused = db.execute("SELECT day FROM calendar_pause").fetchone()
        if paused:
            delta = max(0, day.toordinal() - paused[0])
            last = db.execute("SELECT MAX(due) FROM deliveries WHERE was_read=0 AND due>?", (paused[0],)).fetchone()[0]
            if last is not None:
                _date(last + delta)
                db.execute("UPDATE deliveries SET due=due+? WHERE was_read=0 AND due>?", (delta, paused[0]))
            db.execute("DELETE FROM calendar_pause")
        plan["status"] = "active"
        _sync_front(db, plan, day)


def _summary(db, plan, day, page, enabled):
    today = day.toordinal()
    if enabled:
        first = _first(db)
        unread = first["number"] if first else None
        first_date = _date(first["due"]) if first else None
        read_count = db.execute("SELECT COUNT(*) FROM deliveries WHERE was_read=1").fetchone()[0]
        due_count = db.execute("SELECT COUNT(*) FROM deliveries WHERE was_read=0 AND due<=?", (today,)).fetchone()[0]
    else:
        read_count = plan["completed"]
        unread = read_count + 1 if read_count < plan["total"] else None
        first_date = plan["ready_on"] if unread else None
        base = _legacy_base(plan)
        due_count = max(0, min(plan["total"], today - base) - read_count)

    pages = (plan["total"] + PAGE_SIZE - 1) // PAGE_SIZE
    page = min(page, pages) if page else ((unread or 1) - 1) // PAGE_SIZE + 1
    low = (page - 1) * PAGE_SIZE + 1
    high = low + PAGE_SIZE - 1
    if enabled:
        rows = db.execute("""SELECT number, chars, due, was_read FROM portions JOIN deliveries USING(number)
                             WHERE number BETWEEN ? AND ? ORDER BY number""", (low, high))
    else:
        rows = db.execute("""SELECT number, chars, CASE WHEN number>? THEN ? + number END AS due,
                             number<=? AS was_read FROM portions WHERE number BETWEEN ? AND ? ORDER BY number""",
                          (read_count, base, read_count, low, high))
    active = plan["status"] == "active"
    items = [dict(number=row["number"], chars=row["chars"], due_on=_date(row["due"]), read=bool(row["was_read"]),
                  available=bool(row["was_read"] or (active and row["due"] <= today))) for row in rows]
    return dict(revision=plan["revision"], status=plan["status"], total=plan["total"], read_count=read_count,
                first_unread=unread, next_on=first_date, due_count=due_count if active else 0,
                page=page, pages=pages, items=items, portion=None)


def _selected(db, edition, plan, day, number, enabled):
    if not number or number > plan["total"]:
        raise daily.PlanError("份额编号无效")
    if enabled:
        entry = db.execute("SELECT due, was_read FROM deliveries WHERE number=?", (number,)).fetchone()
        if not entry:
            raise daily.PlanError("日程记录不完整，请检查书库", 409, "unavailable")
        due, was_read = entry
    else:
        was_read = number <= plan["completed"]
        due = _legacy_base(plan) + number
    if not was_read and (plan["status"] != "active" or due > day.toordinal()):
        raise daily.PlanError("这份内容尚未送达", 409, "locked")
    return daily.checked_portion(db, edition, plan["revision"], number), was_read


def schedule(directory, state, day, params, write):
    """The caller holds the book's catalog lock. GET never changes a legacy plan."""
    path = Path(directory) / daily.DATABASE
    if path.is_symlink():
        raise daily.PlanError("本书的阅读计划文件异常", 409, "unavailable")
    imported = state.get("local_import")
    if not isinstance(imported, dict) or imported.get("format") != "epub" or not path.is_file():
        raise daily.PlanError("请先为本地 EPUB 创建每日阅读计划", 409, "ineligible")
    action = params.get("action") if write else None
    if write and action not in ("mark_read", "rewind"):
        raise daily.PlanError("日程操作无效")
    page = _positive(params["page"], "页码") if "page" in params else None
    number = _positive(params["number"], "份额编号") if "number" in params else None
    edition = daily.Edition(path.parent, state)
    with closing(daily._connect(path)) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        plan = daily._read_plan(db)
        rev = plan["revision"]
        if (write or number is not None or "revision" in params) and params.get("revision") != rev:
            raise daily.PlanError("日程已变化，请刷新后再操作", 409, "conflict")
        if edition.signature != plan["edition"]:
            raise daily._changed(rev)
        enabled = has_calendar(db)
        part, was_read = None, False
        if number is not None or action == "mark_read":
            part, was_read = _selected(db, edition, plan, day, number, enabled)
        change = action == "rewind" or (action == "mark_read" and not was_read)
        if change:
            if not enabled:
                _enable(db, plan)
                enabled = True
            if action == "rewind":
                start = daily.local_day(params.get("start_on"))
                if start < day:
                    raise daily.PlanError("请选择今天或之后的日期")
                if plan["status"] != "active":
                    raise daily.PlanError("当前计划无法重排，请刷新后再操作", 409, "conflict")
                first = _first(db)
                if not first:
                    raise daily.PlanError("日程记录不完整，请检查书库", 409, "unavailable")
                daily.checked_portion(db, edition, rev, first["number"])
                count = db.execute("SELECT COUNT(*) FROM deliveries WHERE was_read=0").fetchone()[0]
                _date(start.toordinal() + count - 1)
                # Finish each page of reads before updating its rows. Changes to an SQLite
                # table during a live SELECT on the same connection have undefined visibility.
                after, ordinal = 0, start.toordinal()
                while rows := db.execute(
                    "SELECT number FROM deliveries NOT INDEXED WHERE number>? AND was_read=0 ORDER BY number LIMIT 500",
                    (after,),
                ).fetchall():
                    db.executemany("UPDATE deliveries SET due=? WHERE number=?",
                                   ((due, row[0]) for due, row in enumerate(rows, ordinal)))
                    after, ordinal = rows[-1][0], ordinal + len(rows)
            else:
                db.execute("UPDATE deliveries SET was_read=1 WHERE number=?", (number,))
            _sync_front(db, plan, day)
            if plan["status"] != "done":
                daily.checked_portion(db, edition, rev, plan["completed"] + 1)
            plan["revision"] = uuid4().hex
            db.execute("UPDATE plan SET revision=?,status=?,completed=?,ready_on=?",
                       (plan["revision"], plan["status"], plan["completed"], plan["ready_on"]))
        result = _summary(db, plan, day, page, enabled)
        if not write:
            result["portion"] = part
        return result
