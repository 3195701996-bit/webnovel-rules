"""Offline RSS upgrade checks. Article bodies are synthetic record identifiers only."""
import hashlib
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from io import BytesIO
from threading import Barrier
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import pytest

ROOT = "/api/rss"
URL = "https://metrology.example/ledger"
ARG = {"title": "Metrology register", "per_feed": 10}
AGE = '<d:audience>unspecified</d:audience><s:typicalAgeRange>4–6</s:typicalAgeRange>'
SHARED = '<d:audience>Children</d:audience><d:audience>Educators</d:audience>'


def item(code, flags="", *, guid=None, link=None):
    return (f'<item><guid isPermaLink="false">{guid or code}</guid><title>{code}</title>'
            f'<link>{link or URL + "/" + code}</link>{flags}<description>MARKER-{code}</description></item>')


def hash_id(identity):
    return hashlib.sha256(identity.encode()).hexdigest()


@pytest.fixture
def library(tmp_path, monkeypatch):
    from app import app
    from engine import rss
    from server import state

    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(rss, "resource", lambda *_: pytest.fail("unexpected publisher request"))
    client = app.test_client()

    def publish(records, *, fid=None, flags=""):
        xml = ('<rss xmlns:d="http://purl.org/dc/terms/" xmlns:s="https://schema.org/"><channel>'
               '<title>Metrology</title>' + flags + ''.join(records) + '</channel></rss>').encode()

        @contextmanager
        def document(url, *_):
            assert url == URL
            yield url, "application/rss+xml", BytesIO(xml)

        with monkeypatch.context() as patch:
            patch.setattr(rss, "resource", document)
            if fid:
                return client.post(f"{ROOT}/{fid}/refresh")
            response = client.post(ROOT, json={"url": URL})
            assert response.status_code == 201
            return response.json["feed"]["id"]

    return client, publish


def preview(client, fid, **rules):
    response = client.get(ROOT + "/issue/preview", query_string={**ARG, "feed": fid, **rules})
    assert response.status_code == 200
    return response.json


def export(client, fid, revision, **rules):
    return client.get(ROOT + "/issue.epub", query_string={**ARG, "feed": fid, "revision": revision, **rules})


def contents(response):
    assert response.status_code == 200
    with ZipFile(BytesIO(response.data)) as archive:
        assert archive.testzip() is None
        return "".join("".join(ET.fromstring(archive.read(name)).itertext())
                       for name in archive.namelist() if name.endswith(".xhtml"))


