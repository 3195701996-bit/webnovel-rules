from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import sqlite3

import pytest

from server import state

URL = "/api/edition-links"
TITLE = "海湾测量报告"
A = dict(kind="novel", title=TITLE, source="survey", url="https://data.example/editions/single")
B = dict(A, url="https://data.example/editions/collected")
C = dict(A, source="other")


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(state, "BOOKS_DIR", str(tmp_path / "books"))
    return app.test_client()


def group(c, work):
    params = dict(work)
    if "local" in params:
        params["local"] = int(params["local"])
    response = c.get(URL, query_string=params)
    assert response.status_code == 200, response.json
    assert response.cache_control.no_store
    return response.json


def change(c, work, action, **opts):
    body = dict(work=work, action=action, revision=group(c, work)["revision"], **opts)
    if "other" in opts:
        body["other_revision"] = group(c, opts["other"])["revision"]
    response = c.post(URL, json=body)
    assert response.status_code == 200, response.json
    return response.json


def test_explicit_link_does_not_join_names_or_sources(library, tmp_path):
    assert group(library, A)["revision"] == group(library, B)["revision"] == "0"
    assert not list(tmp_path.iterdir())
    change(library, B, "label", label="合订本")
    change(library, B, "own", owned=True)
    linked = change(library, A, "link", other=B)
    assert [(r["current"], r["owned"], r["label"]) for r in linked["editions"]] == [
        (True, False, ""), (False, True, "合订本")]
    assert group(library, C)["revision"] == "0"
    change(library, B, "prefer")
    assert [r["preferred"] for r in group(library, A)["editions"]] == [False, True]
    split = change(library, B, "unlink")
    assert len(split["editions"]) == 1 and split["editions"][0]["owned"]
    assert split["editions"][0]["preferred"] and split["editions"][0]["label"] == "合订本"
    assert group(library, A)["revision"] == "0"
    change(library, B, "clear_preferred")
    change(library, B, "own", owned=False)
    assert change(library, B, "label", label="")["revision"] == "0"
    with sqlite3.connect(tmp_path / "edition_links.sqlite3") as db:
        assert db.execute("SELECT count(*) FROM editions").fetchone() == (0,)


def test_merge_groups_and_stale_candidate(library):
    fourth = dict(B, source="other")
    change(library, A, "link", other=B)
    change(library, A, "prefer")
    change(library, C, "link", other=fourth)
    snapshot = group(library, C)
    change(library, fourth, "prefer")
    stale = library.post(URL, json=dict(action="link", work=A, other=C,
                         revision=group(library, A)["revision"], other_revision=snapshot["revision"]))
    assert stale.status_code == 409 and len(group(library, A)["editions"]) == 2
    merged = change(library, A, "link", other=C)
    assert len(merged["editions"]) == 4
    assert [r["url"] for r in merged["editions"] if r["preferred"]] == [A["url"]]
    assert change(library, C, "link", other=B)["revision"] == merged["revision"]
    change(library, B, "prefer")
    assert [r["key"] for r in group(library, C)["editions"] if r["preferred"]] == [group(library, B)["editions"][0]["key"]]


def test_concurrent_changes_of_two_members_only_one_applies(library):
    from app import app
    revision = change(library, A, "link", other=B)["revision"]

    def update(work):
        return app.test_client().post(URL, json=dict(action="prefer", work=work, revision=revision)).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(update, [A, B])) == [200, 409]
    assert sum(row["preferred"] for row in group(library, A)["editions"]) == 1


def test_manga_aliases_disk_failure_and_invalid_references(library, tmp_path):
    comic = dict(kind="manga", source="copymanga", key="survey", title=TITLE)
    change(library, comic, "own", owned=True)
    alias = dict(comic, source="copymanga_web")
    assert group(library, alias)["editions"][0]["owned"]
    for other in (comic, alias, A):
        other_group = group(library, other)
        assert library.post(URL, json=dict(action="link", work=comic, other=other,
                            revision=group(library, comic)["revision"], other_revision=other_group["revision"])).status_code == 400
    for work in (None, dict(A, key="../outside"), dict(comic, key="\udfff"), dict(A, url="file:///test")):
        assert library.post(URL, json=dict(action="own", work=work, owned=True, revision="0")).status_code == 400
    store = tmp_path / "edition_links.sqlite3"
    store.write_bytes(b"damaged archive")
    assert library.get(URL, query_string=A).status_code == 503
    assert library.post(URL, json=dict(action="own", work=A, owned=True, revision="0")).status_code == 503
    assert store.read_bytes() == b"damaged archive"


