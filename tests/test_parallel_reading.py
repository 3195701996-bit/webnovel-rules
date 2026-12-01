import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from engine import novel_locations
from engine.app_utils import cache_key_of


@pytest.fixture(name="pair_library")
def make_pair_library(tmp_path, monkeypatch):
    from app import app
    from server import novel_api, state
    books = tmp_path / "books"
    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(books))
        monkeypatch.setattr(module, "DATA_DIR", str(tmp_path))
        monkeypatch.setattr(module, "BOOK_PROGRESS_FILE", str(tmp_path / "progress.json"))
    client = app.test_client()
    keys = []
    for edition in ("手稿", "校订", "附录"):
        chapters = []
        for chapter in ("第一章 踏勘", "第二章 放样"):
            body = "\n".join(f"{edition}记录 {i:02}。岸线按当日潮位复测，沿岸逐点核对坐标。"
                             for i in range(80))
            chapters.append(chapter + "\n" + body)
        filename = "测站附录.txt" if edition == "附录" else "岸线测绘.txt"
        imported = client.post("/api/books/import", query_string={"filename":filename},
                               data="\n".join(chapters).encode())
        assert imported.status_code == 201, imported.json
        keys.append(imported.json["key"])
    return client, keys, books


def endpoint(key):
    return f"/api/books/{key}/parallel-reading"


def cursor(client, key, index, paragraph):
    ch = client.get(f"/api/books/{key}/chapter/{index}").json
    return dict(chapter_url=ch["url"], revision=ch["revision"], index=index, paragraph=paragraph, fraction=275)


def test_pair_retains_per_edition_cursors_on_switch_and_preserves_normal_progress(pair_library):
    client, (a, b, c), _ = pair_library
    path = endpoint(a)
    assert client.get(path).json == dict(ok=True, revision=0, left_key=a, right_key=None, active="left", positions={})
    assert client.post(f"/api/books/{a}/progress", json=dict(idx=1, pct=24)).status_code == 200
    normal = client.get(f"/api/books/{a}/progress").json
    first, second = cursor(client, a, 2, 12), cursor(client, b, 1, 32)
    def save(rev, **body):
        response = client.post(path, json=dict(revision=rev, **body))
        assert response.status_code == 200, response.json
        return response.json
    assert save(0, right_key=b, active="right", positions={a:first, b:second})["positions"] == {a:first, b:second}
    assert save(1, right_key=c)["positions"] == {a:first}
    assert save(2, left_key=b, right_key=a)["positions"] == {b:second, a:first}
    assert client.get(path).json["active"] == "right"
    assert client.get(endpoint(c)).json["revision"] == 0
    assert client.get(f"/api/books/{a}/progress").json == normal


def test_moved_revised_missing_and_ambiguous_chapters(pair_library):
    client, (a, b, c), books = pair_library
    location = cursor(client, b, 1, 6)
    store = books / b / "_state.json"
    metadata = json.loads(store.read_text())
    metadata["chapters"].reverse()
    store.write_text(json.dumps(metadata))
    reply = client.post(endpoint(a), json=dict(revision=0, right_key=b, positions={b:location}))
    assert reply.json["positions"][b]["index"] == 2
    original = reply.json
    body = books / b / (cache_key_of(location["chapter_url"]) + ".cache")
    content = body.read_bytes()
    for mutation in ("edit", "duplicate", "remove"):
        if mutation == "edit":
            body.write_text("修订正文。")
        elif mutation == "duplicate":
            metadata["chapters"].append(metadata["chapters"][-1])
            store.write_text(json.dumps(metadata))
        else:
            body.unlink()
        stale = client.post(endpoint(a), json=dict(revision=1, positions={b:location}))
        assert stale.status_code == 409 and stale.json["code"] == "position_changed"
        assert client.get(endpoint(a)).json == original
        if mutation == "edit":
            body.write_bytes(content)
        if mutation == "duplicate":
            metadata["chapters"].pop()
            store.write_text(json.dumps(metadata))


def test_conflicts_validation_corrupt_store_and_atomic_updates(pair_library):
    client, (a, b, c), books = pair_library
    from app import app
    def compete(key):
        with app.test_client() as other:
            return other.post(endpoint(a), json=dict(revision=0, right_key=key)).status_code
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(compete, [b, c])) == [200, 409]
    state = client.get(endpoint(a)).json
    other = c if state["right_key"] == b else b
    pos = cursor(client, a, 1, 0)
    for change in (dict(right_key=a), dict(positions={other:cursor(client, other, 1, 0)}),
                   dict(positions={a:dict(pos, paragraph=True)}), dict(left_key="../xx"), dict(active="top")):
        assert client.post(endpoint(a), json=dict(revision=1, **change)).status_code == 400
    assert client.post(endpoint(a), json=dict(revision=1, right_key="missing")).status_code == 404
    assert client.post(endpoint(a), json=dict(revision=1, positions={a:dict(pos, paragraph=1000)})).status_code == 409
    assert client.get(endpoint(a)).json == state
    path = books.parent / "parallel_reading" / (novel_locations.digest(a) + ".json")
    path.write_text("{")
    assert client.get(endpoint(a)).status_code == 503
    assert client.post(endpoint(a), json=dict(revision=1, right_key=b)).status_code == 503
    assert path.read_text() == "{"
