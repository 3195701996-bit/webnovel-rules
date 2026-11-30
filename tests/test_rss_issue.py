"""Build a technical issue through RSS, inspect the EPUB, then open it through the local library."""
import os
import posixpath
import re
import shutil
import socket
import subprocess
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import date, timedelta
from io import BytesIO
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

import pytest

RSS = "/api/rss"
PREVIEW = RSS + "/issue/preview"
EXPORT = RSS + "/issue.epub"
TITLE = '计量周刊 & <质量控制> "Q4"'
ARTICLE_TITLE = '复核 <零点> & "偏移"'
AUTHOR = "计量工程组 & QA"
EPUB = "application/epub+zip"
H = "{http://www.w3.org/1999/xhtml}"
O = "{http://www.idpf.org/2007/opf}"
DC = "{http://purl.org/dc/elements/1.1/}"


@dataclass(frozen=True)
class Record:
    code: str
    date: str = ""
    note: str = '误差 < 2 µm & 记录 "<基准>"。'
    cached: bool = True
    linked: bool = True
    title: str = ARTICLE_TITLE

    @property
    def paragraphs(self):
        if not self.cached:
            return []
        return [f"Record [{self.code}] {self.note}", f"Disposition [{self.code}] 已由值班工程师复核。"]

    @property
    def link(self):
        return f"https://metrology.example/reports/{self.code}?unit=um&stage=final"


def source_name(plant):
    return f"工厂 {plant} <校准> & QA"


def publication(plant, records):
    doc = ET.Element("feed", xmlns="http://www.w3.org/2005/Atom")
    ET.SubElement(doc, "title").text = source_name(plant)
    ET.SubElement(ET.SubElement(doc, "author"), "name").text = AUTHOR
    for record in records:
        entry = ET.SubElement(doc, "entry")
        # Two plants syndicate the same Atom IDs and headings with different local readings.
        ET.SubElement(entry, "id").text = "urn:metrology:" + record.code.split("-", 1)[1]
        ET.SubElement(entry, "title").text = record.title
        if record.date:
            ET.SubElement(entry, "published").text = record.date
        if record.linked:
            ET.SubElement(entry, "link", href=record.link)
        if record.cached:
            ET.SubElement(entry, "content", type="text").text = "\n\n".join(record.paragraphs)
    return ET.tostring(doc, encoding="utf-8")


def payload(response, status=200):
    assert response.status_code == status, response.get_data(as_text=True)
    return response.get_json()


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app import app
    from engine import rss
    from server import novel_api, state

    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(novel_api, "BOOKS_DIR", str(tmp_path / "library"))

    def offline(*args, **kwargs):
        pytest.fail("unexpected RSS fetch, DNS lookup or network connection")

    monkeypatch.setattr(rss, "resource", offline)
    monkeypatch.setattr(socket, "getaddrinfo", offline)
    monkeypatch.setattr(socket.socket, "connect", offline)
    return app.test_client()


@pytest.fixture
def publish(client, monkeypatch):
    from engine import rss

    def send(plant, records, *, refresh=None):
        url = f"https://metrology.example/{plant}.atom"

        @contextmanager
        def local_document(requested, *_):
            assert requested == url
            with BytesIO(publication(plant, records)) as stream:
                yield url, "application/atom+xml", stream

        # Only an explicit subscribe or refresh gets access to this local fixture.
        with monkeypatch.context() as patch:
            patch.setattr(rss, "resource", local_document)
            if refresh:
                return payload(client.post(f"{RSS}/{refresh}/refresh"))["feed"]["id"]
            return payload(client.post(RSS, json={"url": url}), 201)["feed"]["id"]
    return send


SAMPLES = {row.code: row for row in (
    Record("A-0", linked=False, title="仪表归档 & 交接"),
    Record("A-1", "2026-11-15T20:00:00-04:00"),  # 16th, 00:00:00 UTC
    Record("A-2", "2026-11-17T07:59:59+08:00"),  # 16th, 23:59:59 UTC
    Record("A-3", "2026-11-17T00:00:00Z"),
    Record("A-4", "2026-11-18T12:00:00Z", cached=False),
    Record("B-1", "2026-11-15T23:59:59Z"),
    Record("B-2", "2026-11-16T12:00:00Z"),
)}


