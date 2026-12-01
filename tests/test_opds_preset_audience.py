import json

import pytest

from engine import opds

PG = "https://opds-test.pglaf.org/opds/"
TXT = "https://www.textos.info/"
WL = "https://wolnelektury.pl/opds/"
UNG = "https://unglue.it/api/opds/"
PG_SHELVES = "https://www.gutenberg.org/ebooks/bookshelf/"
BISAC = "https://www.bisg.org/#bisac"


def atom(entries, links="", base=""):
    return (f'<feed xmlns="http://www.w3.org/2005/Atom" xmlns:d="http://purl.org/dc/terms/" '
            f'xmlns:s="http://schema.org/" xml:base="{base}">{links}{entries}</feed>').encode()


def entry(title, metadata=""):
    return f'<entry><title>{title}</title>{metadata}</entry>'


def books(feed):
    return [b["title"] for section in feed["sections"] for b in section["books"]]


@pytest.mark.parametrize("url", [PG + "search?query=children", TXT + "busqueda.atom&query=infantil",
                                 WL + "search/?q=dzieci", UNG + "epub/?page=2"])
def test_only_explicit_child_audience_is_filtered_on_preset_search_and_pages(url):
    data = atom(entry("甲", "<d:audience>Children</d:audience>")
                + entry("乙", "<s:audience><s:PeopleAudience><s:audienceType>Children</s:audienceType>"
                              "</s:PeopleAudience></s:audience>")
                + entry("儿童心理研究", "<summary>Children's stories, ages 3–6</summary>")
                + entry("成人研究", "<category term=\"Children\"/><d:audience>Researchers</d:audience>")
                + entry("家庭共读", "<d:audience>Children</d:audience><d:audience>Adults</d:audience>")
                + entry("无资料"))
    assert books(opds.read_feed(data, url)) == ["儿童心理研究", "成人研究", "家庭共读", "无资料"]


@pytest.mark.parametrize("url", ["https://books.example/opds/", "https://unglue.it.example/opds/",
                                 "https://www.textos.info/custom/feed.atom", PG.replace(".org/", ".org:8443/"),
                                 WL + "user/shelf/", UNG + "my-private-list/"])
def test_personal_catalog_can_reuse_preset_base_self_links_and_classifications(url):
    data = atom(entry("保留", '<d:audience>Children</d:audience>'),
                '<link rel="self" href="https://opds-test.pglaf.org/opds/"/>', PG)
    assert books(opds.read_feed(data, url)) == ["保留"]


def test_gutenberg_groups_facets_subject_and_mixed_shelf():
    child = {"href": "bookshelves?id=20", "title": "馆方书架"}
    mixed = {"href": "bookshelves?id=636", "title": "Children & Young Adult Reading"}
    pg_subject = {"scheme": PG_SHELVES, "code": "20", "name": "Children's Literature"}
    metas = [{"title": "甲", "subject": pg_subject},
             {"title": "乙", "subject": [{"scheme": BISAC, "code": "JNF000000"}]},
             {"title": "丙", "audience": {"@id": "https://ns.editeur.org/onix/en/28/02"}},
             {"title": "青少年", "subject": {"scheme": PG_SHELVES, "code": "636"}},
             {"title": "为何研究儿童文学", "subject": {"scheme": "unrelated", "code": "20"}},
             {"title": "Juvenile Fiction", "description": "written for children"},
             {"title": "医学", "subject": {"scheme": BISAC, "code": "MED069000"}},
             {"title": "裸码", "audience": "02"}]
    docs = [{"metadata": m} for m in metas]
    data = json.dumps({"metadata": {"title": "Library"}, "navigation": [child, mixed],
                       "groups": [{"metadata": {"title": "选书"}, "publications": docs},
                                  {"links": [dict(child, rel="self")], "publications": [{"metadata": {"title": "一"}}]}],
                       "facets": [{"links": [child, mixed]}], "links": [{"rel": "next", "href": "search?page=2"}]}).encode()
    feed = opds.read_feed(data, PG)
    assert books(feed) == [m["title"] for m in metas[3:]]
    assert feed["sections"][0]["navigation"] == [{"title": mixed["title"], "url": PG + mixed["href"]}]
    assert len(feed["sections"]) == 2
    assert [i["url"] for i in feed["facets"][0]["choices"]] == [PG + mixed["href"]]
    assert feed["pages"][0]["url"] == PG + "search?page=2"
    # Same wire document at a reader-supplied URL stays unfiltered.
    assert len(books(opds.read_feed(data, "https://mine.example/opds/"))) == len(metas) + 1


def test_textos_exact_scheme_and_truncated_term_from_real_category_feed():
    tags = 'scheme="https://www.textos.info/etiquetas"'
    data = atom(entry("Paco Yunque", f'<category {tags} term="cuento-infantil"/>')
                + entry("Abuelita", f'<category {tags} term="cuento-infant" label="Cuento infantil"/>')
                + entry("原样保留", '<category scheme="https://example.org/tags" term="cuento-infantil"/>')
                + entry("研究", f'<category {tags} term="estudio-del-cuento-infantil"/>')
                + entry("Cuento infantil", '<link type="application/atom+xml" href="autor.atom&amp;id=123"/>')
                + entry("西语分类", '<link type="application/atom+xml" href="etiqueta.atom&amp;tag=novela-infantil"/>'),
                '<link rel="previous" href="populares.atom"/><link rel="next" href="populares.atom&amp;page=3"/>')
    parsed = opds.read_feed(data, TXT + "populares.atom&page=2")
    assert books(parsed) == ["原样保留", "研究"]
    assert [n["title"] for n in parsed["sections"][0]["navigation"]] == ["Cuento infantil"]
    assert [p["url"] for p in parsed["pages"]] == [TXT + "populares.atom", TXT + "populares.atom&page=3"]


def test_unglue_form_subdivision_not_subject_of_research():
    terms = ["Dogs -- Juvenile fiction", "JUVENILE FICTION / Classics", "Children's stories",
             "Children's stories -- History and criticism", "Child psychology", "Young adult fiction",
             "Children's literature, English", "Children"]
    data = atom("".join(entry(t, f'<category term="{t}"/>') for t in terms))
    assert books(opds.read_feed(data, UNG + "epub/by-sa/?page=1")) == terms[3:]


def test_wolne_mixed_audience_genre_and_fables_stay_available():
    titles = ["powieść dla dzieci i młodzieży", "Bajka", "Baśń"]
    data = atom("".join(entry(t, f'<link type="application/atom+xml" href="genre/{i}/"/>')
                        for i, t in enumerate(titles)))
    assert [n["title"] for n in opds.read_feed(data, WL)["sections"][0]["navigation"]] == titles
    assert books(opds.read_feed(atom(entry("Serce")), WL + "genre/powiesc-dla-dzieci-i-mlodziezy/")) == ["Serce"]


