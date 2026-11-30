"""Private RSS subscriptions through the real Flask routes, using synthetic engineering bulletins."""

import socket
from contextlib import contextmanager
from datetime import datetime, timedelta
from io import BytesIO

import pytest
from requests.exceptions import Timeout

API = "/api/rss"
RSS_URL = "https://operations.example/shift.xml"
ATOM_URL = "https://operations.example/process.atom"
FINAL_ATOM_URL = "https://press.example/plant/feeds/current.atom"


def rss_document(*pumps, dated=True):
    date = "<pubDate>Mon, 16 Nov 2026 09:30:00 +0200</pubDate>" if dated else ""
    items = "".join(f"""
      <item>
        <guid isPermaLink="false">pump-inspection-{n}</guid>
        <title>Pump {n} inspection</title>
        <author>reliability@operations.example</author>
        {date}
        <link>https://operations.example/inspections/{n}</link>
        <description><![CDATA[<p>Alignment measured on pump {n}.</p>
          <p>Record the reading in the shift log.</p>
          <img src="https://metrics.example/pixel.gif" width="1" height="1">]]></description>
      </item>""" for n in pumps)
    return f"""<rss version="2.0"><channel><title>Reliability bulletin</title>
      <link>https://operations.example/</link><description>Shift engineering reports</description>
      {items}</channel></rss>""".encode()


ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom" xml:base="../bulletins/">
  <id>urn:plant:metrology</id><title>Metrology bulletin</title>
  <updated>2026-11-16T07:30:00Z</updated>
  <entry xml:base="instruments/">
    <id>urn:plant:gauge-17</id><title>Gauge calibration</title>
    <author><name>Instrumentation team</name></author>
    <published>2026-11-16T09:30:00+02:00</published><updated>2026-11-16T07:30:00Z</updated>
    <link rel="self" href="record.atom"/>
    <link rel="alternate" xml:base="reports/" href="gauge-17"/>
    <content type="text">Use the literal label &lt;reference&gt;.

