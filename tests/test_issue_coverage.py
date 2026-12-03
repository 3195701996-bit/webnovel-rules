from xml.sax.saxutils import escape

import pytest

from test_cbz_import import archive, png

API = "/api/edition-links"
ISSUES = API + "/issues"


@pytest.fixture(name="collection")
def issue_collection(isolated_comic_library, monkeypatch):
    from server import state
    client, root = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(root))
    books = []
    for name, colors in [("岸线第 1 期", ["red"]), ("岸线第 2 期", ["green", "purple"]),
                         ("岸线第 4 期", ["blue"]), ("岸线合订 2–4", ["yellow", "cyan", "orange", "brown"])]:
        raw = archive([("ComicInfo.xml", f"<ComicInfo><Title>{escape(name)}</Title></ComicInfo>".encode())] +
                      [(f"航测/{i}.png", png(c)) for i, c in enumerate(colors, 1)])
        result = client.post("/api/manga/import?filename=survey.cbz", data=raw)
        assert result.status_code == 201
        work = dict(kind="manga", source="local_cbz", key=result.json["key"], local=True, title=name)
        group = read(client, work)
        if books:
            resp = client.post(API, json=dict(action="link", work=work, revision=group["revision"],
                other=books[0], other_revision=read(client, books[0])["revision"]))
            assert resp.status_code == 200
        owned = client.post(API, json=dict(action="own", work=work, revision=read(client, work)["revision"], owned=True))
        assert owned.status_code == 200
        books.append(work)
    return client, books, root


def params(work, **kwargs):
    return dict(work, local="1", **kwargs)


def read(client, work):
    reply = client.get(ISSUES, query_string=params(work))
    assert reply.status_code == 200, reply.json
    return reply.json


def save(client, work, **body):
    revision = read(client, work)["revision"]
    r = client.post(ISSUES, json=dict(work=work, revision=revision, **body))
    assert r.status_code == 200, r.json
    return r.json


def chapter(client, work):
    return client.get(f"/api/manga/local_cbz/{work['key']}?catalog=local").json["chapters"][0]["id"]


def mapped(client, work, number, page, evidence="reader", citation=""):
    return save(client, work, action="map", issue=number, page=page, chapter_id=chapter(client, work),
                evidence=evidence, citation=citation)


def opens(client, work, issue, rev=None):
    return client.get(ISSUES + "/open", query_string=params(work, issue=issue, revision=rev or read(client, work)["revision"]))


def seed_singles(client, books):
    save(client, books[0], action="catalog", numbers="1–6")
    for work, issue in zip(books, [1, 2, 4]):
        mapped(client, work, issue, 1)


def test_owned_series_revisions_evidence_and_removed_local_page(collection):
    client, books, root = collection
    seed_singles(client, books)
    omnibus = books[-1]
    old = read(client, omnibus)["revision"]
    mapped(client, omnibus, 2, 1)
    report = mapped(client, omnibus, 3, 3, "pending")
    assert report["missing"] == [5, 6] and report["review"] == [3]
    assert opens(client, omnibus, 3).status_code == opens(client, omnibus, 2, old).status_code == 409
    assert client.post(ISSUES, json=dict(action="catalog", work=omnibus, revision=old, numbers="1")).status_code == 409
    report = mapped(client, omnibus, 3, 3, "publisher", "合订本扉页目录")
    assert report["review"] == [] and report["missing"] == [5, 6]
    assert opens(client, omnibus, 3).json["page"] == 3
    assert opens(client, books[1], 2).json["key"] == books[1]["key"]
    assert client.post(ISSUES, json=dict(action="catalog", work=omnibus, revision=report["revision"], numbers="1–2")).status_code == 409
    # Changes to the chosen reading edition never redirect another copy's local position.
    assert client.post(API, json=dict(action="prefer", work=books[1], revision=report["revision"])).status_code == 200
    assert opens(client, omnibus, 2).json["key"] == omnibus["key"]
    ch = chapter(client, omnibus)
    (root / "downloads" / "local_cbz" / omnibus["key"] / ch / "0002.png").unlink()
    assert opens(client, omnibus, 3).status_code == 409
    assert opens(client, books[1], 2).json["key"] == books[1]["key"]
    rev = read(client, omnibus)["revision"]
    assert client.post(API, json=dict(action="own", work=omnibus, owned=False, revision=rev)).status_code == 200
    assert read(client, books[0])["missing"] == [3, 5, 6]
    assert opens(client, omnibus, 2).status_code == 409
    assert client.post(API, json=dict(action="unlink", work=omnibus, revision=read(client, omnibus)["revision"])).status_code == 200
    assert read(client, omnibus)["known"] == list(range(1, 7))
    assert len(read(client, books[0])["editions"]) == 3


@pytest.mark.parametrize("value", ["6–2", "-1", "1.5", "1–99999", "2,,4"])
def test_invalid_catalog(collection, value):
    client, books, _ = collection
    previous = read(client, books[0])
    assert client.post(ISSUES, json=dict(action="catalog", work=books[0], revision=previous["revision"],
                                         numbers=value)).status_code == 400
    assert read(client, books[0]) == previous


def test_paper_only_confirmed_copy_and_correction(collection):
    client, books, _ = collection
    one = books[0]
    save(client, one, action="catalog", numbers="1, 3–5")
    for fields in ({"issue": True}, {"issue": 2}, {"issue": 3, "evidence": "publisher", "citation": " "},
                   {"issue": 3, "chapter_id": chapter(client, one), "page": 99}):
        rev = read(client, one)["revision"]
        result = client.post(ISSUES, json=dict(dict(work=one, revision=rev, action="map", evidence="reader"), **fields))
        assert result.status_code in (400, 409)
        assert read(client, one)["revision"] == rev
    out = save(client, one, action="map", issue=3, evidence="publisher", citation="纸本版权页目录")
    assert out["missing"] == [1, 4, 5] and not out["review"]
    assert opens(client, one, 3).status_code == 409
    assert save(client, one, action="remove", issue=3)["missing"] == [1, 3, 4, 5]
    assert save(client, one, action="catalog", numbers="0–2")["known"] == [0, 1, 2]
    assert save(client, one, action="catalog", numbers="")["known"] == []


def test_catalog_registration_keeps_existing_online_route_and_shared_group_shape(collection):
    client, _, _ = collection
    online = dict(kind="manga", source="mangadex", key="survey-without-media", title="纸本岸线", local=False)
    result = save(client, online, action="catalog", numbers="0–2")
    assert result["editions"][0]["local"] is False
    standard = client.get(API, query_string=dict(online, local="0")).json["editions"][0]
    assert standard["local"] is False and standard["owned"] is False
    assert not {"issue_starts", "known_issues"} & standard.keys()