@pytest.mark.parametrize(("url", "next_page"), [
    (PG + "bookshelves?id=20", "?limit=25&page=2&id=20"),
    (TXT + "etiqueta.atom&tag=cuento-infantil", "etiqueta.atom&tag=cuento-infantil&page=2"),
    (UNG + "kw.Children%27s%20stories/", "?order_by=popular&page=1"),
])
def test_dedicated_category_filters_even_sparse_records_on_following_page(url, next_page):
    data = json.dumps({"metadata": {"title": "分类"}, "publications": [{"metadata": {"title": "无受众字段"}}],
                       "links": [{"rel": "next", "href": next_page}]}).encode()
    feed = opds.read_feed(data, url)
    assert not books(feed)
    next_url, = [p["url"] for p in feed["pages"]]
    assert not books(opds.read_feed(data, next_url))
    assert books(opds.read_feed(data, PG + "search?query=bookshelves%3Fid%3D20")) == ["无受众字段"]


def test_preset_browser_can_leave_filtered_empty_page_and_return(reader_browser, monkeypatch):
    from contextlib import contextmanager
    from io import BytesIO

    from playwright.sync_api import expect

    second = PG + "search?page=2"
    pages = {
        PG: ({"title": "甲", "audience": "Children"}, {"rel": "next", "href": second}),
        second: ({"title": "儿童文学批评", "audience": "Researchers"}, {"rel": "previous", "href": PG}),
    }
    fetched = []

    @contextmanager
    def fetch(url, limit, seconds):
        fetched.append(url)
        meta, link = pages[url]
        data = {"metadata": {"title": "分类测试"}, "publications": [{"metadata": meta}], "links": [link]}
        yield url, "application/opds+json", BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(opds, "resource", fetch)
    base, page = reader_browser
    page.goto(base + "/opds")
    page.get_by_role("link", name="古登堡计划").click()
    expect(page.get_by_text("书目当前为空")).to_be_visible()
    page.get_by_role("link", name="下一页").click()
    expect(page.get_by_text("儿童文学批评")).to_be_visible()
    page.get_by_role("link", name="上一页").click()
    expect(page.get_by_text("书目当前为空")).to_be_visible()
    assert fetched == [PG, second, PG]


def test_declared_age_range_and_coded_category_are_distinct_from_reading_level():
    rows = [{"title": "甲", "typicalAgeRange": "3-6"},
            {"title": "乙", "audience": {"audienceType": "Children"}},
            {"title": "丙", "subject": {"scheme": "http://purl.org/dc/terms/LCSH", "name": "Space -- Juvenile fiction"}},
            {"title": "开放年龄", "typicalAgeRange": "8-"},
            {"title": "跨年龄", "typicalAgeRange": "9-18"},
            {"title": "错误范围", "typicalAgeRange": "8-3"},
            {"title": "入门读物", "readingLevel": "3-6", "contentRating": "G"},
            {"title": "儿童文学批评", "subject": {"scheme": BISAC, "code": "LIT009000"}}]
    data = json.dumps({"metadata": {}, "publications": [{"metadata": m} for m in rows]}).encode()
    assert books(opds.read_feed(data, PG + "search?page=3")) == [r["title"] for r in rows[3:]]
    assert books(opds.read_feed(atom(entry("甲", "<s:typicalAgeRange>0-5</s:typicalAgeRange>")
                                    + entry("乙", "<s:contentRating>G</s:contentRating>")), WL)) == ["乙"]


@pytest.mark.parametrize("encoding", ["atom", "json"])
@pytest.mark.parametrize(("ages", "codes", "role", "visible"), [
    pytest.param(["unknown"], ["JUV000000"], None, False, id="unknown-with-juvenile-fiction"),
    pytest.param(["11-6"], ["JNF000000"], None, False, id="reversed-with-juvenile-nonfiction"),
    pytest.param([" 6 - 11 "], [], None, False, id="spaced-hyphen"),
    pytest.param(["6\u00a0–\u00a011"], [], None, False, id="typeset-en-dash"),
    pytest.param(["9 – 12"], ["JUV000000"], None, True, id="mixed-age-edition"),
    pytest.param(["8 -"], ["JNF000000"], None, True, id="open-upper-bound"),
    pytest.param(["8+"], ["JUV000000"], None, True, id="ages-eight-and-up"),
    pytest.param(["unknown", "6–9"], [], None, False, id="usable-age-among-placeholders"),
    pytest.param(["6–9", "12-18"], ["JUV000000"], None, True, id="multiple-readership-bands"),
    pytest.param(["6–9"], ["JNF000000"], "teacher", True, id="teacher-edition"),
    pytest.param(["unknown"], ["JUV000000", "LIT009000"], None, True, id="criticism-with-placeholder"),
    pytest.param(["6–9"], ["LIT009000"], None, True, id="criticism-with-typeset-range"),
    pytest.param(["unknown"], [], None, True, id="no-classification"),
    pytest.param(["11-6"], [], None, True, id="reversed-without-classification"),
])
def test_age_evidence_and_publication_classification(encoding, ages, codes, role, visible):
    title = "河岸测绘笔记"
    if encoding == "atom":
        fields = "".join(f"<s:typicalAgeRange>{age}</s:typicalAgeRange>" for age in ages)
        fields += "".join(f'<category scheme="{BISAC}" term="{code}"/>' for code in codes)
        if role:
            fields += f"<s:audience><s:educationalRole>{role}</s:educationalRole></s:audience>"
        data = atom(entry(title, fields))
    else:
        meta = {"title": title, "typicalAgeRange": ages[0] if len(ages) == 1 else ages,
                "subject": [{"scheme": BISAC, "code": code} for code in codes]}
        if role:
            meta["audience"] = {"educationalRole": role}
        data = json.dumps({"metadata": {}, "publications": [{"metadata": meta}]}).encode()

    assert books(opds.read_feed(data, PG + "search")) == ([title] if visible else [])
    assert books(opds.read_feed(data, "https://personal.example/feed")) == [title]


@pytest.mark.parametrize("encoding", ["atom", "json"])
def test_generic_feed_audience_respects_edition_age_and_subject(encoding):
    titles = ["限定年龄版", "分龄版", "普通版", "跨年龄版", "成人研究版"]
    if encoding == "json":
        fields = [{"typicalAgeRange": "3-6"}, {"subject": {"scheme": BISAC, "code": "JUV000000"}},
                  {}, {"typicalAgeRange": "9-18"}, {"audience": ["Children", "Researchers"]}]
        data = json.dumps({"metadata": {}, "publications": [
            {"metadata": {"title": title, "audience": {"audienceType": "General"}, **field}}
            for title, field in zip(titles, fields)]}).encode()
    else:
        tags = ["<s:typicalAgeRange>3-6</s:typicalAgeRange>", f'<category scheme="{BISAC}" term="JUV000000"/>',
                "", "<s:typicalAgeRange>9-18</s:typicalAgeRange>",
                "<d:audience>Children</d:audience><d:audience>Researchers</d:audience>"]
        data = atom("".join(entry(title, "<d:audience>General audience</d:audience>" + tag)
                            for title, tag in zip(titles, tags)))
    assert books(opds.read_feed(data, PG + "also?id=1342")) == titles[2:]
    assert books(opds.read_feed(data, "https://personal.example/feed")) == titles