@pytest.fixture
def plants(publish):
    return {p: publish(p, [r for r in SAMPLES.values() if r.code.startswith(p)])
            for p in ("A", "B")}


def query(ids, *, title=TITLE, **rules):
    return [("feed", fid) for fid in ids] + [("title", title)] + list(rules.items())


def preview(client, args):
    report = payload(client.get(PREVIEW, query_string=args))
    assert isinstance(report["revision"], str) and report["revision"]
    return report


def export(client, args, revision):
    response = client.get(EXPORT, query_string=[*args, ("revision", revision)])
    try:
        assert response.status_code == 200, response.get_json()
        assert response.mimetype == EPUB
        return response.get_data()
    finally:
        response.close()


def member(document, href):
    url = urlsplit(href)
    assert not url.scheme and not url.netloc
    return posixpath.normpath(posixpath.join(posixpath.dirname(document), unquote(url.path)))


def assert_reading(text, record):
    # Both paragraph IDs must match, catching splices between equal-heading articles.
    assert re.findall(r"(?:Record|Disposition) \[([^\]]+)\]", text) == [record.code, record.code]
    for paragraph in record.paragraphs:
        assert paragraph in text


def inspect_issue(raw, title, records, *, groups=None):
    with ZipFile(BytesIO(raw)) as book:
        assert book.testzip() is None
        first = book.infolist()[0]
        assert (first.filename, first.header_offset, first.compress_type) == ("mimetype", 0, ZIP_STORED)
        assert book.read("mimetype") == EPUB.encode()
        names = book.namelist()
        assert len(set(names)) == len(names)
        container = ET.fromstring(book.read("META-INF/container.xml"))
        rootfile, = container.findall("{*}rootfiles/{*}rootfile")
        package_path = rootfile.attrib["full-path"]
        package = ET.fromstring(book.read(package_path))
        assert package.tag == O + "package" and package.get("version") == "3.0"
        assert package.findtext(O + "metadata/" + DC + "title") == title
        items = package.findall(O + "manifest/" + O + "item")
        paths = {i.attrib["id"]: member(package_path, i.attrib["href"]) for i in items}
        assert len(items) == len(paths) == len(set(paths.values()))
        assert set(names) == {"mimetype", "META-INF/container.xml", package_path, *paths.values()}
        spine = [paths[ref.attrib["idref"]] for ref in package.findall(O + "spine/" + O + "itemref")]
        assert len(spine) == len(set(spine)) == len(records)

        nav_path, = [paths[i.attrib["id"]] for i in items if "nav" in i.get("properties", "").split()]
        nav = ET.fromstring(book.read(nav_path))
        toc, = [n for n in nav.iter(H + "nav")
                if "toc" in n.get("{http://www.idpf.org/2007/ops}type", "").split()]
        links = list(toc.iter(H + "a"))
        assert [member(nav_path, a.attrib["href"]) for a in links] == spine
        assert ["".join(a.itertext()) for a in links] == [record.title for record in records]
        top_rows = toc.findall(H + "ol/" + H + "li")
        if groups is None:
            assert len(top_rows) == len(records) and all(r.find(H + "ol") is None for r in top_rows)
        else:
            actual_groups = []
            for row in top_rows:
                nested = row.find(H + "ol")
                assert nested is not None
                label = "".join("".join(n.itertext()) for n in row if n is not nested)
                actual_groups.append((label.strip(), len(nested.findall(H + "li"))))
            assert actual_groups == groups

        for path, record in zip(spine, records, strict=True):
            body = ET.fromstring(book.read(path)).find(H + "body")
            text = "\n".join(body.itertext())
            assert record.title in text and AUTHOR in text and source_name(record.code.split("-")[0]) in text
            assert_reading(text, record)
            assert [a.attrib["href"] for a in body.iter(H + "a")] == ([record.link] if record.linked else [])


