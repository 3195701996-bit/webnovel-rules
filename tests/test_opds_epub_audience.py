"""OPDS acquisition decisions use synthetic editions of the same engineering report."""
import json
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from engine import opds

FEED = "https://engineering.example/catalog/"
FILE = "https://engineering.example/editions/report.epub"
TITLE = "小学泵房设备抗振复核报告"
PROSE = "工程组复核泵组基座的振动测量值，按检修规范校验地脚螺栓预紧力。"
AGE = '<meta property="schema:typicalAgeRange">3–6</meta>'
DENIED = "出版元数据标明面向低龄读者"


def epub(fields="", *, version="3.0", alternate=None, broken=None):
    def package(metadata):
        return f'''<package xmlns="http://www.idpf.org/2007/opf" version="{version}"
            xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:d="http://purl.org/dc/terms/"
            xmlns:s="https://schema.org/" prefix="reader: https://schema.org/">
            <metadata><dc:title>{TITLE}</dc:title><dc:creator>工程设施组</dc:creator>{metadata}</metadata>
            <manifest><item id="log" href="log.xhtml" media-type="application/xhtml+xml"/></manifest>
            <spine><itemref idref="log"/></spine></package>'''

    rootfiles = ["OPS/selected.opf"]
    files = {"OPS/selected.opf": package(fields), "OPS/log.xhtml": f"<html><body><p>{PROSE}</p></body></html>"}
    if alternate is not None:
        rootfiles.append("OPS/alternate.opf")
        files["OPS/alternate.opf"] = package(alternate)
    entries = "".join(f'<rootfile full-path="{p}" media-type="application/oebps-package+xml"/>' for p in rootfiles)
    files["META-INF/container.xml"] = f'<container><rootfiles>{entries}</rootfiles></container>'
    files.update(broken or {})
    out = BytesIO()
    with ZipFile(out, "w", compression=ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    return out.getvalue()


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    from app import app
    from server import novel_api

    books = tmp_path / "books"
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(books))
    publication = {"metadata": {"title": TITLE}, "links": [
        {"rel": opds.ACQUIRE, "type": "application/epub+zip", "href": FILE}]}
    resources = {FEED: json.dumps({"metadata": {"title": "工程资料"}, "publications": [publication]}).encode()}
    calls = []

    @contextmanager
    def fetch(url, limit, seconds):
        calls.append((url, limit, seconds))
        with BytesIO(resources[url]) as spool:
            yield url, "application/opds+json" if url == FEED else "application/epub+zip", spool

    monkeypatch.setattr(opds, "resource", fetch)
    return app.test_client(), resources, calls, books


def acquire(client):
    return client.post("/api/opds/import", json={"url": FILE, "title": TITLE, "format": "epub"})


def test_unknown_catalog_no_audience_package_denied_before_any_shelf_write(catalog, monkeypatch):
    from server import opds_api

    client, resources, calls, books = catalog
    resources[FILE] = epub(AGE, alternate='<d:audience>adult</d:audience>')
    listing = client.post("/api/opds/browse", json={"url": FEED})
    assert listing.status_code == 200, listing.json
    book, = listing.json["sections"][0]["books"]
    assert book["title"] == TITLE and calls == [(FEED, 5 << 20, 30)]
    monkeypatch.setattr(opds_api, "import_local_novel", lambda *args: pytest.fail("started a library write"))
    response = client.post("/api/opds/import", json=dict(book["files"][0], title=book["title"]))
    assert response.status_code == 400 and DENIED in response.json["error"]
    assert calls == [(FEED, 5 << 20, 30), (FILE, 256 << 20, 120)]
    assert not books.exists()


@pytest.mark.parametrize(("fields", "version"), [
    ('<dc:audience>preschool</dc:audience>', "3.0"),
    ('<meta property="dcterms:audience">primary school children</meta>', "3.0"),
    ('<x-metadata><meta name="DC.audience" content="3-6"/></x-metadata>', "2.0"),
    ('<meta property="reader:typicalAgeRange">3–6</meta>', "3.0"),
    (('<s:audience><s:PeopleAudience><s:suggestedMinAge>3</s:suggestedMinAge>'
     '<s:suggestedMaxAge>6</s:suggestedMaxAge></s:PeopleAudience></s:audience>'), "3.0"),
])
def test_explicit_publication_readership(catalog, fields, version):
    client, resources, _, books = catalog
    resources[FILE] = epub(fields, version=version)
    response = acquire(client)
    assert response.status_code == 400 and DENIED in response.json["error"]
    assert not books.exists()


@pytest.mark.parametrize("fields", [
    AGE + '<dc:audience>adult</dc:audience>',
    AGE + '<meta property="schema:educationalRole">teacher</meta>',
    '<d:audience>preschool</d:audience><d:audience>researchers</d:audience>',
    AGE + '<s:typicalAgeRange>9–18</s:typicalAgeRange><d:audience>preschool</d:audience>',
    '<meta property="schema:audience" id="staff"/><meta refines="#staff" property="schema:educationalRole">'
    'teacher</meta>' + AGE,
    '<d:audience>general</d:audience>',
    ('<meta property="reader:typicalAgeRange" refines="#chapter">3–6</meta>'
    '<meta property="other:typicalAgeRange" xmlns:other="urn:engineering:survey">3–6</meta>'),
    '',
], ids=["adult", "teacher", "research", "mixed", "refined-teacher", "general", "unrelated-fields", "unmarked"])
def test_same_title_allowed_editions_import_original_and_readable_chapter(catalog, fields):
    client, resources, _, books = catalog
    raw = resources[FILE] = epub(fields, alternate=AGE)
    response = acquire(client)
    assert response.status_code == 201, response.json
    key = "local_" + sha256(raw).hexdigest()
    assert response.json["key"] == key
    assert (books / key / "original.epub").read_bytes() == raw
    assert PROSE in client.get("/api/books/" + key + "/chapter/1").json["content"]


def test_private_upload_of_same_bytes_remains_readable_after_public_reimport_denied(catalog):
    client, resources, _, books = catalog
    raw = resources[FILE] = epub(AGE)
    private = client.post("/api/books/import", query_string={"filename": "audit.epub"}, data=raw)
    assert private.status_code == 201
    before = {p: p.read_bytes() for p in books.rglob("*") if p.is_file()}
    denied = acquire(client)
    assert denied.status_code == 400 and DENIED in denied.json["error"]
    assert {p: p.read_bytes() for p in books.rglob("*") if p.is_file()} == before
    assert PROSE in client.get("/api/books/" + private.json["key"] + "/chapter/1").json["content"]


@pytest.mark.parametrize(("raw", "error"), [
    (b"not an epub", "EPUB 压缩包损坏或压缩方式不受支持"),
    (epub(broken={"OPS/selected.opf": "<package>"}), "EPUB 文档格式异常：OPS/selected.opf"),
])
def test_corrupt_package_keeps_original_import_error(catalog, raw, error):
    client, resources, _, books = catalog
    resources[FILE] = raw
    response = acquire(client)
    assert response.status_code == 400 and response.json["error"] == error
    assert not books.exists()


def test_package_xml_size_limit_applies_before_audience_decision(catalog):
    client, resources, _, books = catalog
    resources[FILE] = epub(broken={"OPS/selected.opf": b" " * ((16 << 20) + 1)})
    response = acquire(client)
    assert response.status_code == 400 and response.json["error"] == "EPUB 单个资源过大：OPS/selected.opf"
    assert not books.exists()