def test_specialist_audience_object_is_not_a_generic_label():
    meta = {"title": "教学研究", "typicalAgeRange": "6-9",
            "audience": {"@type": "EducationalAudience", "educationalRole": "teacher"}}
    feed = json.dumps({"metadata": {}, "publications": [{"metadata": meta}]}).encode()
    assert books(opds.read_feed(feed, PG)) == ["教学研究"]
    fields = ("<s:typicalAgeRange>6-9</s:typicalAgeRange><s:audience><s:EducationalAudience>"
              "<s:educationalRole>teacher</s:educationalRole></s:EducationalAudience></s:audience>")
    assert books(opds.read_feed(atom(entry("教学研究", fields)), PG)) == ["教学研究"]


@pytest.mark.parametrize("encoding", ["atom", "json"])
def test_audience_role_and_age_are_combined_per_edition(encoding):
    # Same title and age range across editions. Only the intended reader differs.
    fields = [
        (None, None), ("General", "learner"), (["Children"], None),
        ("General", "teacher"), ("Children", "teacher"), (["Children", "Researchers"], None),
    ]
    entries = []
    for i, (types, role) in enumerate(fields):
        title = f"水文测量版 {i}"
        if encoding == "json":
            audience = {"@type": "EducationalAudience"}
            if types:
                audience["audienceType"] = types
            if role:
                audience["educationalRole"] = role
            entries.append({"metadata": {"title": title, "audience": audience, "typicalAgeRange": "6-9"}})
        else:
            labels = types if isinstance(types, list) else [types] if types else []
            tags = "".join(f"<s:audienceType>{t}</s:audienceType>" for t in labels)
            if role:
                tags += f"<s:educationalRole>{role}</s:educationalRole>"
            entries.append(entry(title, f"<s:audience><s:EducationalAudience>{tags}</s:EducationalAudience>"
                                 "</s:audience><s:typicalAgeRange>6-9</s:typicalAgeRange>"))
    data = atom("".join(entries)) if encoding == "atom" else json.dumps({"metadata": {}, "publications": entries}).encode()
    assert books(opds.read_feed(data, PG + "search?page=2")) == [f"水文测量版 {i}" for i in (3, 4, 5)]
    assert len(books(opds.read_feed(data, "https://personal.example/feed"))) == len(entries)


@pytest.mark.parametrize("encoding", ["atom", "json"])
def test_people_audience_age_bounds_on_publication_versions(encoding):
    rows = [
        ("仅上限版", [(None, 9)], None),
        ("明确分龄版", [(3, 6.5)], None),
        ("教师手册版", [(3, 6.5)], "teacher"),
        ("公开讲座版", [(9, None)], None),
        ("两个读者群版", [(4, 7), (15, 19)], None),
        ("年龄倒置版", [(9, 6)], None),
        ("上限未知版", [(4, "unknown")], None),
        ("专业研究版", [(20, 80)], None),
    ]
    entries = []
    for title, bounds, role in rows:
        groups = []
        for lower, upper in bounds:
            fields = {name: value for name, value in (("suggestedMinAge", lower),
                      ("suggestedMaxAge", upper), ("educationalRole", role)) if value is not None}
            if encoding == "json":
                groups.append({"@type": "PeopleAudience", **fields})
            else:
                tags = "".join(f"<s:{name}>{value}</s:{name}>" for name, value in fields.items())
                groups.append(f"<s:PeopleAudience>{tags}</s:PeopleAudience>")
        if encoding == "json":
            audience = groups[0] if len(groups) == 1 else groups
            entries.append({"metadata": {"title": title, "audience": audience}})
        else:
            entries.append(entry(title, f"<s:audience>{''.join(groups)}</s:audience>"))
    data = atom("".join(entries)) if encoding == "atom" else json.dumps({"metadata": {}, "publications": entries}).encode()
    assert books(opds.read_feed(data, PG + "search?page=2")) == [r[0] for r in rows[2:]]
    assert books(opds.read_feed(data, "https://private.example/feed")) == [r[0] for r in rows]


# Public OPDS fields transcribed from the named publishers' catalog, 2026-11-30.
PG_BOOK = "https://www.gutenberg.org/ebooks/"
WL_SLUG = "tuwim-lokomotywa-i-inne-wiersze-dla-dzieci"
WL_ID = "https://wolnelektury.pl/katalog/lektura/" + WL_SLUG + "/"
WL_EPUB = "https://wolnelektury.pl/media/book/epub/" + WL_SLUG + ".epub"
WL_EINK = "https://eink.wolnelektury.pl"
WL_ZOSIA = "tuwim-zosia-samosia-i-inne-wiersze"
WL_EINK_CARD = f"{WL_EINK}/katalog/lektura/{WL_ZOSIA}/"
WL_EINK_EPUB = f"{WL_EINK}/media/book/epub/{WL_ZOSIA}.epub"
TX_BRISAS = TXT + "julia-de-asensi/brisas-de-primavera"
UNG_TOPIC = UNG + "kw.Picture%20books%20for%20children/"


def test_official_reading_list_index_and_mixed_shelves():
    children = (17, 18, 19, 20, 22, 200, 212, 213, 214, 215, 216, 217, 218, 222, 237, 294, 376)
    retained = (636, 640)
    links = [{"href": f"bookshelves?id={n}", "title": str(n)} for n in children + retained]
    data = json.dumps({"metadata": {}, "navigation": links, "facets": [{"links": links}]}).encode()
    feed = opds.read_feed(data, PG)
    assert [r["title"] for r in feed["sections"][0]["navigation"]] == ["636", "640"]
    assert [r["title"] for r in feed["facets"][0]["choices"]] == ["636", "640"]
    for n in children:
        data = json.dumps({"metadata": {}, "publications": [{"metadata": {"title": "test",
                           "subject": {"scheme": PG_SHELVES, "code": str(n)}}}]}).encode()
        assert books(opds.read_feed(data, PG + "search?author_id=7")) == []
        assert books(opds.read_feed(data, "https://mine.example/opds")) == ["test"]