Accept a deviation of &lt; 2 mm.</content>
  </entry></feed>"""


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app import app
    from server import state

    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setenv("WR_DATA_DIR", str(tmp_path))

    def offline(*args, **kwargs):
        pytest.fail("RSS tests must not open a network connection or resolve a host")

    monkeypatch.setattr(socket, "getaddrinfo", offline)
    monkeypatch.setattr(socket.socket, "connect", offline)
    return app.test_client()


@pytest.fixture
def upstream(client, monkeypatch):
    from engine import rss

    documents = {
        RSS_URL: (RSS_URL, "application/rss+xml", rss_document(1, 2)),
        ATOM_URL: (FINAL_ATOM_URL, "application/atom+xml", ATOM),
    }

    @contextmanager
    def resource(url, limit, seconds):
        if url not in documents:
            pytest.fail(f"Unexpected upstream request to {url}")
        result = documents[url]
        if isinstance(result, Exception):
            raise result
        final_url, mimetype, data = result
        with BytesIO(data) as stream:
            yield final_url, mimetype, stream

    monkeypatch.setattr(rss, "resource", resource)
    return documents


@pytest.fixture(params=["timeout", "malformed"])
def failure(request):
    if request.param == "timeout":
        return Timeout("publisher timed out")
    return RSS_URL, "application/rss+xml", b"<rss><channel>"


def payload(response, *statuses):
    assert response.status_code in (statuses or (200,)), response.get_data(as_text=True)
    assert response.is_json
    return response.get_json()


def add(client, url=RSS_URL):
    result = payload(client.post(API, json={"url": url}), 200, 201)
    assert result["added"] is True
    feed = result["feed"]
    assert isinstance(feed["id"], str) and feed["id"]
    assert {"url", "title", "count", "unread", "updated_at", "last_checked", "error"} <= feed.keys()
    for key in ("updated_at", "last_checked"):
        if feed[key] != "":
            assert utc_time(feed[key]).utcoffset() == timedelta(0)
    assert not feed["error"]
    return feed


def utc_time(value):
    assert isinstance(value, str)
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def paragraphs(article):
    return [line.strip() for line in article["text"].splitlines() if line.strip()]


def test_empty_library_and_page(client):
    assert payload(client.get(API)) == {"feeds": []}
    page = client.get("/rss")
    assert page.status_code == 200 and page.mimetype == "text/html"


def test_rss_offline_detail_and_explicit_read_toggle(client, upstream):
    feed = add(client)
    entries = f"{API}/{feed['id']}/entries"
    assert (feed["url"], feed["title"], feed["count"], feed["unread"]) == (
        RSS_URL, "Reliability bulletin", 2, 2)
    upstream.clear()  # Even a swallowed/retried fetch here fails the test.
    assert payload(client.get(API))["feeds"] == [feed]
    listing = payload(client.get(entries, query_string={"limit": 30, "offset": 0}))
    assert listing["feed"] == feed and listing["next_offset"] is None
    assert sorted(item["title"] for item in listing["items"]) == ["Pump 1 inspection", "Pump 2 inspection"]
    row = next(item for item in listing["items"] if item["title"] == "Pump 1 inspection")
    assert isinstance(row["id"], str) and row["id"]
    assert row["author"] == "reliability@operations.example"
    assert row["link"] == "https://operations.example/inspections/1"
    assert utc_time(row["published"]).isoformat() == "2026-11-16T07:30:00+00:00"
    assert row["read"] is False and "text" not in row
    detail_url = f"{entries}/{row['id']}"
    detail = payload(client.get(detail_url))
    assert detail["feed"] == feed
    assert paragraphs(detail["entry"]) == ["Alignment measured on pump 1.", "Record the reading in the shift log."]
    assert {k: detail["entry"][k] for k in row} == row
    assert payload(client.get(entries + "?unread=1"))["items"] == listing["items"]

    for read in (True, False):
        result = payload(client.post(detail_url + "/read", json={"read": read}))
        assert result["entry"] == {**row, "read": read}
        assert result["feed"]["unread"] == (1 if read else 2)
        assert payload(client.get(detail_url))["entry"]["read"] is read
        unread = payload(client.get(entries + "?unread=1"))
        assert (row["id"] in [item["id"] for item in unread["items"]]) is (not read)
        assert unread["feed"] == result["feed"]


def test_atom_plain_text_and_nested_bases_after_redirect(client, upstream):
    feed = add(client, ATOM_URL)
    assert (feed["title"], feed["count"], feed["unread"]) == ("Metrology bulletin", 1, 1)
    upstream.clear()
    entries = f"{API}/{feed['id']}/entries"
    row, = payload(client.get(entries))["items"]
    assert isinstance(row["id"], str) and row["id"]
    assert row["title"] == "Gauge calibration" and row["author"] == "Instrumentation team"
    assert row["link"] == "https://press.example/plant/bulletins/instruments/reports/gauge-17"
    assert utc_time(row["published"]).isoformat() == "2026-11-16T07:30:00+00:00"
    detail = payload(client.get(f"{entries}/{row['id']}"))["entry"]
    assert paragraphs(detail) == ["Use the literal label <reference>.", "Accept a deviation of < 2 mm."]


def test_duplicate_add_and_refresh_preserve_identity_and_marks(client, upstream):
    feed = add(client)
    base = f"{API}/{feed['id']}"
    entries = base + "/entries"
    old = {row["title"]: row["id"] for row in payload(client.get(entries))["items"]}
    assert len(set(old.values())) == 2
    payload(client.post(f"{entries}/{old['Pump 1 inspection']}/read", json={"read": True}))
    duplicate = payload(client.post(API, json={"url": RSS_URL}))
    assert duplicate["added"] is False and duplicate["feed"]["id"] == feed["id"]
    assert duplicate["feed"]["unread"] == 1

    upstream[RSS_URL] = (RSS_URL, "application/rss+xml", rss_document(3, 2, 1))
    updated = payload(client.post(base + "/refresh"))["feed"]
    assert (updated["id"], updated["count"], updated["unread"]) == (feed["id"], 3, 2)
    assert payload(client.get(API))["feeds"] == [updated]
    rows = {row["title"]: row for row in payload(client.get(entries))["items"]}
    for title, eid in old.items():
        assert rows[title]["id"] == eid
        assert rows[title]["read"] is (title == "Pump 1 inspection")
    new = rows["Pump 3 inspection"]
    assert isinstance(new["id"], str) and new["id"] and new["id"] not in old.values()
    assert new["read"] is False


def test_unread_pagination_skips_only_read_entries(client, upstream):
    upstream[RSS_URL] = (RSS_URL, "application/rss+xml", rss_document(*range(8)))
    feed = add(client)
    entries = f"{API}/{feed['id']}/entries"
    rows = payload(client.get(entries))["items"]
    assert len(rows) == 8
    for row in rows[::3]:
        payload(client.post(f"{entries}/{row['id']}/read", json={"read": True}))
    expected = [row["id"] for index, row in enumerate(rows) if index % 3]
    seen = []
    offset = 0
    while offset is not None:
        page = payload(client.get(entries, query_string={"unread": 1, "offset": offset, "limit": 2}))
        assert 0 < len(page["items"]) <= 2 and all(row["read"] is False for row in page["items"])
        seen.extend(row["id"] for row in page["items"])
        assert len(seen) <= len(expected)
        following = page["next_offset"]
        assert following is None or (type(following) is int and following > offset)
        offset = following
    assert seen == expected


def test_default_page_and_undated_bulletins(client, upstream):
    upstream[RSS_URL] = (RSS_URL, "application/rss+xml", rss_document(*range(31), dated=False))
    feed = add(client)
    entries = f"{API}/{feed['id']}/entries"
    first = payload(client.get(entries))
    assert len(first["items"]) == 30 and first["next_offset"] == 30
    last = payload(client.get(entries, query_string={"offset": first["next_offset"]}))
    assert len(last["items"]) == 1 and last["next_offset"] is None
    items = first["items"] + last["items"]
    assert len({item["id"] for item in items}) == 31
    assert all(item["published"] == "" for item in items)


def test_failed_refresh_keeps_cached_articles_and_read_state(client, upstream, failure):
    feed = add(client)
    base = f"{API}/{feed['id']}"
    entries = base + "/entries"
    row = payload(client.get(entries))["items"][0]
    detail = f"{entries}/{row['id']}"
    payload(client.post(detail + "/read", json={"read": True}))
    cached_rows = payload(client.get(entries))["items"]
    article = payload(client.get(detail))["entry"]
    upstream[RSS_URL] = failure
    result = payload(client.post(base + "/refresh"), 502)
    assert result["error"] and result["feed"]["error"]
    assert (result["feed"]["id"], result["feed"]["count"], result["feed"]["unread"]) == (feed["id"], 2, 1)
    upstream.clear()
    assert payload(client.get(API))["feeds"] == [result["feed"]]
    assert payload(client.get(entries))["items"] == cached_rows
    assert payload(client.get(detail))["entry"] == article


@pytest.mark.parametrize("url", ["", "not an address", "file:///example/bulletin.xml"])
def test_invalid_address_is_client_error(client, upstream, url):
    response = client.post(API, json={"url": url})
    assert 400 <= response.status_code < 500
    assert payload(client.get(API))["feeds"] == []


def test_upstream_add_errors(client, upstream, failure):
    upstream[RSS_URL] = failure
    assert payload(client.post(API, json={"url": RSS_URL}), 502)["error"]


def test_empty_feed_unknown_entries_and_unsubscribe(client, upstream):
    upstream[RSS_URL] = (RSS_URL, "application/rss+xml", rss_document())
    empty = add(client)
    assert (empty["count"], empty["unread"]) == (0, 0)
    entries = f"{API}/{empty['id']}/entries"
    page = payload(client.get(entries))
    assert page["items"] == [] and page["next_offset"] is None
    assert client.get(entries + "/unknown").status_code == 404
    assert client.post(entries + "/unknown/read", json={"read": True}).status_code == 404

    feed = add(client, ATOM_URL)
    base = f"{API}/{feed['id']}"
    row, = payload(client.get(base + "/entries"))["items"]
    upstream.clear()
    assert payload(client.delete(base)) == {"ok": True}
    assert payload(client.get(API))["feeds"] == [empty]
    assert client.get(base + "/entries").status_code == 404
    detail = f"{base}/entries/{row['id']}"
    assert client.get(detail).status_code == 404
    assert client.post(detail + "/read", json={"read": True}).status_code == 404
    assert client.post(base + "/refresh").status_code == 404
    assert client.delete(base).status_code == 404
