"""Publisher audience metadata is checked before feed text is committed to the library."""
from contextlib import contextmanager
from io import BytesIO

import pytest


@pytest.mark.parametrize("feed_audience", [
    "", "<d:audience>幼兒</d:audience>",
    '<d:audience r:resource="http://id.loc.gov/vocabulary/maudience/pre"/>',
])
def test_publication_readership_at_ingestion(tmp_path, monkeypatch, feed_audience):
    from app import app
    from engine import opds_audience_data, rss
    from server import state

    edition = next(iter(opds_audience_data.PG_EDITIONS - opds_audience_data.PG_RETAIN))
    xml = f"""<rss version="2.0" xmlns:d="http://purl.org/dc/terms/"
             xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><channel>
      <title>Materials engineering bulletin</title>{feed_audience}
      <item><title>Materials assessment</title><d:audience>小学生</d:audience>
      <description>WITHHELD-CONTENT-MARKER</description></item>
      <item><title>Edition record</title><d:audience r:resource="https://id.loc.gov/vocabulary/maudience/pri"/>
      <description>WITHHELD-AGE-MARKER</description></item>
      <item><title>Catalog record</title><link>https://www.gutenberg.org/ebooks/{edition}</link>
      <description>WITHHELD-EDITION-MARKER</description></item>
      <item><title>儿童设施的材料检测</title><d:audience>工程师</d:audience>
      <description>检验机构的抽样流程。</description></item></channel></rss>""".encode()
    url = "https://engineering.example/safety.xml"
    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))

    @contextmanager
    def resource(*_):
        yield url, "application/rss+xml", BytesIO(xml)

    monkeypatch.setattr(rss, "resource", resource)
    client = app.test_client()
    result = client.post("/api/rss", json={"url": url})
    if feed_audience:
        assert result.status_code == 422
        assert client.get("/api/rss").get_json()["feeds"] == []
    else:
        assert result.status_code == 201
        feed = result.get_json()["feed"]
        assert feed["count"] == 1
        rows = client.get("/api/rss/" + feed["id"] + "/entries").get_json()["items"]
        assert [item["title"] for item in rows] == ["儿童设施的材料检测"]
        # The publisher later assigns its entire channel a different readership.
        xml = xml.replace(b"<channel>", "<channel><d:audience>低龄儿童</d:audience>".encode())
        changed = client.post("/api/rss/" + feed["id"] + "/refresh")
        assert changed.status_code == 422
        assert changed.get_json()["feed"]["count"] == 1
        assert client.get("/api/rss/" + feed["id"] + "/entries/" + rows[0]["id"]).get_json()["entry"]["text"] == "检验机构的抽样流程。"
    assert b"WITHHELD-" not in (tmp_path / "rss.sqlite3").read_bytes()


@pytest.mark.parametrize(("sequence", "status", "count"), [
    ('<items><r:Seq><r:li r:resource="calibration"/><r:li r:resource="calibration"/></r:Seq></items>', 201, 1),
    ("<items><r:Seq/></items>", 201, 0),
    ("", 502, None),
])
def test_rdf_only_imports_members_of_the_subscribed_channel(tmp_path, monkeypatch, sequence, status, count):
    from app import app
    from engine import rss
    from server import state

    url = "https://engineering.example/journals/index.rdf"
    xml = f"""<r:RDF xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
        xmlns="http://purl.org/rss/1.0/" xmlns:d="http://purl.org/dc/terms/">
      <channel r:about="lab" xml:base="../lab/"><title>计量通报</title>{sequence}</channel>
      <channel r:about="schools" xml:base="../schools/"><title>分龄版</title><d:audience>小学生</d:audience>
        <items><r:Seq><r:li r:resource="calibration"/></r:Seq></items></channel>
      <item r:about="../schools/calibration"><title>WITHHELD-RDF-ENTRY</title></item>
      <item r:about="../lab/calibration"><title>检验规程</title></item>
    </r:RDF>""".encode()

    @contextmanager
    def resource(*_):
        yield url, "application/rdf+xml", BytesIO(xml)

    monkeypatch.setattr(state, "DATA_DIR", str(tmp_path))
    monkeypatch.setattr(rss, "resource", resource)
    client = app.test_client()
    result = client.post("/api/rss", json={"url": url})
    assert result.status_code == status, result.get_json()
    if count is None:
        assert client.get("/api/rss").get_json()["feeds"] == []
    else:
        feed = result.get_json()["feed"]
        assert feed["count"] == count
        rows = client.get("/api/rss/" + feed["id"] + "/entries").get_json()["items"]
        assert [row["title"] for row in rows] == (["检验规程"] if count else [])
    assert b"WITHHELD-RDF-ENTRY" not in (tmp_path / "rss.sqlite3").read_bytes()
