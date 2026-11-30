"""Offline publisher metadata for the same professional bulletin in different editions."""
import json
from xml.etree import ElementTree

import pytest

from engine import opds


def element(tag, fields):
    xml = (f'<{tag} xmlns:a="http://www.w3.org/2005/Atom" xmlns:d="http://purl.org/dc/terms/" '
           f'xmlns:s="https://schema.org/" xmlns:r="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
           f'{fields}</{tag}>')
    return ElementTree.fromstring(xml)


@pytest.mark.parametrize(("tag", "fields"), [
    ("channel", "<audience>学龄前儿童</audience>"),
    ("item", '<audience xmlns="http://purl.org/rss/1.0/">兒童讀者</audience>'),
    ("item", "<d:audience>學齡前兒童</d:audience>"),
    ("a:entry", "<s:audience>  FOR   Kids </s:audience>"),
    ("item", '<category domain="audience">小学生</category>'),
    ("item", '<category domain="age-group">Ages 6–9</category>'),
    ("a:feed", '<a:category scheme="http://purl.org/dc/terms/audience" term="k" label="幼兒"/>'),
    ("a:entry", '<a:category term="For preschoolers"/>'),
    ("item", "<d:audience>Kids</d:audience><category>For discussion</category>"),
    ("channel", "<category>適讀對象：兒童</category>"),
    ("item", "<s:typicalAgeRange>4–8</s:typicalAgeRange>"),
    ("item", ("<s:audience><s:PeopleAudience><s:suggestedMaxAge>7</s:suggestedMaxAge>"
              "</s:PeopleAudience></s:audience>")),
    ("a:entry", '<d:audience r:resource="https://ns.editeur.org/onix/en/28/02"/>'),
])
def test_publisher_declares_child_readership(tag, fields):
    assert opds.excluded_syndication_content(element(tag, fields)) is True


@pytest.mark.parametrize(("tag", "fields"), [
    ("item", "<title>For kids</title><description>给儿童</description>"),
    ("a:entry", '<a:category term="Children"/><a:category term="兒童心理學"/>'),
    ("channel", "<category>儿童文学</category><category>儿童</category>"),
    ("a:feed", "<a:entry><d:audience>Kids</d:audience></a:entry>"),
    ("item", "<description><audience>儿童</audience></description>"),
    ("item", "<d:audience>研究儿童的教师</d:audience>"),
    ("item", "<d:audience>Children</d:audience><d:audience>Educators</d:audience>"),
    ("a:entry", ('<a:category term="for kids"/><s:audience><s:educationalRole>teacher</s:educationalRole>'
                 '</s:audience>')),
    ("a:entry", '<a:category scheme="age-group" term="9-16歲"/>'),
    ("item", "<category>For educators</category><s:typicalAgeRange>6-9</s:typicalAgeRange>"),
    ("channel", "<category>General literature</category><s:typicalAgeRange>9-18</s:typicalAgeRange>"),
])
def test_topic_mixed_audience_and_nested_records_are_retained(tag, fields):
    assert opds.excluded_syndication_content(element(tag, fields)) is False


@pytest.mark.parametrize("encoding", ["atom", "json"])
def test_opds_combines_publisher_audiences_across_vocabularies(encoding):
    url = "https://opds-test.pglaf.org/opds/search"
    editions = [("Station A", "General", "Children"), ("Station B", "General", "幼兒"),
                ("Calibration teaching notes", "小学生", "Teachers"), ("Survey journal", "General", "General literature")]
    if encoding == "atom":
        entries = [f"<a:entry><a:title>{title}</a:title><s:audience>{schema}</s:audience>"
                   f"<d:audience>{dc}</d:audience></a:entry>" for title, schema, dc in editions]
        data = ElementTree.tostring(element("a:feed", "".join(entries)))
    else:
        meta = [{"metadata": {"title": title, "audience": schema, "http://purl.org/dc/terms/audience": dc}}
                for title, schema, dc in editions]
        data = json.dumps({"metadata": {}, "publications": meta}).encode()
    books = opds.read_feed(data, url)["sections"][0]["books"]
    assert [book["title"] for book in books] == ["Calibration teaching notes", "Survey journal"]


@pytest.mark.parametrize(("label", "expected"), [
    ("３至６歲兒童", True), ("children aged 3 to 6", True),
    ("6到11岁的儿童", True), ("Children ages 9 to 17", False),
    ("3至6岁儿童的家长", False), ("ages 6 and up", False),
])
def test_explicit_age_band_preserves_age_span_and_professional_context(label, expected):
    node = element("item", f"<d:audience>{label}</d:audience>")
    assert opds.excluded_syndication_content(node) is expected


