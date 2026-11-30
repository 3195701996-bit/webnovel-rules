from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit

import pytest

API = "/api/source-groups"


@pytest.fixture
def client(tmp_path, monkeypatch):
    import app
    from server import state
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    return app.app.test_client()


@pytest.fixture
def catalog(monkeypatch):
    from server import source_groups
    sources = {(kind, "same"): dict(kind=kind, key="same", name="同名源", state="ready")
               for kind in ("novel", "manga")}
    monkeypatch.setattr(source_groups, "_catalog", lambda: sources)
    return sources


def create(client, members, name="我的选集"):
    response = client.post(API, json=dict(op="save", name=name, members=list(members)))
    assert response.status_code == 200, response.json
    return response.json["id"]


def test_members_persist_across_clients_and_source_reimport(client, catalog, tmp_path, monkeypatch):
    import app
    from server import storage
    member = dict(kind="novel", key="same")
    key = create(client, [member, member, dict(kind="manga", key="same")])
    second = create(client, [member], "独立分组")
    other = app.app.test_client()
    missing = catalog.pop(("novel", "same"))
    both = other.get(API).json["groups"]
    assert [x["state"] for x in both[0]["members"]] == ["missing", "ready"]
    def save(revision, name):
        return other.post(API, json=dict(op="save", id=key, name=name, revision=revision, members=both[0]["members"]))
    revision = both[0]["revision"]
    assert save(revision, "阅读").status_code == 200
    assert save(revision, "覆盖旧数据").status_code == 409
    fresh = other.get(API).json["groups"][0]["revision"]
    assert save(fresh, "独立分组").status_code == 409
    catalog["novel", "same"] = dict(missing, name="新名称", state="disabled")
    assert other.get(API).json["groups"][0]["members"][0]["name"] == "新名称"
    assert other.get(f"{API}/{key}/search?kind=novel&source=same&q=test").status_code == 409
    assert other.post(API, json=dict(op="remove", id=key, revision=fresh)).status_code == 200
    assert other.get(API).json["groups"][0]["id"] == second
    assert list(catalog) == [("manga", "same"), ("novel", "same")]
    monkeypatch.setattr(storage, "DATA_DIR", str(tmp_path))
    assert "source_groups.json" in [r["name"] for r in storage.backup_scope()["include_detail"]["progress_files"]]


def test_group_edit_conflict_and_invalid_members(client, catalog):
    import app
    key = create(client, [])
    original_revision = client.get(API).json["groups"][0]["revision"]
    def rename(name):
        return app.app.test_client().post(API, json=dict(op="save", id=key, revision=original_revision, name=name, members=[])).status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(rename, ["a", "b"])) == [200, 409]
    for bad in (None, 17, [{"kind":"novel", "key":[]}], [{"kind":"other", "key":"same"}]):
        assert client.post(API, json=dict(op="save", name="a new group", members=bad)).status_code == 400
    assert client.post(API, json=dict(op="save", name="新分组", members=[{"kind":"novel","key":"gone"}])).status_code == 409


def test_scoped_search_with_real_novel_catalog(client):
    uid = "zh.wikisource.org"
    key = create(client, [dict(kind="novel", key=uid)])
    path = f"{API}/{key}/search"
    assert client.get(path, query_string=dict(q="钱彩", source="zh.wiki", kind="novel")).status_code == 404
    assert client.get(path, query_string=dict(q="钱彩", source=uid, kind="manga")).status_code == 404
    args = dict(source=uid, kind="novel")
    data = client.get(path, query_string=dict(args, q="钱彩")).json
    assert not data["warning"]
    assert [r["title"] for r in data["rows"]] == ["說岳全傳"]
    assert parse_qs(urlsplit(data["rows"][0]["href"]).query)["source_uid"] == [uid]
    assert client.get(path, query_string=dict(args, q="zz-no-match-9238")).json["rows"] == []


def test_failed_member_and_manga_identity(client, catalog, monkeypatch):
    from server import discovery_feed
    import app
    key = create(client, catalog.values())
    def lookup(query):
        assert query["source"] == "same"
        if query["q"] == "错源":
            return dict(results=[dict(title="夏", id="17", source="other")])
        if query["kind"] == "novel":
            return dict(groups=[], errors={"same":"连接失败"})
        return dict(results=[dict(title="夏", id="17", source="same")])
    monkeypatch.setattr(discovery_feed, "_lookup", lookup)
    path = f"{API}/{key}/search"
    assert client.get(path, query_string=dict(q="夏", source="same", kind="novel")).status_code == 502
    data = app.app.test_client().get(path, query_string=dict(q="夏", source="same", kind="manga")).json
    assert data["rows"][0]["href"] == "/manga_detail?source=same&id=17"
    assert client.get(path, query_string=dict(q="错源", source="same", kind="manga")).status_code == 502