def read_state(client, plants):
    return {fid: {r["id"]: r["read"] for r in payload(client.get(f"{RSS}/{fid}/entries"))["items"]}
            for fid in plants.values()}


def mark(client, fid, record, read):
    base = f"{RSS}/{fid}/entries"
    row, = [r for r in payload(client.get(base))["items"] if r["link"] == record.link]
    assert payload(client.post(f"{base}/{row['id']}/read", json={"read": read}))["entry"]["read"] is read


@pytest.mark.parametrize(("rules", "codes"), [
    ({}, "B-2 B-1 A-3 A-2 A-1 A-0"),
    ({"order": "newest"}, "A-3 A-2 B-2 A-1 B-1 A-0"),
    ({"order": "oldest"}, "B-1 A-1 B-2 A-2 A-3 A-0"),
    ({"order": "oldest", "per_feed": "1"}, "B-2 A-3"),
    ({"order": "feed", "per_feed": "1", "until": "2026-11-16"}, "B-2 A-2"),
    ({"order": "oldest", "since": "2026-11-16", "until": "2026-11-16"}, "A-1 B-2 A-2"),
    ({"since": "2026-11-17"}, "A-3"),
    ({"until": "2026-11-15"}, "B-1"),
])
def test_selection_in_archive(client, plants, rules, codes):
    rows = [SAMPLES[code] for code in codes.split()]
    args = query([plants["B"], plants["A"]], title="  " + TITLE + "  ", **rules)
    before = read_state(client, plants)
    report = preview(client, args)
    counts = [(plant, sum(r.code.startswith(plant) for r in rows)) for plant in ("B", "A")]
    assert report["title"] == TITLE and report["total"] == len(rows)
    assert [(s["id"], s["title"], s["count"]) for s in report["sources"]] == [
        (plants[p], source_name(p), n) for p, n in counts]
    grouped = rules.get("order", "feed") == "feed"
    groups = [(source_name(p), n) for p, n in counts if n] if grouped else None
    inspect_issue(export(client, args, report["revision"]), TITLE, rows, groups=groups)
    assert read_state(client, plants) == before


def test_import_actual_issue_and_open_each_same_title_article(client, plants):
    args = query([plants["B"], plants["A"]], unread="1")
    mark(client, plants["A"], SAMPLES["A-3"], True)
    before = read_state(client, plants)
    raw = export(client, args, preview(client, args)["revision"])
    key = payload(client.post("/api/books/import?filename=technical.epub", data=raw), 201)["key"]
    base = "/api/books/" + key
    book = payload(client.get(base))
    expected = ["B-2", "B-1", "A-2", "A-1", "A-0"]
    assert book["name"] == TITLE and book["original_format"] == "epub"
    assert book["done"] == book["total"] == len(expected)
    assert [r["name"] for r in book["chapters"]] == [SAMPLES[code].title for code in expected]
    for chapter, code in zip(book["chapters"], expected, strict=True):
        opened = payload(client.get(f"{base}/chapter/{chapter['index']}"))
        assert_reading(opened["content"], SAMPLES[code])
    assert read_state(client, plants) == before


def test_revision_tracks_only_selected_content(client, plants, publish):
    # A-2 is selected. A-1 is capped, A-0 is undated, A-3 is outside the date window.
    args = query([plants["A"]], since="2026-11-16", until="2026-11-16", per_feed="1", unread="1")
    revision = preview(client, args)["revision"]
    for code in ("B-2", "A-1", "A-0", "A-3"):
        plant = code[0]
        publish(plant, [replace(SAMPLES[code], note="Revised calibration log.")], refresh=plants[plant])
        assert preview(client, args)["revision"] == revision
    mark(client, plants["A"], SAMPLES["A-1"], True)
    assert preview(client, args)["revision"] == revision
    raw = export(client, args, revision)
    inspect_issue(raw, TITLE, [SAMPLES["A-2"]], groups=[(source_name("A"), 1)])
    updated = replace(SAMPLES["A-2"], note="Second measurement: 7 µm.")
    publish("A", [updated], refresh=plants["A"])
    new_revision = preview(client, args)["revision"]
    assert new_revision != revision
    assert client.get(EXPORT, query_string=[*args, ("revision", revision)]).status_code == 409
    inspect_issue(export(client, args, new_revision), TITLE, [updated], groups=[(source_name("A"), 1)])


