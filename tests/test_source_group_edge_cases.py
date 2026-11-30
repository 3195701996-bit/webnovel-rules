"""Group behavior with real, isolated source files and offline search workers."""
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

API = "/api/source-groups"


@pytest.fixture
def library(tmp_path, monkeypatch):
    import app
    from engine import source_mgr
    from server import state

    directory = tmp_path / "sources"
    directory.mkdir()
    monkeypatch.setattr(source_mgr, "SOURCES_DIR", str(directory))
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    source_mgr.invalidate_sources_cache()

    def install(filename, uid, **fields):
        record = {"uid": uid, "bookSourceName": uid, "bookSourceUrl": "https://example.org",
                  "searchUrl": "/search?q={{key}}", "enabled": True, **fields}
        (directory / filename).write_text(json.dumps(record), encoding="utf-8")
        source_mgr.invalidate_sources_cache()

    yield app.app.test_client(), install
    source_mgr.invalidate_sources_cache()


def save_group(client, name, *uids):
    return client.post(API, json={"op": "save", "name": name,
                                  "members": [{"kind": "novel", "key": uid} for uid in uids]})


def search(client, group_id, uid, keyword="离线书目"):
    return client.get(f"{API}/{group_id}/search", query_string={"kind": "novel", "source": uid, "q": keyword})


def test_accepting_legacy_display_name_preserves_group_access(library):
    client, install = library
    old = save_group(client, "原有分组").json["id"]
    install("numbers.json", "numerical", bookSourceName=123)
    response = save_group(client, "新分组", "numerical")
    listed = client.get(API)
    assert listed.status_code == 200, (response.status_code, listed.get_json())
    assert old in {group["id"] for group in listed.json["groups"]}
    if response.status_code == 200:
        added = next(group for group in listed.json["groups"] if group["id"] == response.json["id"])
        assert isinstance(added["members"][0]["name"], str)


def test_duplicate_uid_uses_enabled_configuration(library, monkeypatch):
    from engine import source_mgr
    from server import novel_api

    client, install = library
    install("a.json", "both", enabled=False)
    install("b.json", "both", bookSourceName="启用副本")
    calls = []

    def offline(source, keyword):
        calls.append(source["bookSourceName"])
        return [], ""

    monkeypatch.setattr(novel_api._search_worker, "search_with_status", offline)
    assert [row["bookSourceName"] for row in source_mgr.load_enabled()] == ["启用副本"]
    group_id = save_group(client, "常读", "both").json["id"]
    response = search(client, group_id, "both")
    assert (response.status_code, calls) == (200, ["启用副本"])


@pytest.mark.parametrize("legacy_uid", [" atlas ", " "])
def test_legacy_uid_never_dispatches_outside_group(library, monkeypatch, legacy_uid):
    from server import novel_api

    client, install = library
    install("old.json", legacy_uid, bookSourceName="旧源")
    install("other.json", "atlas", bookSourceName="另一个来源")
    calls = []

    def offline(source, keyword):
        calls.append(source["uid"])
        return [], ""

    monkeypatch.setattr(novel_api._search_worker, "search_with_status", offline)
    saved = save_group(client, "只选旧源", legacy_uid)
    if saved.status_code == 200:
        search(client, saved.json["id"], legacy_uid)
    assert set(calls) <= {legacy_uid}, calls


def test_available_copy_channel_survives_capability_change(library, monkeypatch):
    from engine.manga.manager import adapter_class
    from server import capabilities

    client, _ = library
    caps = {name: {"available": True} for name in ("requests", "cryptography", "lxml", "playwright")}
    monkeypatch.setattr(capabilities, "probe", lambda: caps)
    saved = client.post(API, json={"op": "save", "name": "拷贝", "members": [{"kind": "manga", "key": "copymanga"}]})
    assert saved.status_code == 200
    caps["playwright_browser"] = {"available": True}
    assert adapter_class("copymanga") is not None
    assert capabilities.source_status("copymanga", caps)["status"] == "supported"
    member = client.get(API).json["groups"][0]["members"][0]
    assert member["key"] == "copymanga"
    assert member["state"] != "missing"


def test_view_all_reload_keeps_source_scope_after_removal(library, reader_browser):
    from engine import source_mgr

    client, install = library
    uid = "zh.wikisource.org"
    install("wiki.json", uid, bookSourceName="中文维基文库")
    install("other.json", "other")
    group_id = save_group(client, "常读", uid).json["id"]
    base, page = reader_browser
    requests = []

    def stream(route):
        requests.append(parse_qs(urlsplit(route.request.url).query))
        route.fulfill(content_type="text/event-stream", body='data: {"finished":true,"groups":[]}\n\n')

    page.route("**/api/search/stream?*", stream)
    page.goto(f"{base}/sources/groups?group={group_id}&q=钱彩")
    with page.expect_response(lambda response: "/api/search/stream?" in response.url):
        page.get_by_role("link", name="在此源查看全部").click()
    assert requests[0].get("source") == [uid]
    (Path(source_mgr.SOURCES_DIR) / "wiki.json").unlink()
    source_mgr.invalidate_sources_cache()
    page.reload()
    page.wait_for_function("""() => document.querySelector('#search-hint').textContent.includes('暂不可用')
                          || performance.getEntriesByType('resource')
                              .some(entry => new URL(entry.name).pathname === '/api/search/stream')""")
    assert all(request.get("source") == [uid] for request in requests), requests


def test_stale_editor_cannot_delete_a_different_revision_after_restore(library, tmp_path):
    import app

    other, _ = library
    editor = app.app.test_client()
    group_id = save_group(other, "备份时").json["id"]
    path = tmp_path / "source_groups.json"
    backup = path.read_bytes()

    def rename_current(name):
        revision = other.get(API).json["groups"][0]["revision"]
        result = other.post(API, json={"op": "save", "id": group_id, "revision": revision,
                                       "name": name, "members": []})
        assert result.status_code == 200

    rename_current("恢复前编辑")
    stale = editor.get(API).json["groups"][0]
    path.write_bytes(backup)
    rename_current("恢复后编辑")
    deleted = editor.post(API, json={"op": "remove", "id": stale["id"], "revision": stale["revision"]})
    remaining = other.get(API).json["groups"]
    assert (deleted.status_code, [g["name"] for g in remaining]) == (409, ["恢复后编辑"])


def test_author_lookup_uses_the_configuration_that_produced_the_hit(library, monkeypatch):
    from engine import search_service
    from server import novel_api

    client, install = library
    install("a.json", "same", bookSourceName="当前规则")
    install("b.json", "same", bookSourceName="已停规则", enabled=False)
    seen = []

    def search_hit(source, keyword):
        seen.append(("search", source["bookSourceName"]))
        return [{"name": keyword, "source_uid": source["uid"], "source_name": source["bookSourceName"],
                 "book_url": "https://example.org/no-author"}], ""

    class OfflineDetails:
        def __init__(self, source):
            self.name = source["bookSourceName"]

        def get_book(self, url, fast=False):
            seen.append(("detail", self.name))
            return SimpleNamespace(author=self.name, cover="", intro="", last_chapter="", chapter_count=0,
                                   word_count=0, update_time="")

    monkeypatch.setattr(novel_api._search_worker, "search_with_status", search_hit)
    monkeypatch.setattr(search_service, "SourceCrawler", OfflineDetails)
    group_id = save_group(client, "常读", "same").json["id"]
    result = search(client, group_id, "same")
    assert result.status_code == 200
    assert seen[0] == ("search", "当前规则")
    assert ("detail", "已停规则") not in seen, result.json["rows"]
