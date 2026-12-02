"""Offline co-reading across two local libraries, checked against actual passage records."""

from concurrent.futures import ThreadPoolExecutor
import json
from uuid import uuid4
from urllib.parse import quote

import pytest

from engine import buddy_notes, novel_recap
from test_book_transfer import libraries as libraries
from test_novel_annotations import book, cache, library as library, write_catalog


MESSAGE = "关于解开绳结的人，我有另一种猜测。"
OTHER = "这是我自己留下的另一条。"
LINE = "𠮷在北岸的旧桥向晚归的人递了一把钥匙。"


def get(client, url, **params):
    resp = client.get(url, query_string=params)
    assert resp.status_code == 200 and resp.cache_control.no_store, resp.data
    return resp.json


def report(client, base, chapter, segments):
    page = client.get(f"{base}/chapter/{chapter}").json
    result = client.post(
        base + "/recap/passages",
        json={
            "chapter_url": page["url"],
            "revision": page["revision"],
            "passages": [dict(paragraph=p, start=a, end=b) for p, a, b in segments],
        },
    )
    assert result.status_code == 200, result.data


def add(client, base, text=MESSAGE):
    url = base + "/buddy-notes"
    page = get(client, url)
    pos = page["positions"][0]
    resp = client.post(url, json=dict(edition=page["edition"], position=pos, text=text))
    assert resp.status_code == 200, resp.data
    return resp.json["id"]


def pack(client, base, ids):
    url = base + "/buddy-notes"
    resp = client.post(url + "/export", json=dict(edition=get(client, url)["edition"], ids=ids))
    assert resp.status_code == 200 and resp.cache_control.no_store
    assert resp.headers["Content-Disposition"].startswith("attachment;")
    return resp.json


@pytest.fixture
def twins(library):
    c, root = library
    a, _, chapter, other = book(root, key="author", lines=[LINE])
    b, dest, _, _ = book(root, key="guest", lines=[LINE])
    report(c, a, 1, [(0, 2, 9)])
    ident = add(c, a)
    extra = add(c, a, OTHER)
    file = pack(c, a, [ident])
    encoded = json.dumps(file, ensure_ascii=False)
    assert OTHER not in encoded and LINE[2:9] not in encoded and chapter["url"] not in encoded
    assert "同名的书" not in encoded and extra not in encoded
    return c, a, b, dest, chapter, other, file


def test_jump_reread_reorder_revision_and_partial_ranges(twins):
    c, _, b, dest, chapter, other, file = twins
    url = b + "/buddy-notes"
    preview = c.post(url + "/preview", json=file)
    assert preview.json == dict(ok=True, title="同名的书", new=1, existing=0, visible=0, locked=1)
    assert not (dest / buddy_notes.STORE).exists()
    assert c.post(url + "/import", json=file).json == preview.json
    report(c, b, 2, [(0, 0, 2)])
    report(c, b, 1, [(0, 2, 4), (0, 5, 9)])
    listing = get(c, url)
    assert listing["items"] == [] and listing["locked"] == 1
    assert MESSAGE not in str(listing) and file["notes"][0]["id"] not in str(listing)
    write_catalog(dest, [other, chapter])
    assert get(c, url)["items"] == []
    report(c, b, 2, [(0, 4, 5)])
    (item,) = get(c, url)["items"]
    assert item["text"] == MESSAGE and not item["own"] and item["chapter"] == chapter["name"]
    report(c, b, 1, [(0, 0, 1)])
    assert get(c, url)["items"] == [item]
    assert c.post(url + "/import", json=file).json == dict(
        ok=True, title="同名的书", new=0, existing=1, visible=1, locked=0
    )
    assert c.post(url + "/export", json=dict(edition=file["edition"], ids=[item["id"]])).status_code == 409
    cache(dest, chapter["url"], chapter["name"] + "\n" + LINE + "另一版本。")
    report(c, b, 2, [(0, 0, 10)])
    assert get(c, url)["locked"] == 1 and not get(c, url)["items"]
    assert c.delete(url + "/" + item["id"], query_string={"edition": file["edition"]}).status_code == 200
    assert get(c, url)["locked"] == 0


def test_same_title_foreign_edition_and_atomic_conflicts(twins):
    c, _, b, dest, chapter, other, file = twins
    url = b + "/buddy-notes"
    write_catalog(dest, [chapter, other], source="second")
    for action in ("preview", "import"):
        resp = c.post(f"{url}/{action}", json=file)
        assert resp.status_code == 409 and MESSAGE not in str(resp.json)
    assert not (dest / buddy_notes.STORE).exists()
    write_catalog(dest, [chapter, other])
    assert c.post(url + "/import", json=file).json["new"] == 1
    (note,) = file["notes"]
    new = {**note, "id": uuid4().hex}
    clash = {**note, "text": "同一标识的另一条留言"}
    for action in ("preview", "import"):
        assert c.post(f"{url}/{action}", json={**file, "notes": [new, clash]}).status_code == 409
        assert get(c, url)["locked"] == 1

    # Real simultaneous imports must observe the first import or create the row once.
    def receive(_):
        with c.application.test_client() as other_client:
            response = other_client.post(url + "/import", json={**file, "notes": [new]})
            assert response.status_code == 200
            return response.json["new"]

    with ThreadPoolExecutor(4) as workers:
        assert sum(workers.map(receive, range(6))) == 1
    assert get(c, url)["locked"] == 2