def test_browser_create_search_open_exact_edition_change_and_delete(client, reader_browser):
    base, page = reader_browser
    page.set_viewport_size({"width":360,"height":780})
    page.goto(base + "/sources")
    page.get_by_role("link", name="我的来源分组").click()
    page.get_by_role("link", name="新建分组").click()
    page.get_by_label("分组名称").fill("常读")
    page.get_by_label("筛选来源").fill("维基文库")
    page.get_by_role("checkbox", name="小说 · 中文维基文库", exact=False).check()
    page.get_by_role("button", name="保存分组").click()
    page.get_by_role("heading", name="常读").wait_for()
    page.reload()
    page.get_by_label("组内搜索").fill("钱彩")
    page.get_by_role("button", name="搜索", exact=True).click()
    page.get_by_role("link", name="說岳全傳", exact=True).click()
    assert parse_qs(urlsplit(page.url).query)["source_uid"] == ["zh.wikisource.org"]
    page.go_back()
    page.get_by_role("link", name="编辑分组").click()
    page.get_by_label("分组名称").fill("常读小说")
    page.get_by_role("button", name="保存分组").click()
    page.get_by_role("heading", name="常读小说").wait_for()
    page.on("dialog", lambda dialog: dialog.accept())
    page.get_by_role("button", name="删除分组").click()
    page.get_by_text("还没有来源分组").wait_for()
    assert client.get(API).json["groups"] == []


def test_same_name_source_selection_survives_filter_and_partial_failure(client, catalog, monkeypatch, reader_browser):
    from server import discovery_feed
    catalog["novel", "twin"] = dict(kind="novel", key="twin", name="同名源", state="ready")
    seen = []
    def lookup(query):
        seen.append((query["kind"], query["source"]))
        if query["kind"] == "novel":
            return dict(groups=[], network_down=True)
        return dict(results=[dict(title="漫画结果", sources=[dict(source="same", id="234")])])
    monkeypatch.setattr(discovery_feed, "_lookup", lookup)
    base, page = reader_browser
    page.goto(base + "/sources/groups?new")
    page.get_by_label("分组名称").fill("混合组")
    page.get_by_role("checkbox", name="小说 · 同名源（twin）", exact=True).check()
    page.get_by_label("筛选来源").fill("漫画")
    page.get_by_role("checkbox", name="漫画 · 同名源", exact=True).check()
    page.get_by_role("button", name="保存分组").click()
    page.get_by_label("组内搜索").fill("夏")
    page.get_by_role("button", name="搜索", exact=True).click()
    page.get_by_text("当前网络无法连接来源").wait_for()
    link = page.get_by_role("link", name="漫画结果")
    assert link.get_attribute("href") == "/manga_detail?source=same&id=234"
    assert sorted(seen) == [("manga","same"),("novel","twin")]


def test_corrupt_group_store_is_reported_without_losing_data(client, tmp_path, catalog):
    path = tmp_path / "source_groups.json"
    raw = '{"old": {"name": "bad", "members": []}}'
    path.write_text(raw)
    assert client.get(API).status_code == 409
    assert client.post(API, json=dict(op="save", name="test", members=[])).status_code == 409
    assert path.read_text() == raw


def test_new_query_discards_pending_old_jobs_and_bounds_actual_network_work(client, monkeypatch, reader_browser):
    import threading
    import time
    from server import discovery_feed, source_groups
    members = [dict(kind="manga", key=str(i), name=str(i), state="ready") for i in range(5)]
    monkeypatch.setattr(source_groups, "_catalog", lambda: {("manga", m["key"]):m for m in members})
    group = create(client, members)
    started, release = threading.Event(), threading.Event()
    lock = threading.Lock()
    calls, active, peak = [], 0, 0

    def lookup(query):
        nonlocal active, peak
        with lock:
            calls.append((query["q"], query["source"]))
            active += 1
            peak = max(peak, active)
            if active == 3:
                started.set()
        try:
            if query["q"] == "旧":
                assert release.wait(10)
            return {"results":[dict(title=query["q"] + query["source"], id="one", source=query["source"])]}
        finally:
            with lock:
                active -= 1
    monkeypatch.setattr(discovery_feed, "_lookup", lookup)
    base, page = reader_browser
    page.goto(f"{base}/sources/groups?group={group}&q=旧")
    try:
        deadline = time.monotonic() + 5
        while not started.is_set() and time.monotonic() < deadline:
            page.wait_for_timeout(30)  # Let Playwright forward the isolated loopback requests.
        assert started.is_set()
        page.get_by_label("组内搜索").fill("新")
        page.get_by_role("button", name="搜索", exact=True).click()
        # Wait for the submitted query to reach the UI while the old servers still hold all slots.
        page.wait_for_url("**/*q=%E6%96%B0")
        assert page.get_by_text("正在搜索…", exact=True).count() == 5
    finally:
        release.set()
    page.get_by_role("link", name="新4", exact=True).wait_for()
    assert page.get_by_role("link", name="旧0", exact=True).count() == 0
    assert peak == 3
    assert sorted(source for q, source in calls if q == "旧") == ["0", "1", "2"]
    assert sorted(source for q, source in calls if q == "新") == ["0", "1", "2", "3", "4"]


def test_interim_numeric_revision_and_bad_display_name_are_recoverable(client, catalog, tmp_path):
    import json
    path = tmp_path / "source_groups.json"
    path.write_text(json.dumps({"old": dict(revision=2, name="旧分组", members=[dict(kind="novel", key="gone", name=123)])}))
    group = client.get(API).json["groups"][0]
    assert group["members"][0]["name"] == "gone"
    saved = client.post(API, json=dict(op="save", id="old", revision="2", name="可编辑", members=group["members"]))
    assert saved.status_code == 200
    assert len(saved.json["revision"]) == 32
    assert client.post(API, json=dict(op="remove", id="old", revision=2)).status_code == 409