def seed_v2(path, records, *, error=""):
    # Genuine v2 table layout: only the hashed identity, link and flattened text remain.
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE feeds (id TEXT PRIMARY KEY, url TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
                updated_at TEXT NOT NULL, last_checked TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
                generation INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE articles (feed TEXT NOT NULL REFERENCES feeds(id) ON DELETE CASCADE, id TEXT NOT NULL,
                title TEXT NOT NULL, author TEXT NOT NULL, published TEXT NOT NULL, link TEXT NOT NULL,
                text TEXT NOT NULL, ordinal INTEGER NOT NULL, read INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(feed,id));
            CREATE INDEX rss_order ON articles(feed,published DESC,ordinal DESC);
            CREATE INDEX rss_read_order ON articles(feed,read,published DESC,ordinal DESC);
            PRAGMA user_version=2;
        """)
        db.execute("INSERT INTO feeds(id,url,title,updated_at,last_checked,error) VALUES ('shift',?,'Metrology','','',?)",
                   (URL, error))
        for i, (code, link) in enumerate(records):
            db.execute("INSERT INTO articles VALUES ('shift',?,?,'','',?,?,?,1)",
                       (hash_id(code), code, link, "MARKER-" + code, i))


def test_legacy_cache_exports_offline_and_filters_known_acquisitions(library, tmp_path, monkeypatch):
    from engine import opds_audience_data as catalog

    client, publish = library
    edition = 876543210
    monkeypatch.setattr(catalog, "PG_EDITIONS", catalog.PG_EDITIONS | {edition})
    records = [("instrument", ""), ("shared", URL + "/shared"), ("private-archive", URL + "/technical"),
               ("edition", f"https://www.gutenberg.org/ebooks/{edition}.epub3.images")]
    seed_v2(tmp_path / "rss.sqlite3", records)
    report = preview(client, "shift", per_feed=1)
    assert [r["title"] for r in report["sample"]] == ["private-archive"]
    epub = contents(export(client, "shift", report["revision"], per_feed=1))
    assert "MARKER-private-archive" in epub and "MARKER-edition" not in epub
    before = preview(client, "shift")
    assert before["total"] == 3
    refreshed = publish([item("instrument", AGE), item("shared", SHARED), item("plain")], fid="shift")
    assert refreshed.status_code == 200
    assert export(client, "shift", before["revision"]).status_code == 409
    updated = preview(client, "shift")
    assert {r["title"] for r in updated["sample"]} == {"plain", "shared", "private-archive"}
    epub = contents(export(client, "shift", updated["revision"]))
    assert "MARKER-shared" in epub and "MARKER-private-archive" in epub
    assert "MARKER-instrument" not in epub and "MARKER-edition" not in epub
    for code, _ in records:
        article = client.get(f"{ROOT}/shift/entries/{hash_id(code)}").json["entry"]
        assert article["read"] is True and article["text"] == "MARKER-" + code


def test_concurrent_v2_migration_preserves_known_channel_exclusion(library, tmp_path, monkeypatch):
    from app import app
    from engine import rss

    client, publish = library
    path = tmp_path / "rss.sqlite3"
    seed_v2(path, [("gauge", URL + "/gauge")], error="发布方将此订阅标为低龄读物")
    traces = []
    connect = sqlite3.connect

    def trace_connection(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.set_trace_callback(traces.append)
        return db

    monkeypatch.setattr(sqlite3, "connect", trace_connection)
    gate = Barrier(6)

    def read(_):
        with app.test_client() as worker:
            gate.wait(timeout=5)
            return preview(worker, "shift")["total"]

    with ThreadPoolExecutor(max_workers=6) as workers:
        assert list(workers.map(read, range(6))) == [0] * 6
    assert sum(sql.strip() == "PRAGMA user_version=3" for sql in traces) == 1
    traces.clear()
    empty = preview(client, "shift")
    assert export(client, "shift", empty["revision"]).status_code == 422
    assert not any(sql.lstrip().startswith(("CREATE", "ALTER", "INSERT", "UPDATE", "DELETE")) for sql in traces)
    with closing(connect(path)) as db:
        assert db.execute("PRAGMA user_version").fetchone()[0] == 4

    def unavailable(_):
        raise rss.FeedUnavailable("offline")

    with monkeypatch.context() as patch:
        patch.setattr(rss, "fetch", unavailable)
        assert client.post(ROOT + "/shift/refresh").status_code == 502
    assert preview(client, "shift")["total"] == 0
    assert client.get(f"{ROOT}/shift/entries/{hash_id('gauge')}").json["entry"]["read"] is True
    assert publish([], fid="shift", flags=SHARED).status_code == 200
    assert preview(client, "shift")["total"] == 1


def test_later_entry_and_channel_flags_revoke_only_export_eligibility(library):
    client, publish = library
    fid = publish([item("sensor"), item("shared", SHARED), item("rotated")])
    original = preview(client, fid)
    assert original["total"] == 3
    assert publish([item("sensor", AGE), item("shared", SHARED)], fid=fid).status_code == 200
    assert export(client, fid, original["revision"]).status_code == 409
    revised = preview(client, fid)
    assert {r["title"] for r in revised["sample"]} == {"shared", "rotated"}
    epub = contents(export(client, fid, revised["revision"]))
    assert "MARKER-sensor" not in epub and "MARKER-rotated" in epub
    assert publish([], fid=fid, flags=AGE).status_code == 422
    assert preview(client, fid)["total"] == 0
    assert export(client, fid, revised["revision"]).status_code == 409
    assert publish([item("shared", SHARED)], fid=fid, flags=SHARED).status_code == 200
    restored = preview(client, fid)
    assert {r["title"] for r in restored["sample"]} == {"shared", "rotated"}
    assert "MARKER-sensor" not in contents(export(client, fid, restored["revision"]))
    assert publish([item("sensor", SHARED)], fid=fid).status_code == 200
    assert preview(client, fid)["total"] == 3
    assert client.get(f"{ROOT}/{fid}/entries").json["feed"]["count"] == 3


def test_catalog_revision_checks_link_and_publisher_id_before_limit(library, monkeypatch):
    from engine import opds_audience_data as catalog

    client, publish = library
    # Synthetic edition number, locally added to the reviewed catalog after import.
    edition = 876543210
    card = f"https://www.gutenberg.org/ebooks/{edition}"
    file_url = f"https://www.gutenberg.org/ebooks/{edition}.epub3.images"
    fid = publish([item("card", guid=card), item("file", link=file_url), item("shared", SHARED)])
    first = preview(client, fid, per_feed=1)
    assert first["sample"][0]["title"] == "card"
    monkeypatch.setattr(catalog, "PG_EDITIONS", catalog.PG_EDITIONS | {edition})
    assert export(client, fid, first["revision"], per_feed=1).status_code == 409
    report = preview(client, fid, per_feed=1)
    assert [r["title"] for r in report["sample"]] == ["shared"]
    epub = contents(export(client, fid, report["revision"], per_feed=1))
    assert "MARKER-shared" in epub and "MARKER-card" not in epub and "MARKER-file" not in epub


def test_rdf_channel_declaration_precedes_article_membership(library, monkeypatch):
    from engine import rss

    client, publish = library
    fid = publish([item("instrument")])
    first = preview(client, fid)
    # The selected channel's readership is explicit even without a membership sequence.
    xml = b"""<r:RDF xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
        xmlns="http://purl.org/rss/1.0/" xmlns:d="http://purl.org/dc/terms/">
        <channel r:about="ledger"><d:audience>Kids</d:audience></channel>
        <channel r:about="other"><d:audience>Educators</d:audience></channel></r:RDF>"""

    @contextmanager
    def document(url, *_):
        assert url == URL
        yield url, "application/rdf+xml", BytesIO(xml)

    with monkeypatch.context() as patch:
        patch.setattr(rss, "resource", document)
        assert client.post(f"{ROOT}/{fid}/refresh").status_code == 422
    assert preview(client, fid)["total"] == 0
    assert export(client, fid, first["revision"]).status_code == 409


def test_withheld_channel_skips_all_cached_article_lookups(library, monkeypatch):
    from server import rss_issue

    client, publish = library
    fid = publish([item("survey")])
    assert publish([], fid=fid, flags=AGE).status_code == 422

    def unexpected_article_lookup(_):
        pytest.fail("a withheld channel must be skipped before visiting its cached article rows")

    monkeypatch.setattr(rss_issue, "excluded_official_edition", unexpected_article_lookup)
    result = preview(client, fid)
    assert result["sources"] == [{"id": fid, "title": "Metrology", "count": 0}]
    assert result["total"] == 0