def test_missing_ambiguous_and_new_image_markers_hide_received_note(twins):
    c, _, b, dest, chapter, other, file = twins
    url = b + "/buddy-notes"
    assert c.post(url + "/import", json=file).status_code == 200
    report(c, b, 1, [(0, 0, 10)])
    assert get(c, url)["locked"] == 0
    for now in ([other], [chapter, chapter], [{**chapter, "images": {LINE: "image.png"}}, other]):
        write_catalog(dest, now)
        listing = get(c, url)
        assert listing["locked"] == 1 and not listing["items"]
        assert MESSAGE not in str(listing)


def test_paging_sparse_library_opens_only_selected_read_chapter(library, monkeypatch):
    c, root = library
    base, dest, chapter, second = book(root, lines=[LINE] * 55)
    chapters = (
        [chapter] + [dict(url=f"urn:appendix:{i}", name=f"档案第{i}章") for i in range(1200)] + [second]
    )
    write_catalog(dest, chapters)
    report(c, base, 1, [(p, 0, 8) for p in range(55)])
    opened = []
    original = novel_recap._chapter

    def observe(directory, catalog, index, urls, ambiguous):
        opened.append(index)
        return original(directory, catalog, index, urls, ambiguous)

    monkeypatch.setattr(novel_recap, "_chapter", observe)
    url = base + "/buddy-notes"
    page = get(c, url, chapter_url=chapter["url"], position_page=2)
    assert [p["paragraph"] for p in page["positions"]] == list(range(24, 48))
    assert page["more_positions"] and opened == [1]
    final = get(c, url, chapter_url=chapter["url"], position_page=3)
    assert not final["more_positions"] and len(final["positions"]) == 7
    assert opened == [1, 1]


def test_input_bounds_private_requests_and_damaged_identity(twins):
    c, a, _, dest, _, _, file = twins
    url = a + "/buddy-notes"
    (note,) = file["notes"]
    for changes in (
        {"text": " "},
        {"text": "x" * 2001},
        {"start": True},
        {"paragraph": -1},
        {"end": 0},
        {"chapter": "bad"},
    ):
        assert c.post(url + "/import", json={**file, "notes": [{**note, **changes}]}).status_code == 400
    for data in (dict(notes=[note] * 129), dict(version=True), dict(notes=[]), dict(notes=[note, note])):
        assert c.post(url + "/import", json={**file, **data}).status_code == 400
    resp = c.post(url + "/import", data=b" " * (513 * 1024), content_type="application/json")
    assert resp.status_code == 413 and resp.json["ok"] is False
    resp = c.post(url + "/import", data=b"[" * 1500 + b"]" * 1500, content_type="application/json")
    assert resp.status_code == 400 and resp.is_json
    assert c.get(url, headers={"X-Reader-Private": "1"}).status_code == 409
    assert c.post(url + "/import?private=1", json=file).status_code == 409
    assert c.get(url, query_string={"position_page": "0"}).status_code == 400
    assert c.get(url, query_string={"chapter_url": "urn:unknown"}).status_code == 409
    for bad in ({"book": ["bad"]}, {"local_import": ["bad"]}, {"book": {"name": "只有书名"}}):
        (dest / "_state.json").write_text(json.dumps({"chapters": [], **bad}))
        assert c.get("/api/books/guest/buddy-notes").status_code == 409


def test_imported_txt_two_independent_libraries_same_content_new_filename(libraries):
    c, use = libraries
    text = "第一章 北岸\n" + LINE + "\n第二章 归途\n雨停了。"

    def import_book(filename, content):
        result = c.post("/api/books/import", query_string=dict(filename=filename), data=content.encode())
        assert result.status_code == 201, result.data
        return "/api/books/" + quote(result.json["key"], safe="")

    use("sender")
    a = import_book("北岸.txt", text)
    report(c, a, 1, [(0, 1, 8)])
    file = pack(c, a, [add(c, a)])
    use("recipient")
    b = import_book("重新命名.txt", text)
    url = b + "/buddy-notes"
    assert c.post(url + "/import", json=file).json["locked"] == 1
    report(c, b, 2, [(0, 0, 2)])
    assert get(c, url)["items"] == []
    report(c, b, 1, [(0, 1, 8)])
    assert get(c, url)["items"][0]["text"] == MESSAGE
    changed = import_book("北岸.txt", text + "桥已拆除。")
    assert c.post(changed + "/buddy-notes/preview", json=file).status_code == 409


def test_each_required_wire_field_rejected_at_actual_endpoints(twins):
    from copy import deepcopy
    client, author, guest, directory, _, _, attachment = twins
    base = author + "/buddy-notes"
    position = get(client, base)["positions"][0]
    # Inputs are taken from a real read passage and a downloaded export attachment.
    create = dict(edition=attachment["edition"], position=position, text=MESSAGE)
    export = dict(edition=attachment["edition"], ids=[attachment["notes"][0]["id"]])
    for endpoint, body, nested, fields in [
        (base, create, None, create.keys()),
        (base, create, "position", ("chapter_url", "revision", "paragraph", "start", "end")),
        (base + "/export", export, None, export.keys()),
        *((guest + "/buddy-notes/" + action, attachment, nested, fields)
          for action in ("preview", "import")
          for nested, fields in [(None, attachment.keys()), ("notes", attachment["notes"][0].keys())]),
    ]:
        for key in fields:
            changed = deepcopy(body)
            target = changed["notes"][0] if nested == "notes" else changed[nested] if nested else changed
            del target[key]
            response = client.post(endpoint, json=changed)
            assert response.status_code in (400, 409), (endpoint, nested, key, response.json)
            assert MESSAGE not in str(response.json)
    assert not (directory / buddy_notes.STORE).exists()
