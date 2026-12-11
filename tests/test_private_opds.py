"""Exercise owned OPDS connections over real HTTP; public routing stays unchanged."""
import base64
from contextlib import contextmanager
from io import BytesIO
import json
from pathlib import Path
from threading import Thread

from flask import Flask, Response, request
import pytest
from werkzeug.serving import make_server

from engine import opds, opds_connections as private
from server import state, novel_api
from test_cbz_import import archive, png
from test_epub_import import illustrated_epub


@pytest.fixture
def private_catalog(isolated_comic_library, tmp_path, monkeypatch):
    client, directory = isolated_comic_library
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path / "settings"))
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path / "books"))
    application = Flask(__name__)
    expected = ["Basic " + base64.b64encode(b"owner:synthetic-one").decode()]
    expected_key = [None]
    seen, outsider = [], []
    payloads = {"cbz": archive([("01.png", png("teal"))]), "epub": illustrated_epub(),
                "txt": "第1章 港池\n测量航道。\n第2章 潮位\n核对水深。".encode()}
    media = {"cbz": "application/vnd.comicbook+zip", "epub": "application/epub+zip", "txt": "text/plain"}
    external = Flask("external-private-opds")

    @external.route("/<path:path>")
    def catch(path):
        outsider.append(request.headers.get("Authorization"))
        return "must not be contacted"

    other = make_server("127.0.0.1", 0, external)
    other_thread = Thread(target=other.serve_forever, daemon=True)
    other_thread.start()
    other_url = f"http://127.0.0.1:{other.server_port}"

    @application.before_request
    def authenticate():
        seen.append((request.path, request.headers.get("Authorization"), request.args.to_dict()))
        if request.headers.get("Authorization") != expected[0] or request.headers.get("X-API-Key") != expected_key[0]:
            return "credentials rejected", 401

    @application.get("/catalog")
    def redirect():
        return Response(status=302, headers={"Location": "/opds/"})

    def feed():
        entries = ''.join(f'<entry><title>港口资料 {fmt}</title><author><name>测绘组</name></author>'
            f'<link rel="{opds.ACQUIRE}" href="../files/chart.{fmt}" type="{mime}"/></entry>'
            for fmt, mime in media.items())
        return ('<feed xmlns="http://www.w3.org/2005/Atom" xml:base="/opds/">'
            '<title>私人测绘资料</title><link rel="next" href="?page=2"/>'
            '<link rel="search" type="application/opensearchdescription+xml" href="../search.xml"/>'
            f'<entry><title>其他服务器</title><link type="application/atom+xml" href="{other_url}/steal"/></entry>'
            + entries + '</feed>')

    @application.get("/opds/")
    @application.get("/find")
    def catalog():
        return Response(feed(), content_type="application/atom+xml")

    @application.get("/search.xml")
    def search():
        return Response('<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">'
            '<Url type="application/atom+xml" template="/find?q={searchTerms}"/></OpenSearchDescription>',
            content_type="application/opensearchdescription+xml")

    @application.get("/files/chart.<fmt>")
    def file(fmt):
        return Response(payloads[fmt], content_type=media[fmt])

    @application.get("/escape")
    def escape():
        return Response(status=302, headers={"Location": other_url + "/steal"})

    @application.get("/login")
    def login():
        return Response('<html>not a catalog</html>', content_type="text/html")

    server = make_server("127.0.0.1", 0, application, threaded=True)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_port}"
    try:
        yield dict(client=client, root=url, other=other_url, expected=expected, expected_key=expected_key, seen=seen,
                   outsider=outsider, payloads=payloads, settings=Path(state.DATA_DIR))
    finally:
        server.shutdown(); thread.join(5); server.server_close()
        other.shutdown(); other_thread.join(5); other.server_close()


def connect(fixture, **changes):
    body = dict(name="私人资料", url=fixture["root"] + "/catalog", auth="basic", username="owner", secret="synthetic-one")
    body.update(changes)
    return fixture["client"].post("/api/opds/connections", json=body)


def bound(row, **changes):
    return dict(connection=row["id"], revision=row["revision"], **changes)


