"""MangaDex feeds with duplicate translations through the shared catalog, inbox and queue."""
from urllib.parse import parse_qs, urlsplit

from engine.app_utils import atomic_write, read_progress_map
from engine.manga import download_manager as dm, mangadex
from server import manga_api as api, manga_releases, state

BOOK = "translation-atlas"
DETAIL = "/api/manga/mangadex/" + BOOK
PREF = DETAIL + "/release-preference"
FAV = "/api/manga/favorites"
SETTING = {"language": "zh", "group_id": "first", "allow_fallback": False}


def raw(cid, n, lang="zh", group="first", title="", vol="1"):
    return dict(id=cid, attributes={"chapter": n, "volume": vol, "title": title, "translatedLanguage": lang,
                                    "publishAt": "2020-02-01T00:00:00Z"},
                relationships=([{"type": "scanlation_group", "id": group,
                                 "attributes": {"name": group.upper()}}] if group else []))


def ok(response):
    assert response.status_code == 200, response.get_data(as_text=True)
    return response.get_json()


def test_release_subscription_through_api_and_persistent_queue(isolated_comic_library, monkeypatch):
    client, root = isolated_comic_library
    rows = [raw("zh-a1", "1"), raw("zh-b1", "1", group="second"), raw("en-1", "1", "en")]
    def get(url):
        uri = urlsplit(url)
        if uri.path.endswith("/feed"):
            assert "scanlation_group" in parse_qs(uri.query)["includes[]"]
            return {"offset": 0, "total": len(rows), "data": list(reversed(rows))}
        assert uri.path == "/manga/" + BOOK
        return {"data": {"id": BOOK, "attributes": {"title": {"en": "Translation Atlas"}}}}

    monkeypatch.setattr(mangadex, "_get", get)
    adapter = mangadex.MangaDex()
    manager = dm.DownloadManager(state_file=str(root / "queue.json"))
    manager.configure(cache_root=api.MANGA_CACHE_DIR, state_dir=str(root / "state"),
                      library_file=api.MANGA_LIBRARY_FILE, downloads_root=api.MANGA_DOWNLOADS_DIR)
    for module in (state, api):
        monkeypatch.setattr(module, "_manga_adapter", lambda source: adapter)
        monkeypatch.setattr(module, "_manga_dl", manager)
    monkeypatch.setattr(state, "_manga_chapters_cache", {})
    monkeypatch.setattr(dm, "MAX_PARALLEL", 0)
    handed_off = []
    enqueue = manager.start_new_chapters
    def handoff(source, cid, title, chapters, **kwargs):
        handed_off.append(list(chapters))
        return enqueue(source, cid, title, chapters, **kwargs)
    monkeypatch.setattr(manager, "start_new_chapters", handoff)

    def check():
        current = read_progress_map(api.MANGA_FAV_FILE)
        members = api._manga_identity_rows(current, "mangadex", BOOK)
        assert api.check_favorite_catalog("mangadex", BOOK, members) == "succeeded"

    def favorite():
        return ok(client.get(FAV))["favorites"][0]

    def events(cursor):
        return ok(client.get(FAV + "/notifications", query_string={"after": cursor}))

    ok(client.post(FAV, json={"source": "mangadex", "comic_id": BOOK, "title": "Translation Atlas"}))
    ok(client.post(FAV + "/mangadex/" + BOOK + "/auto-download", json={"enabled": True}))
    check()
    assert not handed_off
    assert len(ok(client.get(DETAIL))["chapters"]) == 3
    choices = ok(client.get(PREF))["languages"]
    assert {g["id"] for lang in choices if lang["id"] == "zh" for g in lang["groups"]} == {"first", "second"}
    assert client.put(PREF, json=dict(SETTING, group_id="absent")).status_code == 400
    assert ok(client.put(PREF, json=SETTING))["preference"] == SETTING
    assert favorite()["unread_count"] == 1
    cursor = ok(client.get(FAV + "/notifications"))["cursor"]
    rows.extend([raw("en-2", "2", "en"), raw("zh-a2", "2"), raw("zh-b2", "2.0", group="second"),
                 raw("zh-b3", "3", group="second"), raw("unlabelled-language", "4", None, None)])
    check()
    check()
    assert handed_off == [["zh-a2"]]
    assert manager.status("mangadex:" + BOOK)["chapters"] == ["zh-a2"]
    notice = events(cursor)
    assert [r["chapter_id"] for r in notice["items"]] == ["zh-a2"]
    assert events(notice["cursor"])["items"] == []
    assert favorite()["unread_count"] == 2
    atomic_write(api.MANGA_HISTORY_FILE, {"mangadex:" + BOOK: {"read_chapters": [{"id": "zh-b2", "label": "2"}]}})
    assert favorite()["unread_count"] == 2
    state._manga_chapters_cache.clear()
    assert ok(client.get(PREF))["preference"] == SETTING
    assert {r["id"] for r in ok(client.get(DETAIL))["chapters"]} == {r["id"] for r in rows}
    manager.delete("mangadex:" + BOOK)
    fallback = dict(SETTING, allow_fallback=True)
    ok(client.put(PREF, json=fallback))
    assert favorite()["unread_count"] == 3
    rows.append(raw("zh-b4", "4", group=None))
    check()
    assert handed_off == [["zh-a2"], ["zh-b4"]]
    assert manager.status("mangadex:" + BOOK)["chapters"] == ["zh-b4"]
    earlier_notice = events(notice["cursor"])
    assert [r["chapter_id"] for r in earlier_notice["items"]] == ["zh-b4"]
    rows.extend([raw("zh-a4", "4", title="Later edition"), raw("zh-a3", "3", title="Later preferred edition")])
    check()
    assert handed_off == [["zh-a2"], ["zh-b4"]]
    revised_notice = events(notice["cursor"])["items"]
    assert [(r["event_id"], r["chapter_id"]) for r in revised_notice] == [
        (earlier_notice["items"][0]["event_id"], "zh-a4")]
    assert not events(earlier_notice["cursor"])["items"]
    assert favorite()["latest_chapter_id"] == "zh-a4"
    ok(client.put(PREF, json=manga_releases.defaults()))
    assert favorite()["unread_count"] == len(rows) - 1
    assert ok(client.get("/api/manga/mangadex/another-work/release-preference"))["preference"] == manga_releases.defaults()