def test_distinct_downloaded_volumes_keep_their_pages_and_cover(isolated_comic_library, monkeypatch):
    from test_cbz_import import archive, png

    client, root = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(root))
    editions = []
    for number, color in [(3, "red"), (5, "blue")]:
        xml = f"<ComicInfo><Title>{TITLE}</Title></ComicInfo>"
        raw = archive([("ComicInfo.xml", xml)] + [(f"测量图/{i}.png", png(color)) for i in range(number)])
        imported = client.post("/api/manga/import?filename=survey.cbz", data=raw)
        assert imported.status_code == 201
        key = imported.json["key"]
        path = "/api/manga/local_cbz/" + key
        detail = client.get(path + "?catalog=local").json
        chapter = detail["chapters"][0]["id"]
        work = dict(kind="manga", source="local_cbz", key=key, title=detail["title"], local=True)
        editions.append((work, path, chapter))
        assert client.post("/api/manga/history", json=dict(source="local_cbz", comic_id=key, chapter_id=chapter,
                           idx=0, pos=str(number-1), title=TITLE, chapter_label="测量图")).status_code == 200
    single, collection = editions[0][0], editions[1][0]
    before = (root / "history.json").read_bytes()
    change(client, single, "link", other=collection)
    change(client, single, "label", label="单行本")
    change(client, collection, "label", label="合订本")
    change(client, single, "own", owned=True)
    preferred = change(client, collection, "prefer")
    assert [row["label"] for row in preferred["editions"] if row["preferred"]] == ["合订本"]
    personal = editions[1][1] + "/personal-metadata"
    result = client.post(personal, data=dict(title=TITLE, description="", revision="0",
                         cover_file=(BytesIO(png("green")), "cover.png")), content_type="multipart/form-data")
    assert result.status_code == 200, result.json
    assert client.get(personal + "/cover").status_code == 200
    assert group(client, single)["revision"] == preferred["revision"]
    for (work, path, chapter), position in zip(editions, (2, 4)):
        record = client.get("/api/manga/history", query_string=dict(source="local_cbz", comic_id=work["key"])).json
        assert (record["history"][0]["chapter_id"], record["history"][0]["pos"]) == (chapter, str(position))
        pages = client.get(path + "/chapter/" + chapter + "/urls").json
        assert len(pages["images"]) == position+1
    change(client, single, "unlink")
    assert (root / "history.json").read_bytes() == before
    assert group(client, single)["editions"][0]["owned"]
    assert group(client, collection)["editions"][0]["preferred"]


def test_online_withdrawn_reference_cannot_be_linked(library):
    from engine import opds_audience_data
    key = next(iter(opds_audience_data.PG_EDITIONS - opds_audience_data.PG_RETAIN))
    withdrawn = dict(A, url=f"https://www.gutenberg.org/ebooks/{key}")
    response = library.post(URL, json=dict(action="link", work=A, other=withdrawn,
                                           revision="0", other_revision="0"))
    assert response.status_code == 409 and group(library, A)["revision"] == "0"


def test_withdrawal_after_link_keeps_private_copy_and_drops_online_routes(library, monkeypatch):
    from server import edition_links
    change(library, B, "own", owned=True)
    change(library, A, "link", other=B)
    monkeypatch.setattr(edition_links, "withdrawn_novel_edition", lambda source, url: url == B["url"])
    stored = group(library, A)["editions"][1]
    assert stored["owned"] and not stored["cached"]
    assert "source" not in stored and "url" not in stored
    key_only = dict(kind="novel", key=stored["key"])
    refused = library.post(URL, json=dict(action="link", work=C, other=key_only,
                           revision="0", other_revision=group(library, key_only)["revision"]))
    assert refused.status_code == 409
    assert change(library, key_only, "unlink")["editions"][0]["owned"]
    comic = dict(kind="manga", source="survey", key="main", title=TITLE)
    earlier = dict(comic, key="plates")
    change(library, comic, "link", other=earlier)
    monkeypatch.setattr(edition_links, "local_only_work", lambda source, key: key == "plates")
    assert group(library, comic)["editions"][1]["local"] is True
