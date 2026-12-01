"""Read-only, bounded iCalendar view of a local EPUB's daily installments."""
import json
import sqlite3
from contextlib import closing
from datetime import date, datetime, timezone
from uuid import UUID, uuid5

from . import novel_daily_plan as daily
from . import novel_daily_schedule as schedule

FUTURE_LIMIT = 30


def _unread(db, plan, today):
    if schedule.has_calendar(db):
        # Use the same (was_read, due, number) index as the in-app schedule.
        first = db.execute("""SELECT number,due FROM deliveries WHERE was_read=0 AND due<?
                              ORDER BY due,number LIMIT 1""", (today,)).fetchall()
        future = db.execute("""SELECT number,due FROM deliveries WHERE was_read=0 AND due>=?
                               ORDER BY due,number LIMIT ?""", (today, FUTURE_LIMIT)).fetchall()
        return first + future

    # Original plans store a contiguous read prefix and the release of its successor.
    base = schedule._legacy_base(plan)
    first = plan["completed"] + 1
    upcoming = max(first, today - base)
    numbers = range(upcoming, min(plan["total"] + 1, upcoming + FUTURE_LIMIT))
    events = [(n, base + n) for n in numbers]
    if first < upcoming and first <= plan["total"]:
        events.insert(0, (first, base + first))
    return events


def content(directory, calendar_id, day):
    """Caller holds catalog_change across checking consent, edition and schedule."""
    path = directory / daily.DATABASE
    state = directory / "_state.json"
    if state.is_symlink() or any((directory / (daily.DATABASE + suffix)).is_symlink()
                                 for suffix in ("", "-journal", "-wal", "-shm")):
        raise daily.PlanError("本书的计划文件异常", 409, "unavailable")
    if not state.is_file() or not path.is_file():
        raise daily.PlanError("请先创建本地 EPUB 阅读计划", 409, "ineligible")
    with state.open(encoding="utf-8") as f:
        metadata = json.load(f)
    imported = metadata.get("local_import") if isinstance(metadata, dict) else None
    if not isinstance(imported, dict) or imported.get("format") != "epub":
        raise daily.PlanError("本书没有本地 EPUB 计划", 409, "ineligible")
    if not isinstance(metadata.get("chapters"), list):
        raise daily.PlanError("本书目录异常", 409, "unavailable")
    edition = daily.Edition(directory, metadata)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN")
        plan = daily._read_plan(db)
        if plan["edition"] != edition.signature:
            raise daily._changed(plan["revision"])
        if (plan["status"] not in ("active", "paused", "done") or type(plan["total"]) is not int
                or type(plan["completed"]) is not int or not 0 <= plan["completed"] <= plan["total"]):
            raise daily.PlanError("本书日程记录异常", 409, "unavailable")
        events = _unread(db, plan, day.toordinal()) if plan["status"] == "active" else []
    # Floating local 09:00 is intentional. The subscription zone determines only
    # which releases count as overdue today, not the calendar client's alarm clock.
    stamp = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Webnovel//Daily Reading//EN"]
    namespace = UUID(calendar_id)
    for number, ordinal in events:
        if type(number) is not int or not 1 <= number <= plan["total"] or type(ordinal) is not int:
            raise daily.PlanError("本书日程记录异常", 409, "unavailable")
        due = date.fromordinal(ordinal)
        uid = uuid5(namespace, str(number))
        lines.extend(("BEGIN:VEVENT", f"UID:{uid}@daily-reading", "DTSTAMP:" + stamp,
                      "DTSTART:" + due.isoformat().replace("-", "") + "T090000",
                      f"SUMMARY:每日阅读 · 第 {number} 段", "CLASS:PRIVATE",
                      "BEGIN:VALARM", "TRIGGER:PT0S", "ACTION:DISPLAY", "DESCRIPTION:每日阅读",
                      "END:VALARM", "END:VEVENT"))
    return "\r\n".join([*lines, "END:VCALENDAR", ""])