def test_gutenberg_stable_editions_first_seen_in_search_detail_and_later_pages():
    def pub(number):
        return {"metadata": {"identifier": PG_BOOK + str(number), "title": str(number)}, "links": []}

    peter, electricity, water_birds = pub(14838), pub(22766), pub(17365)
    teacher, history, young_and_old = pub(25545), pub(24065), pub(31281)
    unknown = {"metadata": {"title": "The Tale of Peter Rabbit"}}
    data = json.dumps({"metadata": {}, "publications": [
        peter, electricity, water_birds, teacher, history, young_and_old, unknown]}).encode()
    expected = ["25545", "24065", "31281", "The Tale of Peter Rabbit"]
    assert books(opds.read_feed(data, PG + "search?query=rabbit&page=2")) == expected
    assert books(opds.read_feed(data, PG + "bookshelves?id=636&page=2")) == expected
    teacher["metadata"]["subject"] = [{"scheme": PG_SHELVES, "code": "20"},
        {"scheme": "https://www.gutenberg.org/ebooks/subject/", "code": "6310",
         "name": "Children's literature -- Study and teaching"}]
    for item, expected in [(peter, []), (teacher, ["25545"])]:
        url = PG + "publications?id=" + item["metadata"]["title"]
        assert books(opds.read_feed(json.dumps(item).encode(), url)) == expected
    data = json.dumps({"metadata": {}, "publications": [teacher, water_birds, unknown],
                       "links": [{"rel": "previous", "href": "?id=215&page=1"}]}).encode()
    feed = opds.read_feed(data, PG + "bookshelves?id=215&page=2")
    assert books(feed) == ["25545"]
    assert feed["pages"][0]["url"] == PG + "bookshelves?id=215&page=1"
    # A real historical research monograph on shelf 19 with no juvenile form.
    assert books(opds.read_feed(json.dumps({"metadata": {}, "publications": [pub(14400)]}).encode(),
                                PG + "bookshelves?id=19")) == ["14400"]


def test_textos_plural_tag_ids_and_navigation_on_sparse_search():
    editions = ["julia-de-asensi/brisas-de-primavera", "horacio-quiroga/cartas-de-un-cazador",
                "julia-de-asensi/cocos-y-hadas", "ramon-laval/cuentos-chilenos-de-nunca-acabar",
                "horacio-quiroga/cuentos-de-la-selva", "teodoro-baro/cuentos-del-hogar",
                "christoph-von-schmid/cuentos-nuevos", "romualdo-nogues/cuentos-para-gente-menuda",
                "pilar-pascual-de-sanjuan/noches-de-estio"]
    data = atom("".join(entry("other title", f"<id>{TXT}{slug}</id>") for slug in editions)
                + entry("tag", '<category scheme="https://www.textos.info/etiquetas" term="cuentos-infantiles"/>')
                + entry("Cuentos infantiles", "<id>" + TX_BRISAS + "-estudio</id>")
                + entry("label", '<category scheme="https://www.textos.info/etiquetas" '
                                 'term="cuentos-infant" label="Cuentos infantiles"/>')
                + entry("分类", '<link type="application/atom+xml" href="etiqueta.atom&amp;tag=cuentos-infantiles"/>'))
    for url in (TXT + "busqueda.atom&query=brisas", TXT + "autor.atom&id=1&page=2"):
        feed = opds.read_feed(data, url)
        assert books(feed) == ["Cuentos infantiles"]
        assert not feed["sections"][0]["navigation"]
    assert len(books(opds.read_feed(data, "https://mine.example/feed"))) == 12


@pytest.mark.parametrize("url", [WL + "author/julian-tuwim/", WL + "search/?q=Lokomotywa"])
def test_wolne_collection_has_same_atom_id_in_author_and_search(url):
    adult = WL_ID.replace(WL_SLUG, "tuwim-bal-w-operze")
    data = atom(entry("Translated title", "<id>" + WL_ID + "</id>")
                + entry("Lokomotywa i inne wiersze dla dzieci", "<id>" + adult + "</id>")
                + entry("Commentary", "<id>" + WL_ID + "?edition=commentary</id>")
                + entry("Zosia", "<id>" + WL_ID.replace(WL_SLUG, "tuwim-zosia-samosia-i-inne-wiersze") + "</id>"))
    assert books(opds.read_feed(data, url)) == ["Lokomotywa i inne wiersze dla dzieci", "Commentary"]
    assert len(books(opds.read_feed(data, WL + "user/private/"))) == 4


def test_wolne_eink_alias_is_scoped_to_reviewed_edition_paths():
    blocked = [WL_EINK_CARD, WL_EINK_CARD.rstrip("/"),
               WL_EINK_CARD.replace("/lektura/", "/./lektura/"),
               WL_EINK_CARD.replace(WL_ZOSIA, WL_SLUG), WL_EINK_EPUB]
    commentary_card = WL_EINK_CARD + "?edition=commentary"
    retained = [
        commentary_card, WL_EINK_CARD + "#research",
        WL_EINK_CARD.replace(WL_ZOSIA, "tuwim-bal-w-operze"),
        WL_EINK_CARD.replace("/katalog/", "/user/"),
        WL_EINK_CARD.replace(WL_EINK, "https://wolnelektury.pl.example"),
        WL_EINK_EPUB.replace(WL_EINK, WL_EINK + ":8443"),
        WL_EINK_EPUB.replace(".epub", "-notes.epub"),
        WL_EINK_EPUB.replace("/epub/", "/reader/"),
        WL_EINK_EPUB.replace("/book/", "/book%2F"),
    ]
    for url in blocked:
        assert opds.excluded_official_edition(url), url
    for url in retained:
        assert not opds.excluded_official_edition(url), url

    data = atom(entry("测绘甲版", f"<id>{WL_EINK_CARD}</id>")
                + entry("测绘乙版", f'<link rel="{opds.ACQUIRE}" type="application/epub+zip" href="{WL_EINK_EPUB}"/>')
                + entry("测绘评论", f"<id>{commentary_card}</id>"))
    assert books(opds.read_feed(data, WL + "search/")) == ["测绘评论"]
    assert books(opds.read_feed(data, WL_EINK + "/opds/user/shelf/")) == ["测绘甲版", "测绘乙版", "测绘评论"]


def test_unglue_first_and_last_page_ids_and_subject_subdivisions():
    data = atom(entry("first", "<id>\n https://unglue.it/api/id/work/632985/\n</id>")
                + entry("last", "<id>https://unglue.it/api/id/work/320040/</id>")
                + entry("same subject", '<category term="Picture books for children"/>')
                + entry("adult", '<category term="Picture books for children -- History and criticism"/>')
                + entry("study with both", '<category term="Picture books for children"/>'
                                          '<category term="Picture books for children -- Bibliography"/>')
                + entry("family", "<d:audience>Children</d:audience><d:audience>Adults</d:audience>"),
                '<link rel="previous" href="?order_by=newest&amp;page=5"/>')
    for url in (UNG_TOPIC + "?order_by=newest&page=6", UNG + "epub/gtbg/?page=1"):
        feed = opds.read_feed(data, url)
        assert books(feed) == ["adult", "study with both", "family"]
        assert feed["pages"][0]["url"].endswith("?order_by=newest&page=5")