def test_empty_strict_selection_can_report_first_arrival(tmp_path):
    from server import manga_inbox
    path = tmp_path / "snapshot.json"
    def save(rows):
        return manga_inbox.save_snapshot(path, "sub", rows, 1, str.casefold, release_revision="strict",
                                        allow_empty=True, notification_epoch="epoch")
    assert not save([])["added"]
    chapter = {"id": "new", "name": "1", "group": "", "release_slot": '["1","1"]'}
    assert save([chapter])["notification_ids"] == ["new"]
    save([])
    other = dict(chapter, id="alternate", name="1: alternate")
    assert save([other])["added"] == {"alternate": ["new", 1]}


def test_stable_release_selection_and_unrelated_one_shots():
    from engine.manga.base import chapter_row
    from unittest.mock import patch
    feed = [raw("a", "01.50", group="second"), raw("b", "1.5"), raw("c", "01.50", vol="2"),
            raw("unnumbered-a", "", group=None), raw("unnumbered-b", "", group=None)]
    with patch.object(mangadex, "_get", return_value=dict(data=feed, offset=0, total=len(feed))):
        catalog = [chapter_row(c) for c in mangadex.MangaDex().chapters(BOOK)]
    pref = dict(SETTING, allow_fallback=True)
    for seq in (catalog, list(reversed(catalog))):
        assert {x["id"] for x in manga_releases.select(seq, pref)} == {"b", "c", "unnumbered-a", "unnumbered-b"}
    assert all("release_slot" not in row for row in catalog)


def test_busy_download_follows_preferred_release_at_handoff(tmp_path):
    from server import manga_auto_download as auto, manga_inbox
    catalog, path = tmp_path / "inbox.json", tmp_path / "queue.json"
    atomic_write(path, auto.new_policy())
    calls = []
    slot = '["","2"]'
    def visit(cid, result):
        def queue(ids):
            calls.append(ids)
            return result
        rows = [{"id": cid, "name": "2", "group": "", "release_slot": slot}] if cid else []
        snapshot = manga_inbox.save_snapshot(catalog, "sub", rows, 1, str.casefold, release_revision="r",
                                            allow_empty=True)
        auto.deliver(path, auto.read(path), snapshot, str.casefold, lambda rows: set(), queue)
    visit("", "accepted")
    visit("substitute", "busy")
    visit("", "accepted")
    assert len(auto.read(path)["pending"]) == 1
    visit("preferred", "accepted")
    visit("preferred", "accepted")
    assert calls == [["substitute"], ["preferred"]]
    assert auto.read(path)["pending"] == []


def test_release_with_missing_local_media_cannot_borrow_other_translation():
    saved = state._MangaChapterIndex([{"id": "alternate", "name": "3"}])
    for field in ({"release_slot": '["","3"]'}, {"release": {"language": "zh"}}):
        current = state._MangaChapterIndex([{"id": "preferred", "name": "3", **field}])
        assert current.legacy_id("preferred", saved) is None
        assert saved.legacy_id("alternate", current) is None


def test_refresh_legacy_catalog_only_on_request(isolated_comic_library, monkeypatch):
    client, _ = isolated_comic_library
    book = "legacy-translation-atlas"
    path = f"/api/manga/mangadex/{book}/release-preference"
    monkeypatch.setattr(state, "_manga_chapters_cache", {})
    state._manga_save_checked_catalog("mangadex", book, [{"id": "original", "name": "1"}])
    assert ok(client.get(path))["languages"] == []
    def get(url):
        if urlsplit(url).path.endswith("/feed"):
            return {"offset": 0, "total": 1, "data": [raw("original", "1")]}
        return {"data": {"id": book, "attributes": {"title": {"en": "Atlas"}}}}
    monkeypatch.setattr(api, "_manga_adapter", lambda source: mangadex.MangaDex())
    monkeypatch.setattr(mangadex, "_get", get)
    assert ok(client.get(path + "?refresh=1"))["languages"] == [
        {"id": "zh", "groups": [{"id": "first", "name": "FIRST"}]}]
    ok(client.put(path, json=SETTING))
    state._manga_chapters_cache.clear()
    assert ok(client.get(path))["preference"] == SETTING
