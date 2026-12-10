import json
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

from test_book_transfer import libraries as libraries  # noqa: PLC0414
from test_edition_links import change
from server import manga_api, state

A = dict(kind="manga", key="harbor", source="baozi", title="灯塔")
B = dict(A, source="mangadex")
API = "/api/manga/merged-catalog"


def read(client, **kwargs):
    return client.get(API, query_string=dict(source=A["source"], key=A["key"], **kwargs))


@pytest.fixture
def editions(libraries, monkeypatch):
    client, use = libraries
    root = use("charts")
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda key: SimpleNamespace(name=key))
    monkeypatch.setattr(state, "_manga_chapters_cache", {})
    def catalog(work, volumes=(), chapters=()):
        path = root / "manga" / "_cache" / work["source"] / work["key"] / "_info_full.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = dict(id=work["key"], source=work["source"], title=work["title"], volumes=[
            dict(id=i, name=n) for i,n in volumes], chapters=[
            dict(id=row[0], name=row[1], group=row[2] if len(row)>2 else "") for row in chapters])
        if work["source"] == "mangadex":
            for chapter in payload["chapters"]:
                chapter["release"] = {"language": "zh"}
        path.write_text(json.dumps(dict(ts=time.time(), data=payload)))
    return client, catalog


def test_reader_links_editions_then_reads_exclusive_and_ambiguous_chapters(editions):
    client, catalog = editions
    catalog(A, [("v", "第1卷")], [("c", "第03話"), ("s", "第3话", "番外"), ("r", "第4-5话")])
    catalog(B, [], [("other3", "第3话 海面"), ("other3b", "第3话 海底"), ("new", "第6话"), ("f", "第4话")])
    assert read(client).json["linked"] is False
    change(client, A, "link", other=B)
    result = read(client).json
    assert result["linked"] and all(e["available"] for e in result["editions"])
    assert result["items"][0]["label"] == "第1卷"
    by_id = {c["id"]: row for row in result["items"] for c in row["choices"]}
    assert by_id["c"]["conflict"]
    assert by_id["c"]["choices"][0]["id"] == "c"
    assert {c["id"] for c in by_id["c"]["choices"]} == {"c", "other3", "other3b"}
    for choice in by_id["c"]["choices"]:
        detail = client.get("/api/manga/" + choice["source"] + "/" + choice["key"]).json
        assert (detail["volumes"] + detail["chapters"])[choice["index"]]["id"] == choice["id"]
    for ident in ("v", "r", "s", "f", "new"):
        assert [c["id"] for c in by_id[ident]["choices"]] == [ident]
    assert read(client, q="海底").json["items"] == [by_id["c"]]
    assert not Path(manga_api.MANGA_HISTORY_FILE).exists()
    assert not Path(manga_api.MANGA_FAV_FILE).exists()


def test_reordered_or_unlinked_edition_invalidates_the_next_page(editions):
    client, catalog = editions
    rows = [(str(i), f"第{i}话") for i in range(1,121)]
    catalog(A, chapters=rows)
    catalog(B, chapters=[("one", "第1话")])
    change(client, A, "link", other=B)
    page = read(client).json
    assert (len(page["items"]), page["total"], page["next_offset"]) == (100, 120, 100)
    end = read(client, offset=100, revision=page["revision"]).json
    assert [c["label"] for c in end["items"]] == [n for _,n in rows[100:]]
    assert end["next_offset"] is None
    catalog(B, chapters=[("insert", "第0话"), ("one", "第1话")])
    assert read(client, offset=100, revision=page["revision"]).status_code == 409
    previous = read(client).json["revision"]
    change(client, B, "unlink")
    assert read(client, revision=previous).status_code == 409


def test_local_catalog_skips_online_exclusives_and_handles_missing_editions(editions, monkeypatch):
    client, catalog = editions
    catalog(A, chapters=[("remote", "第9话")])
    catalog(B, chapters=[("remote", "第9话")])
    change(client, A, "link", other=B)
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda *a: pytest.fail("offline called the provider"))
    result = read(client, local="1").json
    assert result["linked"]
    assert result["items"] == []
    assert all(e["local"] and not e["available"] and e["reason"] for e in result["editions"])
    assert all("catalog=local" in e["detail_url"] for e in result["editions"])
    assert read(client, local="other").status_code == 400
    assert read(client, offset="-20").status_code == 400


def test_combined_local_view_keeps_readable_partial_chapters_in_their_own_source(editions, monkeypatch):
    from test_manga_comicinfo_api import image

    client, _ = editions
    for work, ident, count in ((A, "sheet", 3), (B, "sheet", 1)):
        book = Path(manga_api.MANGA_DOWNLOADS_DIR) / work["source"] / work["key"]
        folder = book / ident
        folder.mkdir(parents=True)
        (folder / "0000.png").write_bytes(image("navy" if work == A else "olive"))
        (book / "_info.json").write_text(json.dumps({
            "source": work["source"], "title": "海图",
            "chapters": [{"id": ident, "name": "第1话", "download_page_count": count},
                         {"id": "empty", "name": "第2话", "download_page_count": 1}]}))
    change(client, A, "link", other=B)
    monkeypatch.setattr(manga_api, "_manga_adapter", lambda *a: pytest.fail("offline called the provider"))
    payload = read(client, local="1").json
    row, = payload["items"]
    assert row["label"] == "第1话" and row["conflict"]
    assert [(c["source"], c["key"], c["id"], c["index"], c["local"]) for c in row["choices"]] == [
        (A["source"], A["key"], "sheet", 0, True), (B["source"], B["key"], "sheet", 0, True)]