def test_exact_acquisition_and_official_version_across_preset_records_only():
    data = atom(entry("foreign catalog id", "<id>" + TX_BRISAS + "</id>")
                + entry("exact file", f'<link href="{WL_EPUB}" type="application/epub+zip" rel="{opds.ACQUIRE}"/>')
                + entry("review", f'<link href="{WL_EPUB}" type="text/html" rel="related"/>'))
    assert books(opds.read_feed(data, UNG + "epub/")) == ["review"]
    assert len(books(opds.read_feed(data, "https://private.example/library"))) == 3


def test_old_import_requests_reject_exact_official_files_before_fetch_or_write(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from io import BytesIO
    from flask import Flask
    from server import opds_api
    from test_epub_import import illustrated_epub

    app = Flask(__name__)
    app.register_blueprint(opds_api.bp)
    client = app.test_client()
    monkeypatch.setattr(opds_api.novel_api, "BOOKS_DIR", str(tmp_path))
    requested = []

    @contextmanager
    def fetch(url, limit, seconds):
        requested.append(url)
        if url.endswith(".epub"):
            yield url, "application/epub+zip", BytesIO(illustrated_epub())
        else:
            yield url, "text/plain", BytesIO("第一章\n正文章节。".encode())

    monkeypatch.setattr(opds, "resource", fetch)
    pg = "https://www.gutenberg.org/cache/epub/14838/pg14838-images-3.epub"
    ung = "https://unglue.it/download_ebook/433500/?feed=opds"
    for url in (WL_EPUB, WL_EPUB.replace("https:", "http:"), WL_EPUB + "?download=1#top",
                WL_EPUB.replace("wolnelektury.pl", "WOLNELEKTURY.PL:443"), TX_BRISAS + "/epub", pg, ung):
        response = client.post("/api/opds/import", json={"url": url, "format": "txt", "title": "旧页面另起标题"})
        assert response.status_code == 400 and "官方版本" in response.json["error"]
    assert not requested and not list(tmp_path.iterdir())
    for url in (WL_EINK_EPUB.replace(WL_ZOSIA, "survey-notes"),
                WL_EINK_EPUB.replace(WL_EINK, "https://catalog.example"),
                WL_EPUB.replace("wolnelektury.pl", "mine.example"),
                WL_EPUB.replace("/media/book/", "/private/book/"),
                WL_EPUB.replace(".epub", "-commentary.epub"),
                WL_EPUB.replace(WL_SLUG, "tuwim-bal-w-operze"),
                pg.replace("14838", "25545"), ung.replace("433500", "632985"),
                TX_BRISAS + "-estudio/epub"):
        fmt = "epub" if url.endswith(".epub") else "txt"
        response = client.post("/api/opds/import", json={"url": url, "format": fmt, "title": str(len(requested))})
        assert response.status_code in (200, 201), response.json
        assert requested[-1] == url


def test_redirect_to_known_acquisition_is_rejected_before_target_get(monkeypatch):
    from requests import Response

    fetched = []
    origin = "https://mine.example/book"
    monkeypatch.setattr(opds, "url_is_public_resolved", lambda url: (True, ""))
    monkeypatch.setattr(opds, "pin_curl_session", lambda session, url: None)
    monkeypatch.setattr(opds, "proxy_dict", lambda: {})

    def redirect(session, url, **kwargs):
        fetched.append(url)
        response = Response()
        response.status_code = 302
        response.headers["Location"] = WL_EPUB
        response._content_consumed = True
        return response

    monkeypatch.setattr(opds.requests.Session, "get", redirect)
    with pytest.raises(ValueError, match="官方版本"):
        with opds.resource(origin, 1024, 5):
            pytest.fail("redirect target should never be downloaded")
    assert fetched == [origin]


def test_detail_title_and_sample_link_do_not_disclose_or_misclassify():
    detail = {"metadata": {"identifier": PG_BOOK + "14838", "title": "The Tale of Peter Rabbit"}, "links": []}
    parsed = opds.read_feed(json.dumps(detail).encode(), PG + "publications?id=14838")
    assert "The Tale of Peter Rabbit" not in json.dumps(parsed)
    data = atom(entry("评论", f'<link href="{WL_EPUB}" type="application/epub+zip" rel="{opds.ACQUIRE}/sample"/>'))
    assert books(opds.read_feed(data, UNG + "epub/")) == ["评论"]


def test_gutenberg_also_downloaded_uses_edition_evidence_on_each_page(monkeypatch):
    monkeypatch.setattr(opds.catalog_data, "PG_EDITIONS", {900000001})
    url = PG + "also?id=1342"
    feed = json.dumps({
        "metadata": {}, "links": [{"rel": "next", "href": "?id=1342&page=2"}],
        "publications": [
            {"metadata": {"title": "同名版本", "author": author, "identifier": PG_BOOK + str(n)}}
            for n, author in [(900000001, "甲"), (900000002, "乙")]
        ],
    }).encode()
    first = opds.read_feed(feed, url)
    second = opds.read_feed(feed, first["pages"][0]["url"])
    for page in (first, second):
        retained, = page["sections"][0]["books"]
        assert (retained["title"], retained["author"]) == ("同名版本", "乙")
    assert len(books(opds.read_feed(feed, "https://mine.example/opds/also?id=1342"))) == 2


def test_gutenberg_file_aliases_rejected_before_download(tmp_path, monkeypatch):
    from flask import Flask
    from server import opds_api

    app = Flask(__name__)
    app.register_blueprint(opds_api.bp)
    client = app.test_client()
    monkeypatch.setattr(opds.catalog_data, "PG_EDITIONS", {900000001})
    monkeypatch.setattr(opds_api.novel_api, "BOOKS_DIR", str(tmp_path))
    monkeypatch.setattr(opds, "resource", lambda *args: pytest.fail("attempted download"))
    host = "https://www.gutenberg.org"
    n = "900000001"
    for path, fmt in [
        (f"/ebooks/{n}.epub3.images", "epub"), (f"/ebooks/{n}.epub.images", "epub"),
        (f"/ebooks/{n}.epub.noimages", "epub"), (f"/ebooks/{n}.txt.utf-8", "txt"),
        (f"/files/{n}/{n}-0.txt", "txt"), (f"/cache/epub/{n}/pg{n}-images.epub", "epub"),
        (f"/cache/epub/{n}/pg{n}.epub", "epub"), (f"/cache/epub/{n}/pg{n}.txt", "txt"),
    ]:
        url = host + path
        response = client.post("/api/opds/import", json={"url": url, "format": fmt, "title": "测试版本"})
        assert response.status_code == 400 and "官方版本" in response.json["error"]
        opds.require_available_acquisition(url.replace(n, "900000002"))
        opds.require_available_acquisition("https://mine.example" + path)
    mirror = f"https://gutenberg.pglaf.org/cache/epub/{n}/pg{n}.txt"
    with pytest.raises(ValueError, match="官方版本"):
        opds.require_available_acquisition(mirror)
    for path in (f"/files/{n}/900000002-0.txt", f"/cache/epub/{n}/pg900000002.txt",
                 f"/files/{n}/{n}-commentary.txt", f"/ebooks/{n}.rdf"):
        opds.require_available_acquisition(host + path)
    assert not list(tmp_path.iterdir())


def test_saved_acquisition_with_dot_segments_is_checked_before_fetch(tmp_path, monkeypatch):
    from flask import Flask
    from server import opds_api
    from engine.source_mgr import withdrawn_novel_edition

    app = Flask(__name__)
    app.register_blueprint(opds_api.bp)
    monkeypatch.setattr(opds_api.novel_api, "BOOKS_DIR", str(tmp_path))
    monkeypatch.setattr(opds.catalog_data, "PG_EDITIONS", {900000001})
    monkeypatch.setattr(opds, "resource", lambda *args: pytest.fail("unexpected file request"))
    base = "https://www.gutenberg.org/cache/epub/900000001/"
    for path in ("./pg900000001.txt", "back/../pg900000001.txt"):
        url = base + path
        assert opds.requests.Request("GET", url).prepare().url == base + "pg900000001.txt"
        reply = app.test_client().post("/api/opds/import", json={"url": url, "format": "txt"})
        assert reply.status_code == 400 and "官方版本" in reply.json["error"]
        assert withdrawn_novel_edition("archive", url)
    for path in ("./pg900000002.txt", "./field-notes.txt", "back%2F../pg900000001.txt"):
        opds.require_available_acquisition(base + path)
    assert not list(tmp_path.iterdir())


# Only catalog identifiers and HTTP header values. No publication payload fixtures.
MIRROR_TXT = "https://gutenberg.pglaf.org/1/4/8/3/14838/14838-0.txt"
RELEASE_EPUB = "https://github.com/GITenberg/Mammy-s-baby_72695/releases/download/0.1.0/book.epub"
ASSET_EPUB = ("https://release-assets.githubusercontent.com/github-production-release-asset/"
              "756893893/1eb22cdb-9ca6-41a3-9510-77208118c4ef")
SIBLING_EPUB = "https://github.com/GITenberg/De-Hazen-en-de-Kabouters_51416/releases/download/0.1.0/book.epub"


@pytest.mark.parametrize("hops", [0, 2], ids=["old-direct-link", "redirect-chain"])
@pytest.mark.parametrize(("target", "fmt"), [(WL_EINK_EPUB, "epub"),
                                             (WL_EINK_EPUB.replace("/book/", "/%62ook/./")
                                              + "?download=1#top", "epub"),
                                             (MIRROR_TXT, "txt"), (RELEASE_EPUB, "epub"),
                                             (ASSET_EPUB + "?download=1", "epub"), (SIBLING_EPUB, "epub")])
def test_official_format_alias_stops_before_body_or_library_write(target, fmt, hops, monkeypatch, tmp_path):
    from flask import Flask
    from requests import Response
    from server import opds_api

    app = Flask(__name__)
    app.register_blueprint(opds_api.bp)
    monkeypatch.setattr(opds_api.novel_api, "BOOKS_DIR", str(tmp_path))
    monkeypatch.setattr(opds, "url_is_public_resolved", lambda url: (True, ""))
    monkeypatch.setattr(opds, "pin_curl_session", lambda session, url: None)
    monkeypatch.setattr(opds, "proxy_dict", lambda: {})
    redirects = ["https://catalog.example/archive", "https://catalog.example/format"][:hops]
    chain = [*redirects, target]
    gets = []

    def headers_only(session, url, **kwargs):
        gets.append(url)
        response = Response()
        response._content_consumed = True
        if url in redirects:
            response.status_code = 302
            response.headers["Location"] = chain[chain.index(url) + 1]
        else:
            response.status_code = 410  # No payload even if the guard regresses.
        return response

    monkeypatch.setattr(opds.requests.Session, "get", headers_only)
    reply = app.test_client().post("/api/opds/import", json={"url": chain[0], "format": fmt, "title": "旧目录记录"})
    assert reply.status_code == 400 and "官方版本" in reply.json["error"], (gets, reply.json)
    assert gets == redirects
    assert not list(tmp_path.iterdir())


def test_official_file_aliases_keep_other_editions_and_private_feeds(monkeypatch):
    retained = [
        "https://gutenberg.pglaf.org/2/5/5/4/25545/25545-0.txt",
        MIRROR_TXT.replace("/1/4/8/3/", "/1/4/8/4/"), MIRROR_TXT.replace("14838-0.txt", "LICENSE.txt"),
        MIRROR_TXT.replace("14838-0.txt", "14839-0.txt"), MIRROR_TXT.replace("gutenberg.pglaf.org", "mine.example"),
        RELEASE_EPUB.replace("0.1.0", "0.2.0"), RELEASE_EPUB.replace("/GITenberg/", "/other/"),
        RELEASE_EPUB.replace("book.epub", "study.epub"), ASSET_EPUB.replace("756893893", "756893894"),
        ASSET_EPUB.replace("1eb22cdb", "2eb22cdb"), ASSET_EPUB.replace("release-assets.githubusercontent.com", "mine.example"),
    ]
    def record(url):
        return {"metadata": {"title": "同名资料"}, "links": [
            {"rel": opds.ACQUIRE, "type": "text/plain" if url.endswith(".txt") else "application/epub+zip", "href": url}]}

    urls = [MIRROR_TXT, RELEASE_EPUB, ASSET_EPUB, *retained]
    data = json.dumps({"metadata": {}, "publications": [record(url) for url in urls]}).encode()
    for feed, expected in [(PG + "search", retained), ("https://mine.example/opds", urls)]:
        rows = opds.read_feed(data, feed)["sections"][0]["books"]
        assert [book["files"][0]["url"] for book in rows] == expected
    for url in retained:
        opds.require_available_acquisition(url)
    # Removing the upstream file from the reviewed set also releases its aliases.
    monkeypatch.setattr(opds.catalog_data, "UNGLUE_FILE_PATHS", set())
    for url in (RELEASE_EPUB, ASSET_EPUB, SIBLING_EPUB):
        opds.require_available_acquisition(url)


def test_private_manual_remains_readable_after_online_edition_is_excluded(tmp_path, monkeypatch):
    from contextlib import contextmanager
    from io import BytesIO

    import app
    from server import novel_api, state

    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path))
    edition = "900000001"
    url = f"https://gutenberg.pglaf.org/9/0/0/0/0/0/0/0/{edition}/{edition}-0.txt"
    raw = "第一章 水准校正\n测站使用同一水准基点复测。".encode()
    requested = []

    @contextmanager
    def fixture_file(address, limit, seconds):
        requested.append(address)
        yield address, "text/plain", BytesIO(raw)

    monkeypatch.setattr(opds, "resource", fixture_file)
    client = app.app.test_client()
    payload = {"url": url, "format": "txt", "title": "测绘手册"}
    response = client.post("/api/opds/import", json=payload)
    assert response.status_code == 201, response.json
    key = response.json["key"]

    # Model an upgrade of the online audience snapshot after a private import.
    monkeypatch.setattr(opds.catalog_data, "PG_EDITIONS", {int(edition)})
    response = client.post("/api/opds/import", json=payload)
    assert response.status_code == 400 and "官方版本" in response.json["error"]
    assert requested == [url]
    assert client.get(f"/api/books/{key}/chapter/1").json["content"].endswith("测站使用同一水准基点复测。")
    assert (tmp_path / key / "original.txt").read_bytes() == raw


