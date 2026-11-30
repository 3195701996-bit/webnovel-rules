"""Focused recovery and fairness checks for user-selected, process-local reading windows."""
from engine.manga.download_manager import DownloadManager, _queued_task
from engine.manga.reading_priority import ReadingOrder


def test_second_jump_drains_a_normal_chapter_before_following_more_jumps():
    order = ReadingOrder([{"id": c} for c in "abcdef"])
    assert order.begin()["id"] == "a"
    assert order.focus("e", "f") and order.should_yield("a")
    assert order.begin()["id"] == "e"
    assert order.focus("d", "f") and order.should_yield("e")
    assert order.begin()["id"] == "d"
    order.finish("d")
    assert order.focus("f", "")
    assert order.begin()["id"] == "a"
    assert not order.should_yield("a")
    order.finish("a")
    assert order.begin()["id"] == "f"


def test_finished_current_can_promote_its_selected_successor():
    order = ReadingOrder([{"id": c} for c in "abbc"])
    order.finish("a")
    assert order.focus("a", "c") and order.begin()["id"] == "c"
    assert not order.focus("outside", "b")
    assert list(order.pending) == ["b", "c"]


def test_queued_hint_uses_existing_identity_and_is_forgotten_on_pause_cancel_delete():
    key = "copymanga_web:atlas"
    manager = DownloadManager()
    manager._tasks[key] = _queued_task("copymanga_web", "atlas", "测绘手册", [{"id": "level"}], "")
    alias = "copymanga:atlas"
    for action in (manager.pause, manager.cancel, manager.delete):
        manager._tasks[key]["status"] = "queued"
        manager._tasks[key]["paused"] = False
        assert manager.prioritize_reading(alias, "level", "outside")
        assert manager._reading_hints[key][1:] == ("level", "")
        action(key)
        assert not manager._reading_hints
        assert not manager.prioritize_reading(alias, "level")


def test_endpoint_rejects_malformed_request_without_starting_a_download(isolated_comic_library):
    client, _ = isolated_comic_library
    route = "/api/manga/survey/level/download/reading-priority"
    for value in ([], {}, {"chapter_id": []}, {"chapter_id": "   "},
                  {"chapter_id": "r", "next_id": 42}, {"chapter_id": "x" * 256}):
        assert client.post(route, json=value).status_code == 400
    assert client.post(route, json={"chapter_id": "../level"}).status_code == 404
    assert client.post(route, json={"chapter_id": "east + 1"}).get_json() == {"applied": False}