@pytest.mark.parametrize(("readership", "expected"), [
    ("未标注", True), ("unknown", True), ("幼児", True), ("未就学児", True),
    ("小学校低学年", True), ("教員", False), ("for teachers", False),
])
def test_placeholder_cannot_mask_a_declared_age_band(readership, expected):
    fields = f"<d:audience>{readership}</d:audience><s:typicalAgeRange>4–6</s:typicalAgeRange>"
    assert opds.excluded_syndication_content(element("item", fields)) is expected


def test_localized_publisher_audiences_in_opds_json():
    def edition(title, labels):
        values = [{"@value": label, "@language": "ja"} for label in labels]
        return {"metadata": {"title": title, "audience": {"audienceType": values}}}

    data = {"metadata": {}, "publications": [
        edition("分龄样本", ["未就学児"]), edition("教师用书", ["教員"]), edition("共同研修", ["幼児", "教員"])]}
    books = opds.read_feed(json.dumps(data).encode(),
                           "https://opds-test.pglaf.org/opds/search")["sections"][0]["books"]
    assert [book["title"] for book in books] == ["教师用书", "共同研修"]


@pytest.mark.parametrize("vocab", ["http://schema.org/", "https://schema.org/"])
def test_catalog_recognizes_expanded_publisher_fields_without_losing_mixed_audiences(vocab):
    def edition(title, fields):
        return {"metadata": {"title": title, **fields}}

    def age_band(low, high):
        return {vocab + "suggestedMinAge": [{"@value": low}],
                vocab + "suggestedMaxAge": [{"@value": high}]}

    catalog = {"metadata": {}, "publications": [
        edition("版本甲", {vocab + "typicalAgeRange": [{"@value": "4–7"}]}),
        edition("版本乙", {vocab + "audience": [age_band(3, 8)]}),
        edition("版本丙", {vocab + "audience": [{vocab + "audienceType": [{"@value": "幼兒", "@language": "zh"}]}]}),
        edition("教师版", {vocab + "typicalAgeRange": [{"@value": "4–7"}],
                          vocab + "audience": [{vocab + "educationalRole": [{"@value": "teacher"}]}]}),
        edition("混合年龄版", {vocab + "audience": [age_band(3, 8), age_band(16, 25)]}),
        edition("开放年龄版", {vocab + "typicalAgeRange": [{"@value": "11-"}]}),
        edition("设施调查", {"https://publisher.example/typicalAgeRange": [{"@value": "4–7"}]}),
    ]}
    books = opds.read_feed(json.dumps(catalog).encode(),
                           "https://opds-test.pglaf.org/opds/search")["sections"][0]["books"]
    assert [book["title"] for book in books] == ["教师版", "混合年龄版", "开放年龄版", "设施调查"]


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_library_of_congress_audience_identifiers(scheme):
    vocab = scheme + "://id.loc.gov/vocabulary/maudience"
    for code, excluded in (("pre", True), ("pri", True), ("pad", False), ("adu", False), ("juv", False)):
        for fields in (f'<d:audience r:resource="{vocab}/{code}"/>',
                       f'<a:category scheme="{vocab}" term="{code}"/>'):
            assert opds.excluded_syndication_content(element("a:entry", fields)) is excluded
    assert not opds.excluded_syndication_content(element("item", '<d:audience>pri</d:audience>'))
    assert not opds.excluded_syndication_content(element("item", '<category>preschool</category>'))
    assert not opds.excluded_syndication_content(element("item",
        f'<d:audience r:resource="{vocab}/pre"/><d:audience r:resource="{vocab}/spe"/>'))


def test_opds_reads_audience_from_cataloged_edition():
    vocab = "http://id.loc.gov/vocabulary/maudience"
    specs = [{"audience":{"@id":vocab + "/pri"}},
             {"subject":[{"scheme":vocab, "code":"pre"}]},
             {"subject":[{"scheme":vocab, "code":"gen"}], "typicalAgeRange":"4–6"},
             {"subject":[{"scheme":vocab, "code":"spe"}]},
             {"audience":{"@id":"https://elsewhere.example/vocabulary/maudience/pre"}}]
    data = {"metadata":{"title":"编目记录"}, "publications":[
        {"metadata":{"title":f"版本 {i}", **spec}, "links":[{"rel":"http://opds-spec.org/acquisition",
         "type":"application/epub+zip","href":f"/{i}.epub"}]} for i, spec in enumerate(specs)]}
    result = opds.read_feed(json.dumps(data).encode(), "https://opds-test.pglaf.org/opds/search")
    assert [book["title"] for book in result["sections"][0]["books"]] == ["版本 3", "版本 4"]
