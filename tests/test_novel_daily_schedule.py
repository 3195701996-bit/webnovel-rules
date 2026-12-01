"""Releasing skipped and reread EPUB portions never changes the underlying edition."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from test_novel_daily_plan import (
    DAY, book as book, client as client, create, epub as epub, get_plan, ok,
    original_bytes, post_plan, reader_records,
)


LATE = "2024-03-09"
TOMORROW = "2024-03-10"


def schedule(c, book, day=LATE, **params):
    response = c.get(book + "/daily-plan/schedule", query_string=dict(day=day, **params))
    if response.status_code == 200:
        assert response.cache_control.no_store
    return response


def change(c, book, snapshot, action, day=LATE, **params):
    return c.post(book + "/daily-plan/schedule", json=dict(revision=snapshot["revision"], day=day,
                                                          action=action, **params))


def test_rewind_ten_unread_holes_and_read_the_original_character(client, book, tmp_path):
    first = create(client, book, target=1000)
    path = next((tmp_path / "books").glob("local_*")) / "_state.json"
    before = path.read_bytes(), original_bytes(client, book), reader_records(client, book)
    ledger = path.parent / "_daily_plan.sqlite3"
    stored = ledger.read_bytes()
    initial = ok(schedule(client, book))
    assert initial["due_count"] == 11 and initial["read_count"] == 0
    assert initial["revision"] == first["revision"] and ledger.read_bytes() == stored
    p1 = ok(change(client, book, initial, "mark_read", number=1))
    assert p1["first_unread"] == 2 and p1["due_count"] == 10
    p4 = ok(change(client, book, p1, "mark_read", number=4))
    assert p4["first_unread"] == 2 and p4["read_count"] == 2 and p4["due_count"] == 9
    old_days = {i["number"]:i["due_on"] for i in p4["items"] if i["read"]}
    assert old_days == {1:DAY, 4:"2024-03-02"}
    part = ok(schedule(client, book, number=1, revision=p4["revision"]))["portion"]
    assert part["number"] == 1
    actual = ok(client.post(book + "/locations/resolve", json=dict(anchor=part["start"], read=True)))
    assert actual["count"] == 1 and actual["items"][0] == part["start"]
    assert ok(change(client, book, p4, "mark_read", number=1)) == p4
    rewound = ok(change(client, book, p4, "rewind", start_on=TOMORROW))
    assert (rewound["first_unread"], rewound["due_count"], rewound["read_count"], rewound["next_on"]) == (2, 0, 2, TOMORROW)
    rows = {row["number"]:row for row in rewound["items"]}
    assert {n:r["due_on"] for n,r in rows.items() if r["read"]} == old_days
    assert (rows[2]["due_on"], rows[3]["due_on"], rows[5]["due_on"]) == (TOMORROW, "2024-03-11", "2024-03-12")
    assert schedule(client, book, number=2, revision=rewound["revision"]).json["code"] == "locked"
    assert change(client, book, p4, "rewind", start_on=TOMORROW).status_code == 409
    assert ok(schedule(client, book, TOMORROW))["due_count"] == 1
    assert not ok(get_plan(client, book, LATE))["plan"]["available"]
    assert ok(get_plan(client, book, TOMORROW))["plan"]["portion"]["number"] == 2
    legacy = ok(post_plan(client, book, "complete", rewound["revision"], TOMORROW))["plan"]
    assert legacy["completed"] == 2 and legacy["ready_on"] == "2024-03-11"
    legacy = ok(post_plan(client, book, "complete", legacy["revision"], "2024-03-11"))["plan"]
    assert legacy["completed"] == 4 and legacy["portion"]["number"] == 5
    assert (path.read_bytes(), original_bytes(client, book), reader_records(client, book)) == before


def test_old_plan_migration_and_pause_preserve_released_days(client, book):
    start = create(client, book)
    first = ok(post_plan(client, book, "complete", start["revision"], DAY))["plan"]
    old = ok(schedule(client, book))
    assert old["items"][0]["read"] and old["items"][0]["due_on"] is None
    saved = ok(change(client, book, old, "rewind", start_on=LATE))
    assert first["completed"] == saved["read_count"] == 1
    paused = ok(post_plan(client, book, "pause", saved["revision"], LATE))["plan"]
    frozen = ok(schedule(client, book, "2024-03-16"))
    assert frozen["due_count"] == 0 and frozen["items"][0]["available"] and not frozen["items"][1]["available"]
    assert change(client, book, frozen, "rewind", start_on=TOMORROW).status_code == 409
    ok(post_plan(client, book, "resume", paused["revision"], "2024-03-16"))
    resumed = ok(schedule(client, book, "2024-03-16"))
    assert resumed["items"][1]["due_on"] == LATE and resumed["items"][2]["due_on"] == "2024-03-17"
    assert resumed["due_count"] == 1


def test_freeze_edit_race_and_failed_calendar_range_rollback(client, book, tmp_path):
    plan = create(client, book)
    snapshot = ok(schedule(client, book))
    ledger = next((tmp_path / "books").glob("*/_daily_plan.sqlite3"))
    before = ledger.read_bytes()
    assert change(client, book, snapshot, "rewind", start_on="9999-12-31").status_code == 400
    assert change(client, book, snapshot, "mark_read", number=15).json["code"] == "locked"
    assert ledger.read_bytes() == before
    gate = Barrier(2)
    def post(number):
        with client.application.test_client() as c:
            gate.wait(timeout=5)
            return change(c, book, snapshot, "mark_read", number=number).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(post, (2, 3))) == [200, 409]
    current = ok(schedule(client, book))
    assert current["revision"] != plan["revision"] and current["read_count"] == 1
    assert schedule(client, book, number=2, revision=plan["revision"]).status_code == 409


def test_locked_live_edit_does_not_mark_different_text(client, book, tmp_path):
    from engine.app_utils import cache_key_of
    create(client, book)
    snap = ok(schedule(client, book))
    part = ok(schedule(client, book, number=2, revision=snap["revision"]))["portion"]
    cache = next((tmp_path / "books").glob("local_*")) / (cache_key_of(part["start"]["url"]) + ".cache")
    before = cache.read_bytes()
    cache.write_bytes(before + b"\nField report corrected.")
    response = change(client, book, snap, "mark_read", number=2)
    assert response.status_code == 409 and response.json["code"] == "edition_changed"
    cache.write_bytes(before)
    assert ok(schedule(client, book)) == snap


def test_page_two_and_invalid_payloads(client, book):
    create(client, book, target=800)
    last = ok(schedule(client, book, page=99))
    assert last["pages"] == 2 and last["page"] == 2 and last["items"][0]["number"] == 21
    assert schedule(client, book, page=-1).status_code == 400
    for invalid in (False, 0, 0.8, "NaN", 888888):
        assert change(client, book, last, "mark_read", number=invalid).status_code == 400
    assert change(client, book, last, "rewind", start_on=DAY).status_code == 400
    assert schedule(client, book, number=1).status_code == 409


def test_finished_schedule_can_reopen_last_read_portion(client, book):
    create(client, book, target=20000)
    day = "2024-04-02"
    view = ok(schedule(client, book, day))
    assert view["total"] == 2
    for number in (2, 1):
        view = ok(change(client, book, view, "mark_read", day, number=number))
    assert view["status"] == "done" and view["total"] == view["read_count"]
    assert view["next_on"] is None and view["first_unread"] is None and view["due_count"] == 0
    for row in view["items"]:
        assert row["read"] and row["available"]
        anchor = ok(schedule(client, book, day, number=row["number"], revision=view["revision"]))["portion"]
        assert anchor["number"] == row["number"] and anchor["end"]["quote"]
    failed = change(client, book, view, "rewind", day, start_on=day)
    assert failed.status_code == 409 and ok(schedule(client, book, day)) == view
