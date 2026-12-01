"""Measured reading intervals in UTC, projected onto the reader's local calendar."""
from bisect import bisect_right
import calendar
import re
import sqlite3
from contextlib import closing, contextmanager
from datetime import date, datetime, time, timedelta, timezone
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
        db.execute("CREATE TABLE IF NOT EXISTS goals (day TEXT PRIMARY KEY, minutes INTEGER NOT NULL)")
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


def daily_totals(db, start, end, tz):
    # A backward transition can cross midnight twice. Both occurrences of the
    # date must be included, even when querying just one side of a month boundary.
    def utc_midnight(day):
        return int(datetime.combine(day, time.min, timezone.utc).timestamp()) * 1000

    def local_day(ms):
        return datetime.fromtimestamp(ms // 1000, tz).date()

    lower, upper = utc_midnight(start - DAY), utc_midnight(end + 2 * DAY)
    rows = db.execute("""SELECT start_ms, end_ms FROM intervals
        WHERE start_ms > ? AND start_ms < ? AND end_ms > ? ORDER BY start_ms""",
                      (lower - 60000, upper, lower))
    totals = {}
    consumed = lower
    for begin, finish in rows:
        begin, finish = max(begin, consumed), min(finish, upper)
        while begin < finish:
            day = local_day(begin)
            point = finish
            if local_day(finish - 1) != day:
                # Each recorded span is at most a minute. Find its first instant
                # in the other local date, including offset changes at midnight.
                lo, hi = begin + 1, finish - 1
                while lo < hi:
                    mid = (lo + hi) // 2
                    if local_day(mid) == day:
                        lo = mid + 1
                    else:
                        hi = mid
                point = lo
            if start <= day <= end:
                totals[day] = totals.get(day, 0) + point - begin
            begin = point
        consumed = max(consumed, finish)
    return totals


def set_goal(directory, name, minutes, now_ms):
    if type(minutes) is not int or not 0 <= minutes <= 1440:
        raise StatsError("每日目标须为 0 至 1440 的整数分钟")
    today = datetime.fromtimestamp(now_ms / 1000, zone(name)).date()
    with store(directory) as db:
        db.execute("INSERT OR REPLACE INTO goals(day, minutes) VALUES (?, ?)", (today.isoformat(), minutes))


def goal_summary(totals, today, minutes_for):
    achieved = 0
    current = best = 0
    previous = None
    for day in sorted(totals):
        minutes = minutes_for(day)
        if day > today or not minutes or totals[day] < minutes * 60000:
            continue
        achieved += 1
        current = current + 1 if previous == day - DAY else 1
        best = max(best, current)
        previous = day
    if previous not in (today, today - DAY) or not minutes_for(today):
        current = 0
    return dict(minutes=minutes_for(today), today_ms=totals.get(today, 0), current_streak=current,
                best_streak=best, achieved_days=achieved)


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
        db.execute("BEGIN")
        changes = db.execute("SELECT day, minutes FROM goals ORDER BY day").fetchall()
        effective = [date.fromisoformat(day) for day, _ in changes]
        # One snapshot for the heatmap and streaks, including any late offline uploads.
        first = min(start, today, effective[0]) if effective else min(start, today)
        totals = daily_totals(db, first, max(end, today), tz)

    def minutes_for(day):
        index = bisect_right(effective, day) - 1
        return changes[index][1] if index >= 0 else 0

    days = []
    for i in range((end - start).days + 1):
        day = start + i * DAY
        duration, minutes = totals.get(day, 0), minutes_for(day)
        days.append(dict(date=day.isoformat(), duration_ms=duration, goal_minutes=minutes,
                         achieved=bool(minutes and day <= today and duration >= minutes * 60000)))
    return dict(ok=True, period=period, tz=name, today=today.isoformat(), start=start.isoformat(),
                end=end.isoformat(), total_ms=sum(row["duration_ms"] for row in days), days=days,
                goal=goal_summary(totals, today, minutes_for))
