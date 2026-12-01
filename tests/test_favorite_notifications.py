import json


from test_manga_inbox import inbox as inbox_fixture

catalog = inbox_fixture
FEED = "/api/manga/favorites/notifications"


def test_baseline_pagination_identity_and_current_membership(catalog):
    client, comic, rows, result, check, _, _, fav, root = catalog
    check()
    rows.append({"id": "old", "name": "旧章"})
    check()
    assert not (root / "_notification_cursors.sqlite3").exists()
    head = client.get(FEED).json
    assert head["ok"] and head["items"] == [] and not head["has_more"]

    def page(after, limit=1):
        response = client.get(FEED, query_string={"after": after, "limit": limit})
        assert response.status_code == 200, response.json
        return response.json

    rows.extend([{"id": "new1", "name": "第31话"}, {"id": "new2", "name": "番外"},
                 {"id": "reissue", "name": "旧章"}])
    check()
    first = page(head["cursor"])
    assert len(first["items"]) == 1 and first["has_more"]
    last = page(first["cursor"])
    events = first["items"] + last["items"]
    assert {e["chapter_id"] for e in events} == {"new1", "new2"}
    assert not last["has_more"] and len({e["event_id"] for e in events}) == 2
    assert all(e["comic_id"] == comic["comic_id"] and e["title"] == comic["title"] for e in events)
    assert page(first["items"][0]["cursor"]) == last
    assert client.get(FEED).json["cursor"] == last["cursor"]
    check()
    result.update(ok=False, error="本地夹具断网")
    check()
    assert page(last["cursor"])["items"] == []

    result["ok"] = True
    removed = rows.pop(-2)
    check()
    assert len(page(head["cursor"], 10)["items"]) == 1
    rows.insert(0, removed)
    check()
    assert page(last["cursor"])["items"] == []
    assert not page(head["cursor"], 10)["has_more"]
    before = json.loads(fav.read_text())
    fav.write_text("{}")
    assert page(head["cursor"])["items"] == []
    fav.write_text(json.dumps(before))
    assert {e["event_id"] for e in page(head["cursor"], 10)["items"]} == {e["event_id"] for e in events}
    assert client.get(FEED + "?after=bad").status_code == 400
    assert client.get(FEED + "?after=" + "0" * 32 + ".0").status_code == 409


def test_snapshot_without_successful_favorite_commit_is_not_published(catalog, monkeypatch):
    from engine import app_utils
    client, _, rows, _, check, _, _, fav, _ = catalog
    check()
    head = client.get(FEED).json["cursor"]
    rows.append({"id": "first", "name": "第一条新章"})
    check()
    first = client.get(FEED, query_string={"after": head}).json
    assert [i["chapter_id"] for i in first["items"]] == ["first"]
    rows.append({"id": "retry", "name": "盘满后的章节"})
    original = app_utils.atomic_write
    def disk_full(path, *args, **kwargs):
        if str(path) == str(fav):
            raise OSError("合成磁盘已满")
        return original(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(app_utils, "atomic_write", disk_full)
        check()
    assert client.get("/api/manga/favorites/check-updates/status").json["failed"] == 1
    assert client.get(FEED, query_string={"after": first["cursor"]}).json["items"] == []
    check()
    retry = client.get(FEED, query_string={"after": first["cursor"]}).json
    assert [i["chapter_id"] for i in retry["items"]] == ["retry"]


def test_enabled_before_first_success_and_foreign_snapshots(catalog):
    client, _, rows, result, check, _, _, fav, _ = catalog
    head = client.get(FEED).json["cursor"]
    def items():
        return client.get(FEED, query_string={"after": head}).json["items"]
    result["ok"] = False
    check()
    assert not items()
    result["ok"] = True
    check()
    assert not items()
    rows.append({"id": "fresh", "name": "新增正篇"})
    check()
    from server import manga_inbox
    sub = next(iter(json.loads(fav.read_text()).values()))["inbox_subscription"]
    path = manga_inbox.snapshot_path(str(fav), "copymanga", "inbox-book", sub)
    snap = json.loads(path.read_text())
    # A transfer with previously detected additions from another installation.
    snap["notification_epoch"] = "0" * 32
    path.write_text(json.dumps(snap))
    assert not items()
    check()
    assert not items()