def test_revision_binds_title_layout_and_eligible_read_state(client, plants):
    fid = plants["B"]
    args = query([fid], unread="0")
    revision = preview(client, args)["revision"]
    unread_args = query([fid], unread="1", per_feed="1")
    unread_revision = preview(client, unread_args)["revision"]
    mark(client, fid, SAMPLES["B-2"], True)
    assert preview(client, args)["revision"] == revision
    export(client, args, revision)
    assert preview(client, unread_args)["revision"] != unread_revision
    assert client.get(EXPORT, query_string=[*unread_args, ("revision", unread_revision)]).status_code == 409
    for changed in (query([fid], order="newest"), query([fid], title="复核周刊")):
        assert preview(client, changed)["revision"] != revision
        assert client.get(EXPORT, query_string=[*changed, ("revision", revision)]).status_code == 409


def test_read_filter_precedes_cap_and_hides_read_article_edits(client, plants, publish):
    fid = plants["B"]
    args = query([fid], unread="1", per_feed="1")
    mark(client, fid, SAMPLES["B-2"], True)
    revision = preview(client, args)["revision"]
    revised = replace(SAMPLES["B-2"], note="Signed off by the night shift.")
    publish("B", [revised], refresh=fid)
    assert preview(client, args)["revision"] == revision
    inspect_issue(export(client, args, revision), TITLE, [SAMPLES["B-1"]], groups=[(source_name("B"), 1)])
    mark(client, fid, revised, False)
    assert client.get(EXPORT, query_string=[*args, ("revision", revision)]).status_code == 409
    inspect_issue(export(client, args, preview(client, args)["revision"]), TITLE, [revised],
                  groups=[(source_name("B"), 1)])


def test_reordering_selected_feeds_changes_grouped_issue(client, plants):
    ids = [plants["A"], plants["B"]]
    args = query(ids, per_feed="1")
    revision = preview(client, args)["revision"]
    inspect_issue(export(client, args, revision), TITLE, [SAMPLES["A-3"], SAMPLES["B-2"]],
                  groups=[(source_name("A"), 1), (source_name("B"), 1)])
    reversed_args = query(reversed(ids), per_feed="1")
    assert client.get(EXPORT, query_string=[*reversed_args, ("revision", revision)]).status_code == 409
    reordered = preview(client, reversed_args)
    inspect_issue(export(client, reversed_args, reordered["revision"]), TITLE, [SAMPLES["B-2"], SAMPLES["A-3"]],
                  groups=[(source_name("B"), 1), (source_name("A"), 1)])


def test_date_filter_empty_preview_and_deleted_source(client, plants):
    args = query(plants.values(), since="2026-11-19")
    report = preview(client, args)
    assert report["total"] == 0 and [s["count"] for s in report["sources"]] == [0, 0]
    assert client.get(EXPORT, query_string=[*args, ("revision", report["revision"])]).status_code == 422
    args = query(plants.values())
    revision = preview(client, args)["revision"]
    payload(client.delete(RSS + "/" + plants["B"]))
    assert client.get(PREVIEW, query_string=args).status_code == 404
    assert client.get(EXPORT, query_string=[*args, ("revision", revision)]).status_code == 404