@pytest.mark.parametrize("encoding", ["json", "atom"])
def test_reviewed_edition_wins_over_generic_audience_in_public_results(encoding):
    # Synthetic metadata only. The comparator is a different edition of the same title.
    official = PG_BOOK + "14838"
    acquisition = official + ".txt.utf-8"
    title = "同名作品与出版评论"
    if encoding == "json":
        def publication(identifier, files):
            return {"metadata": {"identifier": identifier, "title": title, "audience": "General"},
                    "links": [{"rel": opds.ACQUIRE, "href": url, "type": "text/plain"} for url in files]}
        data = json.dumps({"metadata": {}, "publications": [
            publication(official, []), publication("", [acquisition]), publication(official + "#commentary", [])]}).encode()
    else:
        def publication(identifier, files):
            return entry(title, "<d:audience>General</d:audience><id>" + identifier + "</id>" + "".join(
                f'<link rel="{opds.ACQUIRE}" type="text/plain" href="{url}"/>' for url in files))
        data = atom(publication(official, []) + publication("", [acquisition]) + publication(official + "#commentary", []))
    assert books(opds.read_feed(data, PG + "also?id=1342")) == [title]
    assert books(opds.read_feed(data, "https://personal.example/feed")) == [title] * 3


# Metadata only, from /opds/also?id=22582 and /opds/search/?q=Kotek.
PG_ANIMALS_EPUB = "https://www.gutenberg.org/cache/epub/63692/pg63692-images-3.epub"
WL_KOTEK = "https://wolnelektury.pl/katalog/lektura/tuwim-kotek/"
WL_KOTEK_EPUB = "http://wolnelektury.pl/media/book/epub/tuwim-kotek.epub"


