"""Measured reading intervals in UTC, projected onto the reader's local calendar."""
import calendar
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

DAY = timedelta(days=1)


class StatsError(ValueError):
    pass


@contextmanager
def store(directory):
    with closing(sqlite3.connect(Path(directory) / "reading-stats.sqlite3", timeout=8)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS intervals (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, start_ms INTEGER NOT NULL, end_ms INTEGER NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS intervals_by_start ON intervals(start_ms)")
        yield db


def record(directory, intervals, now_ms):
    if not isinstance(intervals, list) or not 1 <= len(intervals) <= 128:
        raise StatsError("请提供 1 至 128 个阅读区间")
    rows = []
    for item in intervals:
        if not isinstance(item, dict):
            raise StatsError("阅读区间无效")
        key, kind, start, end = (item.get(field) for field in ("id", "kind", "start_ms", "end_ms"))
        if (not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", key)
                or kind not in ("novel", "manga") or type(start) is not int or type(end) is not int
                or not 0 <= start < end <= now_ms + 300_000 or end - start > 60_000):
            raise StatsError("阅读区间的标识、类型或起止时间无效")
        rows.append((key, kind, start, end))
    with store(directory) as db:
        for row in rows:
            if not db.execute("INSERT OR IGNORE INTO intervals VALUES (?, ?, ?, ?)", row).rowcount:
                old = db.execute("SELECT kind, start_ms, end_ms FROM intervals WHERE id=?", row[:1]).fetchone()
                if old != row[1:]:
                    raise StatsError("同一阅读区间标识已记录了不同内容")


def zone(name):
    if (not isinstance(name, str) or len(name) > 128 or name in ("localtime", "posixrules")
            or name.startswith(("posix/", "right/"))
            or not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*", name)):
        raise StatsError("请提供有效的 IANA 时区")
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        raise StatsError("此时区不可用") from None


def period_dates(period, anchor):
    if period == "week":
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + 6 * DAY
    if period == "month":
        return anchor.replace(day=1), anchor.replace(day=calendar.monthrange(anchor.year, anchor.month)[1])
    if period == "year":
        return date(anchor.year, 1, 1), date(anchor.year, 12, 31)
    raise StatsError("请选择周、月或年")


def midnight_ms(day, tz):
    return int(datetime.combine(day, time.min, tzinfo=tz).timestamp()) * 1000


def daily_totals(db, start, end, tz):
    lower, upper = midnight_ms(start, tz), midnight_ms(end + DAY, tz)
    # Each stored span is at most a minute: the index can skip all older history.
    rows = db.execute("""SELECT start_ms, end_ms FROM intervals
        WHERE start_ms > ? AND start_ms < ? AND end_ms > ? ORDER BY start_ms""",
                      (lower - 60000, upper, lower))
    totals = {}
    consumed = lower
    for begin, finish in rows:
        begin, finish = max(begin, consumed), min(finish, upper)
        while begin < finish:
            day = datetime.fromtimestamp(begin / 1000, tz).date()
            point = min(midnight_ms(day + DAY, tz), finish)
            totals[day] = totals.get(day, 0) + point - begin
            begin = point
        consumed = max(consumed, finish)
    return totals


def summary(directory, period, name, selected, now_ms):
    tz = zone(name)
    today = datetime.fromtimestamp(now_ms / 1000, tz).date()
    try:
        anchor = today if selected is None else date.fromisoformat(selected)
        if selected is not None and (anchor.isoformat() != selected or not 1970 <= anchor.year <= 9998):
            raise ValueError()
    except ValueError:
        raise StatsError("日期须为 YYYY-MM-DD") from None
    start, end = period_dates(period, anchor)
    with store(directory) as db:
        totals = daily_totals(db, start, end, tz)
    days = [{"date": (day := start + i * DAY).isoformat(), "duration_ms": totals.get(day, 0)}
            for i in range((end - start).days + 1)]
    return dict(ok=True, period=period, tz=name, today=today.isoformat(), start=start.isoformat(),
                end=end.isoformat(), total_ms=sum(totals.values()), days=days)
