from concurrent.futures import ThreadPoolExecutor
import json

import pytest


@pytest.fixture
def store(tmp_path, monkeypatch):
    import app
    from server import manga_api
    monkeypatch.setattr(manga_api, "MANGA_DIR", str(tmp_path))
    monkeypatch.setattr(manga_api, "MANGA_HISTORY_FILE", str(tmp_path / "_history.json"))
    monkeypatch.setattr(manga_api, "MANGA_FAV_FILE", str(tmp_path / "_favorites.json"))
    return app.app, tmp_path


def test_bookmark_identity_note_and_retry(store):
    app, root = store
    client = app.test_client()
    path = "/api/manga/copymanga/book/bookmarks"
    alias = path.replace("copymanga/", "copymanga_web/")
    body = dict(chapter_id="卷?一#%3", page=3, label="第一卷")
    mark = client.post(alias, json=body).get_json()["id"]
    item = path + "/" + mark
    assert client.post(item, json={"note":"画面构图"}).status_code == 200
    assert client.post(path, json=body).get_json()["id"] == mark
    assert client.post(item, json={}).status_code == 400
    assert client.post(item, json={"note":"字" * 501}).status_code == 400
    row, = client.get(alias).get_json()["items"]
    assert (row["id"], row["note"], row["page"]) == (mark, "画面构图", 3)
    assert not client.get(path.replace("/book/", "/other/")).get_json()["items"]
    for invalid in (True, -1, 0, 1.2, "3", 2**31):
        assert client.post(path, json=dict(body, page=invalid)).status_code == 400
    assert client.delete(item).status_code == client.delete(item).status_code == 200
    assert client.post(item, json={"note":"旧窗口"}).status_code == 404
    assert not client.get(alias).get_json()["items"]
    assert not (root / "_history.json").exists()
    assert not (root / "_favorites.json").exists()


def test_mark_writes_merge_and_keep_corrupt_store(store):
    app, root = store
    path = "/api/manga/jm/JM123/bookmarks"
    body = dict(chapter_id="ch", label="第一话")
    def save(i):
        with app.test_client() as client:
            return client.post(path, json=dict(body, page=i)).get_json()["id"]
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert len(set(pool.map(save, list(range(1, 13)) * 2))) == 12
    c = app.test_client()
    assert len(c.get(path.replace("/JM123/", "/123/")).get_json()["items"]) == 12
    db = root / "_bookmarks.json"
    for bad in (b"{", b"[]", json.dumps({"jm:123":{"broken":{}}}).encode()):
        db.write_bytes(bad)
        assert c.get(path).status_code == c.post(path, json=dict(body, page=2)).status_code == 409
        assert db.read_bytes() == bad