def test_sparse_gutenberg_recommendation_outside_child_shelves():
    def pub(number, href):
        return {"metadata": {"identifier": PG_BOOK + number, "title": "Familiar Animals"},
                "links": [{"rel": opds.ACQUIRE + "/open-access", "type": "application/epub+zip", "href": href}]}

    private_file = "https://catalog.example/survey.epub"
    data = json.dumps({"metadata": {}, "publications": [
        pub("63692", PG_ANIMALS_EPUB), pub("25545", private_file)],
        "navigation": [{"href": "subjects?id=3605"}, {"href": "bookshelves?id=636"}]}).encode()
    section, = opds.read_feed(data, PG + "also?id=22582")["sections"]
    assert [b["files"][0]["url"] for b in section["books"]] == [private_file]
    assert [n["url"] for n in section["navigation"]] == [PG + "bookshelves?id=636"]
    assert len(books(opds.read_feed(data, "https://personal.example/feed"))) == 2


def test_reviewed_primary_primer_on_sparse_public_lists():
    title = "Tower's Little Primer, for the youngest class in primary school"
    primer = {"metadata": {"identifier": PG_BOOK + "40415", "title": title}}
    general = {"metadata": {"identifier": PG_BOOK + "1342", "title": "Pride and Prejudice"}}
    # A separate record with an identical title and no reviewed edition ID.
    other = {"metadata": {"title": title}}
    data = json.dumps({"metadata": {}, "publications": [primer, general, other]}).encode()
    for url in (PG + "also?id=14642", PG + "search?query=Tower%27s+Little+Primer"):
        assert books(opds.read_feed(data, url)) == ["Pride and Prejudice", title]
    assert books(opds.read_feed(data, "https://personal.example/feed")) == [title, "Pride and Prejudice", title]


@pytest.mark.parametrize("fmt", ["atom", "json"])
def test_subject_subdivisions_preserve_critical_teaching_and_mixed_editions(fmt):
    rows = [
        ("US edition", ["Picture books for children -- United States"], ""),
        ("Historical edition", ["Harbors -- History -- 19th century -- Juvenile literature"], ""),
        ("Research edition", ["Picture books for children -- United States -- History and criticism"], ""),
        ("Teaching edition", ["Children's stories", "Harbors -- Study and teaching (Higher)"], ""),
        ("Adult edition", ["Picture books for children -- United States"], "Adults"),
        ("Mixed edition", ["Children's stories", "Young adult fiction -- Great Britain"], ""),
        ("Adaptation", ["Picture books for children -- Adaptations"], ""),
        ("Critical essay", ["Children's stories -- In literature"], ""),
        ("Translation", ["Children's stories -- Translations into French"], ""),
        ("Unclassified edition", ["United States -- History"], ""),
    ]
    scheme = "https://www.gutenberg.org/ebooks/subject/"
    if fmt == "json":
        doc = json.dumps({"metadata": {}, "publications": [{"metadata": {"title": title, "audience": audience,
            "subject": [{"scheme": scheme, "name": heading} for heading in headings]}}
            for title, headings, audience in rows]}).encode()
    else:
        doc = atom("".join(entry(title, "".join(f'<category scheme="{scheme}" label="{h}"/>' for h in headings)
                                 + f"<d:audience>{audience}</d:audience>") for title, headings, audience in rows))
    assert books(opds.read_feed(doc, PG + "search")) == [row[0] for row in rows[2:]]


@pytest.mark.parametrize("number", [23594, 51180, 54050])
def test_reviewed_gutenberg_search_and_saved_acquisition_are_blocked_before_fetch(number, monkeypatch):
    from flask import Flask
    from server import opds_api

    url = f"https://www.gutenberg.org/cache/epub/{number}/pg{number}-images-3.epub"
    # Search omits subjects. Another publication may use the same title.
    same_title = {"title": "Museum catalog"}
    data = json.dumps({"metadata": {}, "publications": [
        {"metadata": dict(same_title, identifier=PG_BOOK + str(number))},
        {"metadata": same_title, "links": [{"rel": opds.ACQUIRE, "href": url, "type": "application/epub+zip"}]},
        {"metadata": same_title}]}).encode()
    assert books(opds.read_feed(data, PG + "search")) == ["Museum catalog"]
    assert opds.excluded_official_edition(PG_BOOK + str(number))
    assert not opds.excluded_official_edition(url.replace("www.gutenberg.org", "archive.example"))
    monkeypatch.setattr(opds, "resource", lambda *args: pytest.fail("unexpected acquisition"))
    app = Flask(__name__)
    app.register_blueprint(opds_api.bp)
    response = app.test_client().post("/api/opds/import", json={"url": url, "format": "epub"})
    assert response.status_code == 400 and "官方版本" in response.json["error"]


