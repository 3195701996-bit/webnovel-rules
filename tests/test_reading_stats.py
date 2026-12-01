from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import json

import pytest

from engine import reading_stats as stats


def instant(iso):
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def span(key, start, length, kind="novel"):
    return dict(id=key, kind=kind, start_ms=start, end_ms=start + length)


@pytest.fixture
def api(tmp_path, monkeypatch):
    from app import app
    from server import reading_stats, state
    clock = [instant("2026-12-01T13:00:00+00:00")]
    monkeypatch.setattr(reading_stats, "now_ms", lambda: clock[0])
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    return app.test_client(), tmp_path, clock


def test_empty_history_and_concurrent_replay(api):
    client, root, clock = api
    (root / "manga_history.json").write_text(json.dumps({"old": {"ts": 100000}}))
    path = "/api/reading-stats"
    query = {"period": "month", "tz": "Asia/Shanghai"}
    assert client.get(path, query_string=query).json["total_ms"] == 0
    t = clock[0] - 60000
    rows = [span("one", t, 50000), span("two", t + 10000, 50000, "manga")]
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda _: stats.record(root, rows, clock[0]), range(12)))
    response = client.get(path, query_string=query)
    assert response.cache_control.no_store and response.json["total_ms"] == 60000
    assert len(response.json["days"]) == 31
    for invalid in [span("one", t, 1), span("new", t, 60001), span("x", t, 0),
                    span("x", clock[0]+300000, 1), span("x", True, 500)]:
        batch = [span("rollback", t-5000, 3000), invalid]
        assert client.post(path + "/intervals", json={"intervals": batch}).status_code == 400
    assert client.get(path, query_string=query).json["total_ms"] == 60000
    for args in [{"tz": "../UTC"}, {"period": "era", "tz": "UTC"}, {"tz":"UTC", "date":"20260501"}]:
        assert client.get(path, query_string=args).status_code == 400


@pytest.mark.parametrize("day,midnight,change", [
    ("2026-03-08", "2026-03-08T05:00:00+00:00", "2026-03-08T07:00:00+00:00"),
    ("2026-11-01", "2026-11-01T04:00:00+00:00", "2026-11-01T06:00:00+00:00"),
])
def test_dst_and_local_midnight(api, day, midnight, change):
    client, _, _ = api
    rows = [span("midnight", instant(midnight)-30000, 45000), span("transition", instant(change)-10000, 30000)]
    payload = {"intervals": rows}
    for _ in range(2):
        assert client.post("/api/reading-stats/intervals", json=payload).json == {"ok": True}
    def get(period):
        return client.get("/api/reading-stats", query_string=dict(period=period, date=day, tz="America/New_York")).json
    week = get("week")
    assert len(week["days"]) == 7 and week["end"] == day
    assert [r["duration_ms"] for r in week["days"]][-2:] == [30000, 45000]
    assert get("year")["total_ms"] == 75000