@pytest.mark.parametrize("mode", ["basic", "bearer", "api_key", "none"])
def test_scoped_catalog_search_three_formats_and_disconnect(private_catalog, mode):
    f = private_catalog
    f["expected"][0] = {"basic": f["expected"][0], "bearer": "Bearer synthetic-token", "api_key": None, "none": None}[mode]
    f["expected_key"][0] = "synthetic-token" if mode == "api_key" else None
    r = connect(f, auth=mode, secret="synthetic-token" if mode in ("bearer", "api_key") else "synthetic-one")
    assert r.status_code == 200, r.json
    assert r.headers["Cache-Control"] == "no-store"
    row = r.json["item"]
    assert "secret" not in row and "synthetic" not in json.dumps(row)
    c = f["client"]
    feed = c.post("/api/opds/browse", json=bound(row)).json
    assert feed["title"] == "私人测绘资料"
    assert not feed["sections"][0]["navigation"]
    assert [v["files"][0]["format"] for v in feed["sections"][0]["books"] if v["files"]] == ["cbz", "epub", "txt"]
    search = c.post("/api/opds/browse", json=bound(row, url=feed["search"], query="海港 & 潮位"))
    assert search.status_code == 200, search.json
    assert f["seen"][-1][2] == {"q": "海港 & 潮位"}
    assert c.post("/api/opds/browse", json=bound(row, url=feed["pages"][0]["url"])).status_code == 200
    assert f["seen"][-1][2] == {"page": "2"}
    outputs = []
    for book in feed["sections"][0]["books"]:
        if not book["files"]:
            continue
        file = book["files"][0]
        r = c.post("/api/opds/import", json=bound(row, **{**file, "title": book["title"]}))
        assert r.status_code == 201, r.json
        outputs.append((file["format"], r.json))
    assert not f["outsider"]
    r = c.delete("/api/opds/connections/" + row["id"], json=dict(revision=row["revision"]))
    assert r.status_code == 200
    assert c.get("/api/opds/connections").json == {"items": []}
    for fmt, output in outputs:
        if fmt != "cbz":
            assert c.get("/api/books/" + output["key"] + "/original").data == f["payloads"][fmt]
        else:
            path = "/api/manga/local_cbz/" + output["key"]
            chapter = c.get(path).json["chapters"][0]["id"]
            page = c.get(path + "/chapter/" + chapter + "/urls?catalog=local").json["images"][0]["url"]
            assert c.get(page).data == png("teal")
    assert c.post("/api/opds/browse", json=bound(row)).status_code == 404


def test_rotate_rejects_stale_actions_and_never_reuses_a_secret_for_a_new_origin(private_catalog):
    f = private_catalog
    row = connect(f).json["item"]
    renamed = connect(f, id=row["id"], revision=1, name="改名", secret="").json["item"]
    assert renamed["revision"] == 2
    count = len(f["seen"])
    c = f["client"]
    assert c.post("/api/opds/browse", json=bound(row)).status_code == 409
    assert c.delete("/api/opds/connections/" + row["id"], json=dict(revision=1)).status_code == 409
    assert len(f["seen"]) == count
    assert connect(f, id=row["id"], revision=2, url=f["other"] + "/", secret="").status_code == 400
    assert connect(f, id=row["id"], revision=2, username="other", secret="").status_code == 400
    assert not f["outsider"] and len(f["seen"]) == count
    f["expected"][0] = "Basic " + base64.b64encode(b"owner:synthetic-two").decode()
    rotated = connect(f, id=row["id"], revision=2, secret="synthetic-two").json["item"]
    assert rotated["revision"] == 3
    assert c.post("/api/opds/import", json=bound(renamed, url=f["root"] + "/files/chart.cbz", format="cbz")).status_code == 409
    listing = c.get("/api/opds/connections")
    assert "synthetic-two" not in listing.get_data(as_text=True)
    assert c.post("/api/opds/browse", json=bound(rotated)).status_code == 200


def test_public_and_untrusted_request_boundaries(private_catalog):
    f = private_catalog
    c = f["client"]
    assert not opds.address("", f["root"] + "/catalog")
    assert c.post("/api/opds/browse", json=dict(url=f["root"] + "/catalog")).status_code == 400
    assert connect(f, secret="incorrect").status_code == 403
    assert not c.get("/api/opds/connections").json["items"]
    row = connect(f).json["item"]
    assert c.get("/api/opds/connections", environ_overrides={"REMOTE_ADDR": "192.168.1.8"}).status_code == 403
    assert c.post("/api/opds/browse", json=bound(row), environ_overrides={"REMOTE_ADDR": "192.168.1.8"}).status_code == 403
    for url in [f["root"] + "/escape", f["other"] + "/steal"]:
        r = c.post("/api/opds/browse", json=bound(row, url=url))
        assert r.status_code == 400, r.json
    assert not f["outsider"]
    assert c.post("/api/opds/stream", json=bound(row)).status_code == 400
    assert connect(f, url=f["root"] + "/login").status_code == 400
    assert not opds.address("", f["root"] + "/catalog")
    database = f["settings"] / "private-opds/connections.sqlite3"
    assert database.stat().st_mode & 0o777 == 0o600
    assert database.parent.stat().st_mode & 0o777 == 0o700


def test_connection_credentials_do_not_enter_portable_backups(private_catalog, tmp_path):
    from server import backup_archive
    from zipfile import ZipFile
    f = private_catalog
    connect(f)
    (f["settings"] / "book_progress.json").write_text('{}')
    sources = tmp_path / "sources"
    sources.mkdir()
    raw = backup_archive.capture(f["settings"], sources, "2026-12-11T00:00:00Z")
    with ZipFile(BytesIO(raw)) as archive:
        assert set(archive.namelist()) == {"manifest.json", "book_progress.json"}
        assert all(b"synthetic-one" not in archive.read(name) for name in archive.namelist())


@pytest.mark.parametrize("url", ["http://example.org/opds", "http://169.254.169.254/opds", "file:///tmp/opds",
    "https://name:secret@example.org/opds", "https://example.org/opds#secret", "https://example.org:0/opds"])
def test_invalid_origins_never_create_a_connection(tmp_path, url):
    with pytest.raises(private.ConnectionError):
        private.save(tmp_path, dict(name="书目", url=url, auth="none"))
    assert private.connections(tmp_path) == []
