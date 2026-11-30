"""Publisher formats which encode order and paragraphs differently."""
from engine import rss


def test_rdf_sequence_and_full_text_override_summary():
    xml = b"""<r:RDF xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
        xmlns="http://purl.org/rss/1.0/" xmlns:c="http://purl.org/rss/1.0/modules/content/"
        xmlns:d="http://purl.org/dc/elements/1.1/" xml:base="https://engineering.example/standards/">
      <channel r:about="index"><title>Standards bulletin</title><items><r:Seq>
        <r:li r:resource="gauge"/><r:li r:resource="laser"/>
      </r:Seq></items></channel>
      <item r:about="laser"><title>Laser calibration</title></item>
      <item r:about="gauge"><title>Gauge calibration</title><link>gauge/report</link>
        <description>Abstract</description><d:creator>Metrology lab</d:creator>
        <c:encoded><![CDATA[<p>Inspect the seal.</p><p>Compare the <em>reference</em> pressure.</p>]]></c:encoded>
      </item></r:RDF>"""
    title, entries = rss.parse(xml, "https://engineering.example/feed")
    assert title == "Standards bulletin"
    assert [entry["title"] for entry in entries] == ["Gauge calibration", "Laser calibration"]
    assert entries[0]["link"] == "https://engineering.example/standards/gauge/report"
    assert entries[0]["author"] == "Metrology lab"
    assert entries[0]["text"] == "Inspect the seal.\n\nCompare the reference pressure."


def test_atom_xhtml_display_and_external_content_summary():
    xml = b"""<feed xmlns="http://www.w3.org/2005/Atom">
      <title>Equipment updates</title><author><name>Service lab</name></author>
      <entry><id>urn:lab:1</id><title>Setup</title><content type="xhtml">
        <div xmlns="http://www.w3.org/1999/xhtml"><p>Set A &amp; B.</p>
        <p>Measure <b>both</b> values.<br/>Repeat.</p></div></content></entry>
      <entry><id>urn:lab:2</id><title>Notice</title><content type="application/pdf" src="part.pdf"/>
        <summary>Calibration diagram at publisher.</summary></entry></feed>"""
    _, entries = rss.parse(xml, "https://engineering.example/feed")
    assert [entry["text"] for entry in entries] == [
        "Set A & B.\n\nMeasure both values.\nRepeat.", "Calibration diagram at publisher."]
    assert all(entry["author"] == "Service lab" for entry in entries)


def test_single_rdf_channel_without_sequence_keeps_legacy_items():
    xml = b"""<r:RDF xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
        xmlns="http://purl.org/rss/1.0/"><channel r:about="index"><title>Lab notes</title></channel>
        <item r:about="seal"><title>Seal inspection</title></item></r:RDF>"""
    _, entries = rss.parse(xml, "https://engineering.example/index")
    assert [entry["title"] for entry in entries] == ["Seal inspection"]
