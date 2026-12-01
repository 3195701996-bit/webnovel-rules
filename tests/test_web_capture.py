from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from io import BytesIO

import pytest

from engine import opds
from server import shelves
from test_book_transfer import libraries as libraries

URL = "https://field.example/serial?id=2"
CLIP = "/api/web-captures"


def preview(client, **change):
    data = dict(url=URL, title="航线 / 当日记录", scope="selection", text="潮水退去。\n测点🧭保留。")
    data.update(change)
    return client.post(CLIP + "/preview", json=data)


def save(client, item):
    return client.post(CLIP, json={k: item[k] for k in ("url", "title", "scope", "text", "revision")})


def test_local_identity_concurrency_range_and_later(libraries, monkeypatch):
    client, use = libraries
    root = use("capture")
    monkeypatch.setattr(opds, "resource", lambda *a, **kw: pytest.fail("保存选段或确认不应读取网页"))
    result = preview(client, url="https://FIELD.example:443/serial?id=2#section")
    assert result.status_code == 200
    item = result.json
    assert item["url"] == URL and not item["existing"] and item["versions"] == 0
    assert not (root / "books").exists()
    changed = dict(item, text="预览后另改")
    assert save(client, changed).status_code == 409
    from app import app
    with ThreadPoolExecutor(max_workers=4) as pool:
        saved = list(pool.map(lambda _: save(app.test_client(), item), range(4)))
    assert sorted(r.status_code for r in saved) == [200, 200, 200, 201]
    key = saved[0].json["key"]
    assert {r.json["key"] for r in saved} == {key}
    p = preview(client).json
    assert p["existing"] and p["versions"] == 1
    changed = preview(client, text="新潮位。").json
    assert not changed["existing"] and changed["versions"] == 1
    newer = save(client, changed).json["key"]
    other = save(client, preview(client, url=URL + "2").json).json["key"]
    link = save(client, preview(client, scope="link", text="").json).json["key"]
    assert len({key, newer, other, link}) == 4
    assert preview(client).json["versions"] == 3
    assert "新潮位" not in client.get("/api/books/" + key + "/original").data.decode()
    assert client.get("/api/books/" + key).json["name"] == "航线 / 当日记录"
    assert client.get("/api/books/" + key).json["web_capture"] == {"url": URL, "label":"网页选段"}
    assert {v["key"] for v in client.get("/api/shelves/later").json["entries"]} == {key, newer, other, link}


def test_article_offline_confirmation_and_retry_membership(libraries, monkeypatch):
    client, use = libraries
    use("capture")
    calls = []
    @contextmanager
    def resource(url, limit, seconds, *, include_charset):
        calls.append(url)
        yield url, "text/html; charset=gb18030", BytesIO(
            "<html><title>潮位</title><nav>页面导航</nav><article><p>现场测量。</p><p>第二段。</p>"
            "<aside>推荐</aside></article></html>".encode("gb18030"))
    monkeypatch.setattr(opds, "resource", resource)
    response = client.post(CLIP + "/preview", json={"url": URL, "scope": "article"})
    assert response.status_code == 200
    item = response.json
    assert item["title"] == "潮位" and item["text"] == "现场测量。\n\n第二段。"
    def unavailable(*a, **kw):
        raise opds.CatalogUnavailable("服务离线")
    monkeypatch.setattr(opds, "resource", unavailable)
    assert client.post(CLIP + "/preview", json={"url": URL, "scope": "article"}).status_code == 502
    def broken(*args):
        raise OSError("暂时无法写入")
    with monkeypatch.context() as patch:
        patch.setattr(shelves, "add_local_novel_to_later", broken)
        partial = save(client, item)
    assert partial.status_code == 503 and partial.json["key"]
    saved = save(client, item)
    assert saved.status_code == 200 and saved.json["key"] == partial.json["key"]
    assert len(client.get("/api/shelves/later").json["entries"]) == 1 and calls == [URL]


@pytest.mark.parametrize("updates,status", [
    ({"url":"这不是网页地址"},400), ({"scope":"selection","text":" \n "},422),
    ({"scope":"link"},400), ({"scope":"article","text":""},422), ({"text":"字"*200001},422),
])
def test_invalid_draft_never_creates_book(libraries, updates, status):
    client, use = libraries
    root = use("reject")
    assert preview(client, **updates).status_code == status
    assert not (root / "books").exists()


def test_transfer_retains_source_and_content_identity(libraries):
    from test_book_transfer import confirm, export, stage
    client, use = libraries
    use("one")
    item = preview(client).json
    saved = save(client, item).json
    key = saved["key"]
    package = export(client, kind="novel", key=key)
    use("two")
    assert confirm(client, stage(client, package)).status_code == 200
    restored = client.get("/api/books/" + key).json
    assert restored["web_capture"] == {"url": URL, "label": "网页选段"}
    assert item["text"] in client.get("/api/books/" + key + "/original").data.decode()
    assert preview(client).json["existing"] and save(client, item).json["key"] == key


def test_hash_routed_serials_keep_distinct_sources(libraries):
    client, use = libraries
    use("hash-serial")
    for chapter in ("1", "2"):
        url = "https://field.example/#/chapter/" + chapter
        item = preview(client, url=url).json
        assert item["url"] == url and item["versions"] == 0
        assert save(client, item).status_code == 201
