"""A marked request reaches the normal auth gates but never reaches a record writer."""
import pytest

WRITES = [
    "/api/books/example/progress", "/api/manga/history", "/api/books/example/recap/passages",
    "/api/reading-stats/intervals", "/api/book-activity/sessions", "/api/read-lists/test/position",
    "/api/reading-position/apply", "/api/home-libraries/test/sync-progress",
    "/api/manga/xkcd/item/download/reading-priority",
]


@pytest.mark.parametrize("path", WRITES)
def test_private_writes_are_rejected_before_processing(path):
    from app import app
    client = app.test_client()
    for options in (dict(query_string={"private":"1"}), dict(headers={"X-Reader-Private":"1"}),
                    dict(headers={"Referer":"http://localhost/manga_reader?private=1&cid=other"})):
        response = client.post(path, json={}, **options)
        assert response.status_code == 409
        assert response.json["code"] == "private_reading"


def test_another_tab_cannot_switch_the_library_mode(isolated_comic_library):
    client, _ = isolated_comic_library
    path = "/api/manga/history"
    payload = dict(source="xkcd", comic_id="mine", idx=1, pos="第2话 P3", chapter_id="two")
    assert client.post(path+"?private=1", json=payload).status_code == 409
    assert client.get(path).json["history"] == []
    for ref in ("http://localhost/manga_reader", "http://localhost/manga_detail?private=1"):
        assert client.post(path, headers={"Referer":ref}, json=payload).json["ok"]
    assert client.get(path+"?private=1").json["history"][0]["read_chapter_ids"] == ["two"]


@pytest.mark.parametrize("path", ["/reader/example", "/manga_reader?source=xkcd&cid=mine"])
def test_header_selected_reader_cache_is_scoped_to_request(path):
    from app import app
    client = app.test_client()
    marked = client.get(path, headers={"X-Reader-Private": "1"})
    ordinary = client.get(path)
    assert marked.status_code == ordinary.status_code == 200
    assert marked.cache_control.no_store and "X-Reader-Private" in ordinary.vary
    assert b"globalThis.readerPrivate = true" in marked.data
    assert b"globalThis.readerPrivate = true" not in ordinary.data
