from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from test_reading_stats import span


def test_targets_keep_old_rules_and_late_reading_repairs_streaks(tmp_path, monkeypatch):
    from app import app
    from server import reading_stats, state

    client = app.test_client()
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    tz = "America/New_York"
    day = date(2026, 10, 30)

    def stamp(offset):
        at = datetime.combine(day + timedelta(days=offset), time(12), ZoneInfo(tz))
        return int(at.timestamp()) * 1000

    clock = [stamp(0)]
    monkeypatch.setattr(reading_stats, "now_ms", lambda: clock[0])
    def target(minutes):
        return client.put("/api/reading-stats/goal", json={"tz": tz, "minutes": minutes})

    def read(offset, count=1):
        entries = [span(f"{offset}-{i}", stamp(offset)-(i+1)*60000, 60000) for i in range(count)]
        assert client.post("/api/reading-stats/intervals", json={"intervals": entries}).json == {"ok": True}

    def report():
        return client.get("/api/reading-stats", query_string={"period":"year", "tz":tz}).json

    read(-1)
    assert report()["goal"]["minutes"] == 0
    assert target(1).json == {"ok": True, "minutes":1}
    read(0)
    clock[0] = stamp(2)  # autumn DST transition
    assert target(2).json["minutes"] == 2
    read(2, 2)
    assert report()["goal"]["current_streak"] == 1
    read(1)  # delayed upload under that day's original one-minute goal
    assert report()["goal"] == dict(minutes=2, today_ms=120000, current_streak=3, best_streak=3, achieved_days=3)
    days = {row["date"]:row for row in report()["days"]}
    assert [(days[(day+timedelta(days=i)).isoformat()]["goal_minutes"]) for i in [-1,0,1,2]] == [0,1,1,2]
    clock[0] = stamp(3)
    assert report()["goal"]["current_streak"] == 3  # today is still open
    for value in (-1, 1441, True, "1", 1.5):
        assert target(value).status_code == 400
    assert report()["goal"]["minutes"] == 2
    clock[0] = stamp(4)
    assert report()["goal"]["current_streak"] == 0
    assert target(0).json["ok"]
    read(4, 2)
    result = report()["goal"]
    assert (result["current_streak"], result["best_streak"], result["achieved_days"]) == (0,3,3)
    assert target(2).json["ok"]  # changing today's goal applies to its measured reading
    assert report()["goal"]["current_streak"] == 1


def test_goal_effective_day_uses_client_zone(tmp_path):
    from engine.reading_stats import set_goal, summary

    utc = int(datetime.fromisoformat("2026-01-01T01:00:00+00:00").timestamp()) * 1000
    set_goal(tmp_path, "America/New_York", 30, utc)
    result = summary(tmp_path, "week", "America/New_York", None, utc)
    assert result["today"] == "2025-12-31"
    assert [(row["date"],row["goal_minutes"]) for row in result["days"]][:3] == [
        ("2025-12-29",0), ("2025-12-30",0), ("2025-12-31",30)]


def test_midnight_rollback_counts_each_side_of_month_in_its_actual_date(tmp_path):
    from engine.reading_stats import record, set_goal, summary

    tz = "America/St_Johns"
    # In 2009, the first minute of Nov 1 was followed by 59 more minutes of Oct 31.
    stamp = int(datetime.fromisoformat("2009-11-01T02:31:00+00:00").timestamp()) * 1000
    set_goal(tmp_path, tz, 1, stamp - 86400000)
    record(tmp_path, [span("fold", stamp - 30000, 60000), span("earlier", stamp - 90000, 60000)], stamp+60000)
    for month, duration in [("2009-10-31", 60000), ("2009-11-01", 60000)]:
        result = summary(tmp_path, "month", tz, month, stamp + 7200000)
        assert result["total_ms"] == duration
        assert result["goal"]["current_streak"] == 2