@pytest.mark.parametrize("number", [18131, 35749, 60780])
def test_master_subject_scan_retains_editions_explicitly_for_children_and_adults(number):
    assert number in opds.catalog_data.PG_RETAIN
    assert not opds.excluded_official_edition(PG_BOOK + str(number))
    doc = {"links": [], "metadata": {"title": "Mixed readership", "identifier": PG_BOOK + str(number),
                         "subject": {"scheme": "http://purl.org/dc/terms/LCSH", "name": "Animals -- Juvenile fiction"}}}
    assert books(opds.read_feed(json.dumps(doc).encode(), PG + f"publications?id={number}")) == ["Mixed readership"]


def test_sparse_youth_undetermined_edition_stays_available():
    number = 26532  # The master record's only subject is Football -- Juvenile fiction.
    url = f"https://www.gutenberg.org/cache/epub/{number}/pg{number}-images-3.epub"
    record = {"metadata": {"title": "Over the Line", "identifier": PG_BOOK + str(number)},
              "links": [{"rel": opds.ACQUIRE, "type": "application/epub+zip", "href": url}]}
    doc = json.dumps({"metadata": {}, "publications": [record]}).encode()
    visible, = opds.read_feed(doc, PG + "search")["sections"][0]["books"]
    assert visible["files"][0]["url"] == url
    assert not opds.excluded_official_edition(PG_BOOK + str(number))
    opds.require_available_acquisition(url)


def test_gutenberg_snapshot_requires_edition_evidence_and_preserves_research(monkeypatch):
    import gzip
    from tools import check_opds_audience_snapshot as snapshot

    rows = ("Text#,Subjects,Bookshelves,LoCC,Title\n"
            "100,Picture books for children,,,\n"
            "101,Picture books for children -- History and criticism,,,\n"
            "102,Picture books for children; Illustration -- Study and teaching,,,\n"
            "103,Children,Category: Children & Young Adult Reading,PZ,\n"
            "104,Readers (Primary),,,Unreviewed edition\n"
            "105,Readers (Primary); Children's poetry,,,Introductory reader\n"
            "106,Readers (Primary); Children's poetry; Poetry -- Study and teaching,,,Teacher edition\n"
            "107,Children's plays,,,Theatre anthology\n"
            "108,Picture books for children -- United States -- 19th century,,,Port survey\n"
            "109,Harbors -- History -- Juvenile literature,,,Port survey\n"
            "110,Children's stories; Maritime history -- Bibliography,,,Work index\n"
            "111,Children's stories -- Authorship,,,Editorial handbook\n"
            "112,Children's stories; Young adult fiction -- United States,,,Mixed edition\n"
            "113,Children's stories,,,Port survey\n"
            "114,Christmas plays,,,Professional theatre archive\n"
            "115,Picture books for children -- Adaptations,,,Adult adaptation\n"
            "116,Children's stories; Literature -- Adaptations,,,Another edition\n"
            "117,Picture books for children -- In literature,,,Critical essay\n"
            "118,Readers (Primary); Bridges -- Juvenile literature,,,Primary engineering reader\n"
            "26532,Football -- Juvenile fiction,Category: Children & Young Adult Reading,PZ,Over the Line\n"
            "51180,Christmas plays,,,Santa Claus Gets His Wish: A Christmas Play in One Act For Young Children\n"
            '40415,Readers (Primary),,,"Tower\'s Little Primer, for the youngest class in primary school"\n')
    class Catalog:
        def read(self, filename, url):
            assert filename == "pg_catalog.csv.gz"
            return gzip.compress(rows.encode())

    monkeypatch.setattr(snapshot, "SHELVES", {})
    child, retained, _ = snapshot.gutenberg(Catalog())
    assert child == {100, 105, 108, 113, 118, 40415, 51180}
    assert retained == {102, 106, 110, 112}
    valid = rows
    rows = valid.replace("For Young Children", "For Theatre Historians")
    with pytest.raises(ValueError, match="51180"):
        snapshot.gutenberg(Catalog())
    rows = valid.replace("40415,Readers (Primary)", "40415,Education")
    with pytest.raises(ValueError, match="40415"):
        snapshot.gutenberg(Catalog())


def test_wolne_separately_published_parts_from_both_reviewed_collections():
    def part(slug, identifier):
        return entry("Kotek", f'<id>{identifier}</id><link rel="{opds.ACQUIRE}" '
                     f'type="application/epub+zip" href="http://wolnelektury.pl/media/book/epub/{slug}.epub"/>')

    data = atom(part("tuwim-kotek", WL_KOTEK)
                + part("tuwim-pstryk", WL_KOTEK.replace("tuwim-kotek", "tuwim-pstryk"))
                + part("keff-o-kotek", WL_KOTEK.replace("tuwim-kotek", "keff-o-kotek")))
    book, = opds.read_feed(data, WL + "search/?q=Kotek")["sections"][0]["books"]
    assert book["files"][0]["url"].endswith("/keff-o-kotek.epub")
    assert len(books(opds.read_feed(data, WL + "user/private/"))) == 3


def test_stale_picture_book_and_individual_poem_import_stop_before_network(monkeypatch, tmp_path):
    import app
    from server import novel_api, state

    for module in (novel_api, state):
        monkeypatch.setattr(module, "BOOKS_DIR", str(tmp_path))
    monkeypatch.setattr(opds, "resource", lambda *args: pytest.fail("unexpected network read"))
    client = app.app.test_client()
    for url, fmt in [(PG_ANIMALS_EPUB, "epub"), (PG_BOOK + "63692.txt.utf-8", "txt"),
                     (WL_KOTEK_EPUB, "epub"), (WL_EINK + "/media/book/txt/tuwim-kotek.txt", "txt")]:
        r = client.post("/api/opds/import", json={"url": url, "format": fmt, "title": "Kotek"})
        assert r.status_code == 400 and "官方版本" in r.json["error"]
    assert not list(tmp_path.iterdir())
    raw = "第一章 水准复测\n测站以基准点为起点，复核水尺的零位。".encode()
    local = client.post("/api/books/import?filename=Kotek.txt", data=raw)
    assert local.status_code == 201
    assert (tmp_path / local.json["key"] / "original.txt").read_bytes() == raw