def test_subscribed_link_only_article_has_no_exportable_chapter(client, publish):
    article = Record("D-0", cached=False)
    fid = publish("D", [article])
    entries = f"{RSS}/{fid}/entries"
    row, = payload(client.get(entries))["items"]
    detail = payload(client.get(f"{entries}/{row['id']}"))["entry"]
    assert detail["link"] == article.link and detail["text"] == ""
    args = query([fid])
    report = preview(client, args)
    assert report["total"] == report["sources"][0]["count"] == 0
    assert client.get(EXPORT, query_string=[*args, ("revision", report["revision"])]).status_code == 422


def test_rule_boundaries(client, publish):
    start = date(2020, 1, 1)
    records = [Record(f"C-{i}", (start + timedelta(days=i)).isoformat() + "T00:00:00Z") for i in range(101)]
    fid = publish("C", records)
    for rules, count in (({}, 20), ({"per_feed": "100"}, 100)):
        args = query([fid], title="  " + "刊" * 100 + "  ", order="oldest", **rules)
        report = preview(client, args)
        assert report["title"] == "刊" * 100 and report["total"] == count
        inspect_issue(export(client, args, report["revision"]), report["title"], records[-count:])

    ids = [fid] + [publish(f"Station{i}", []) for i in range(1, 32)]
    args = query(ids, per_feed="1")
    report = preview(client, args)
    assert [s["id"] for s in report["sources"]] == ids
    assert [s["count"] for s in report["sources"]] == [1] + [0] * 31
    inspect_issue(export(client, args, report["revision"]), TITLE, records[-1:], groups=[(source_name("C"), 1)])
    too_many = query([*ids, publish("Station32", [])])
    assert client.get(PREVIEW, query_string=too_many).status_code == 400
    assert client.get(EXPORT, query_string=[*too_many, ("revision", report["revision"])]).status_code == 400


def test_invalid_rules_and_required_revision(client, plants):
    fid = plants["A"]
    args = query([fid])
    revision = preview(client, args)["revision"]
    for bad in (
        query([]), query([""]), [("feed", fid)], query([fid], title=" \t "), query([fid], title="刊" * 101),
        query([fid], unread="true"), query([fid], order="date"), query([fid], per_feed="0"),
        query([fid], per_feed="101"), query([fid], per_feed="1.5"),
        query([fid], since="2026-02-29"), query([fid], until="2026-11-16T00:00:00Z"),
        query([fid], since="20261116"), query([fid], until="2026-1-1"),
        query([fid], since="2026-11-17", until="2026-11-16"),
    ):
        assert client.get(PREVIEW, query_string=bad).status_code == 400, bad
        assert client.get(EXPORT, query_string=[*bad, ("revision", revision)]).status_code == 400, bad
    for extra in ([], [("revision", "")], [("revision", "broken")]):
        assert client.get(EXPORT, query_string=args + extra).status_code == 400


def test_oversize_in_utf8_bytes(client, publish, monkeypatch):
    from server import rss_issue

    fid = publish("D", [Record("D-1", note="校" * 600)])
    args = query([fid])
    revision = preview(client, args)["revision"]
    monkeypatch.setattr(rss_issue, "MAX_ISSUE_BYTES", 1024)
    assert client.get(PREVIEW, query_string=args).status_code == 422
    assert client.get(EXPORT, query_string=[*args, ("revision", revision)]).status_code == 422


def test_official_epubcheck(client, plants, tmp_path):
    if jar := os.environ.get("EPUBCHECK_JAR"):
        checker = [os.environ.get("JAVA", "java"), "-jar", jar]
    elif exe := shutil.which("epubcheck"):
        checker = [exe]
    else:
        pytest.skip("install EPUBCheck or set EPUBCHECK_JAR")

    args = query([plants["B"], plants["A"]])
    dest = tmp_path / "technical-issue.epub"
    dest.write_bytes(export(client, args, preview(client, args)["revision"]))
    run = subprocess.run([*checker, str(dest), "--failonwarnings", "--json", str(tmp_path / "epubcheck.json")],
                         capture_output=True, text=True, timeout=60, check=False)
    (tmp_path / "epubcheck.log").write_text(run.stdout + run.stderr, encoding="utf-8")
    assert run.returncode == 0, run.stdout + run.stderr
