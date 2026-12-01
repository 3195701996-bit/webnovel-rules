"""Reconcile public catalog metadata without downloading books or opening a library.

Use --cache DIR --fetch to collect public inputs in a new directory. Re-run with
--cache DIR to verify the same inputs offline. --write --date YYYY-MM-DD replaces
the data module after a curator reviews the differences. The cache's manifest.json
records every source URL and the SHA-256 of its original response.
"""
import argparse
import csv
from datetime import date
import gzip
import hashlib
from html import unescape
import io
import json
from pathlib import Path
import re
import sys
import textwrap
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))  # Also support running this stdlib-only tool by filename.
from engine.opds_subjects import derivative_subject, explicit_children_form, retained_subject

OUTPUT = ROOT / "engine" / "opds_audience_data.py"
PG = "https://opds-test.pglaf.org/opds/"
BULK = "https://gutenberg.pglaf.org/cache/epub/feeds/pg_catalog.csv.gz"
TX = "https://www.textos.info/"
UNG = "https://unglue.it/"
WL = "https://wolnelektury.pl/"
ATOM = "{http://www.w3.org/2005/Atom}"
# Reviewed against https://www.gutenberg.org/ebooks/bookshelf/ in full.
# Shelf 636, PZ alone, Christmas, School Stories and youth/mixed-age lists
# do not establish an exclusively children's readership.
SHELVES = {
    17: "Children's Book Series", 18: "Children's Fiction", 19: "Children's History",
    20: "Children's Literature", 22: "Children's Picture Books", 200: "Barnavännen",
    212: "Child's Own Book of Great Musicians", 213: "Children's Anthologies",
    214: "Children's Biography", 215: "Children's Instructional Books",
    216: "Children's Myths, Fairy Tales, etc.", 217: "Children's Religion",
    218: "Children's Verse", 222: "Dew Drops", 237: "Little Folks", 294: "The Nursery",
    376: "German - Kinderbuch",
}
TEXTOS_TAGS = ("cuento-infantil", "cuentos-infantiles", "novela-infantil")
# Each official /katalog/lektura/{slug}/ publisher record specifies grades I–III.
POLISH = ("tuwim-lokomotywa-i-inne-wiersze-dla-dzieci", "tuwim-zosia-samosia-i-inne-wiersze")
# Reviewed mixed, older-reader and adult editions. The master catalog also
# contains works outside the dedicated shelves with explicitly mixed subtitles.
MIXED_OR_ADULT = {
    10726, 17268, 20557, 24656, 25545,  # teacher training, teachers' manuals or parents
    3410, 10335, 15577, 24065,  # criticism, child rearing and reading history
    5835, 18909, 19469, 21266, 31281,  # home/teacher collections or explicit mixed audience
    9542, 15825, 17160, 19923, 22425, 22795, 22917, 23395, 24598, 24884,  # secondary or mixed grades
    18131, 60780,  # Publisher subtitles specify "Old and Young".
    35749,  # "A True-to-Nature Story for Children and Their Elders".
}
# These publisher subtitles explicitly name the intended readers. Neither the
# general school-reader subject nor the seasonal subject is sufficient on its own.
REVIEWED_SUBTITLES = {
    40415: ("Tower's Little Primer, for the youngest class in primary school", "Readers (Primary)"),
    51180: ("Santa Claus Gets His Wish: A Christmas Play in One Act For Young Children", "Christmas plays"),
}


class Sources:
    def __init__(self, directory, fetch):
        self.directory = directory
        self.fetch = fetch
        self.records = {}
        self.manifest = directory / "manifest.json"
        self.previous = json.loads(self.manifest.read_text()) if self.manifest.exists() else {}

    def read(self, filename, url):
        path = self.directory / filename
        if not path.exists():
            if not self.fetch:
                raise ValueError(f"Missing {filename}. Collect the public inputs with --fetch.")
            with urlopen(url, timeout=120) as response:
                raw = response.read()
            tmp = path.with_suffix(".part")
            tmp.write_bytes(raw)
            tmp.replace(path)
        raw = path.read_bytes()
        item = {"url": url, "sha256": hashlib.sha256(raw).hexdigest()}
        if filename in self.previous and self.previous[filename] != item:
            raise ValueError(f"Cached input differs from manifest: {filename}")
        self.records[filename] = item
        return raw

    def pages(self, key, start, atom=False):
        url = start
        seen = set()
        count = 0
        total = None
        while url:
            parts, initial = urlsplit(url), urlsplit(start)
            same_category = parts[:3] == initial[:3] and parse_qs(parts.query).get("id") == parse_qs(initial.query).get("id")
            if start.startswith(TX):
                same_category = url == start or re.fullmatch(re.escape(start) + r"&page=[0-9]+", url)
            if url in seen or not same_category:
                raise ValueError(f"Unexpected pagination for {key}: {url}")
            seen.add(url)
            raw = self.read(f"shelf-{key}-{len(seen)}", url)
            if atom:
                root = ET.fromstring(raw)
                links = [node.attrib for node in root.findall(ATOM + "link")]
                entries = root.findall(ATOM + "entry")
            else:
                root = json.loads(raw)
                links = root["links"]
                entries = root["publications"]
                if total is None:
                    total = root["metadata"]["numberOfItems"]
                assert total == root["metadata"]["numberOfItems"]
                assert root["metadata"]["currentPage"] == len(seen)
            count += len(entries)
            yield from entries
            url = next((link["href"] for link in links if link.get("rel") == "next"), None)
        if total is not None and count != total:
            raise ValueError(f"Incomplete shelf {key}: {count} of {total}")
        print(f"{key}: {len(seen)} page(s), {count} entries")


def has_child_readership(subjects):
    headings = {value.casefold() for value in subjects.split("; ")}
    if any(derivative_subject(heading) for heading in headings):
        return False
    if any(explicit_children_form(heading) for heading in headings):
        return True
    if "readers (primary)" not in headings:
        return False
    # A primary-school reader corroborated by a children's literary form.
    # The later retain checks still protect research, pedagogy and mixed editions.
    for heading in headings:
        form = heading.rsplit(" -- ", 1)[-1].split(", ", 1)[0]
        if form in {"children's stories", "children's plays", "children's poetry",
                    "illustrated children's books", "juvenile literature", "juvenile fiction"}:
            return True
    return False


def gutenberg(sources):
    raw = gzip.decompress(sources.read("pg_catalog.csv.gz", BULK)).decode("utf-8-sig")
    catalog = {int(row["Text#"]): row for row in csv.DictReader(io.StringIO(raw))}
    members = set()
    dedicated_series = set()
    child = set()
    retain = set()
    for shelf, name in SHELVES.items():
        url = PG + f"bookshelves?id={shelf}&limit=100&page=1"
        seen = set()
        for pub in sources.pages(str(shelf), url):
            number = int(re.fullmatch(r"https://www\.gutenberg\.org/ebooks/([0-9]+)", pub["metadata"]["identifier"])[1])
            assert number not in seen, (shelf, number, "duplicate across pages")
            seen.add(number)
            row = catalog[number]
            shelves = row["Bookshelves"].split("; ")
            csv_name = "DE Kinderbuch" if shelf == 376 else name
            assert csv_name in shelves, (number, csv_name, shelves)
            file = f"https://www.gutenberg.org/cache/epub/{number}/pg{number}-images-3.epub"
            assert any(l["href"] == file and "acquisition" in l["rel"] for l in pub["links"]), number
        members.update(seen)
        if shelf in (200, 212, 222, 237, 294):
            dedicated_series.update(seen)
    # Search and recommendation cards may omit subjects. Resolve the explicit
    # literary forms against the entire master CSV, independently of shelf membership.
    edition_evidence = {n for n, row in catalog.items()
                        if has_child_readership(row["Subjects"])}
    for number, (title, subject) in REVIEWED_SUBTITLES.items():
        row = catalog.get(number)
        if not row or row["Title"] != title or subject not in row["Subjects"].split("; "):
            raise ValueError(f"Review the publisher's title and subject for PG {number}")
        edition_evidence.add(number)
    for number in members | edition_evidence | (catalog.keys() & MIXED_OR_ADULT):
        row = catalog[number]
        headings = row["Subjects"].split("; ")
        forms = {heading.casefold().rsplit(" -- ", 1)[-1] for heading in headings}
        if number in MIXED_OR_ADULT or any(retained_subject(h) for h in headings):
            retain.add(number)
        elif (number in edition_evidence or number in dedicated_series
              or "Category: Children & Young Adult Reading" in row["Bookshelves"].split("; ")
              or "PZ" in row["LoCC"].split("; ")
              or forms & {"juvenile fiction", "juvenile literature", "juvenile poetry", "juvenile drama",
                          "handicraft for boys"}
              or any(form.split(", ", 1)[0] in {"children's stories", "children's periodicals", "children's poetry",
                                                  "children's songs"} for form in forms)):
            child.add(number)
    return child, retain, members - child - retain


def atom_acquisitions(entry):
    return [link.get("href") for link in entry.findall(ATOM + "link") if
            link.get("rel") in ("http://opds-spec.org/acquisition", "http://opds-spec.org/acquisition/open-access")]


def textos(sources):
    books = set()
    for tag in TEXTOS_TAGS:
        for entry in sources.pages(tag, TX + "etiqueta.atom&tag=" + tag, atom=True):
            url = entry.findtext(ATOM + "id").strip()
            assert url.startswith(TX) and re.fullmatch(r"/[\w-]+/[\w-]+", urlsplit(url).path), url
            assert {url + "/" + ext for ext in ("epub", "mobi", "pdf")} == set(atom_acquisitions(entry)), url
            books.add(urlsplit(url).path)
    return books


def unglue(sources):
    works, files = set(), set()
    url = UNG + "api/opds/kw.Picture%20books%20for%20children/?order_by=newest&page=0"
    for entry in sources.pages("ung", url, atom=True):
        subjects = {c.get("term") for c in entry.findall(ATOM + "category")}
        assert "Picture books for children" in subjects
        if any(s.lower().endswith((" -- history and criticism", " -- bibliography", " -- study and teaching"))
               for s in subjects):
            continue
        work = entry.findtext(ATOM + "id").strip()
        works.add(int(re.fullmatch(re.escape(UNG) + r"api/id/work/(\d+)/", work)[1]))
        for file in atom_acquisitions(entry):
            files.add(int(re.fullmatch(re.escape(UNG) + r"download_ebook/(\d+)/\?feed=opds", file)[1]))
    return works, files


def wolne(sources):
    books, files = set(), set()

    def edition(slug):
        assert re.fullmatch(r"[a-z0-9-]+", slug)
        url = WL + "api/books/" + slug + "/?format=json"
        detail = json.loads(sources.read(slug + ".json", url))
        assert detail["url"] == WL + f"katalog/lektura/{slug}/"
        books.add(urlsplit(detail["url"]).path)
        for fmt in ("epub", "mobi", "pdf", "html", "xml", "txt", "fb2"):
            if detail.get(fmt):
                path = f"/media/book/{fmt}/{slug}.{fmt}"
                assert detail[fmt] == WL.rstrip("/") + path
                files.add(path)
        return detail

    for slug in POLISH:
        detail = edition(slug)
        page = unescape(sources.read(slug + ".html", detail["url"]).decode("utf-8"))
        if "lektura szkolna w klasach I–III szkoły podstawowej" not in " ".join(page.split()):
            raise ValueError(f"Review the publisher's school-grade statement at {detail['url']}")
        # Search publishes individual poems as separate books. Require the
        # publisher's reciprocal edition links before including their formats.
        for item in detail["children"]:
            part = edition(item["slug"])
            assert part["url"] == item["url"] and part["parent"]["url"] == detail["url"]
    return books, files


def numbers(name, values, prefix=None):
    lines = textwrap.wrap(", ".join(str(n) for n in sorted(values)) + ",", width=104)
    body = "".join("    " + line + "\n" for line in lines)
    if prefix:
        return f'{name} = {{f"{prefix}{{n}}/" for n in (\n{body})}}\n'
    return f"{name} = {{\n{body}}}\n"


def paths(name, values):
    rows = textwrap.wrap(" ".join(sorted(values)), width=110, break_on_hyphens=False, break_long_words=False)
    return name + ' = frozenset("""\n' + "\n".join(rows) + '\n""".split())\n'


def main():
    if not __debug__:
        sys.exit("Run this reconciliation with Python assertions enabled.")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--fetch", action="store_true", help="fetch missing public inputs")
    parser.add_argument("--write", action="store_true", help="replace the generated Python data module")
    parser.add_argument("--date", type=date.fromisoformat, help="date the catalog feed samples were collected")
    args = parser.parse_args()
    if args.write and not args.date:
        parser.error("--write requires --date YYYY-MM-DD")
    args.cache.mkdir(parents=True, exist_ok=True)
    sources = Sources(args.cache, args.fetch)
    child, retain, uncertain = gutenberg(sources)
    spanish = textos(sources)
    works, files = unglue(sources)
    polish, formats = wolne(sources)
    previous = OUTPUT.read_text() if OUTPUT.exists() else ""
    stamp = args.date or re.search(r'SNAPSHOT_DATE = "(.*?)"', previous)[1]
    result = ['"""Publisher classifications for the built-in OPDS catalogs.\n\n'
              'Generated by tools/check_opds_audience_snapshot.py. Source URLs and selection rules live there.\n'
              '"""\n', f'SNAPSHOT_DATE = "{stamp}"\n',
              "PG_CHILD_SHELVES = {\n" + "".join(f'    "{k}": "{v}",\n' for k, v in SHELVES.items()) + "}\n",
              "TEXTOS_TAGS = " + repr(TEXTOS_TAGS) + "\n", paths("WL_BOOK_PATHS", polish), paths("WL_FILE_PATHS", formats),
              numbers("PG_EDITIONS", child), numbers("PG_RETAIN", retain), numbers("PG_UNCORROBORATED", uncertain),
              paths("TEXTOS_BOOK_PATHS", spanish), numbers("UNGLUE_WORK_PATHS", works, "/api/id/work/"),
              numbers("UNGLUE_FILE_PATHS", files, "/download_ebook/")]
    content = "\n".join(result)
    manifest = json.dumps(sources.records, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    sources.manifest.write_text(manifest)
    print(f"PG {len(child)} corroborated, {len(retain)} mixed/research, {len(uncertain)} uncorroborated; "
          f"textos {len(spanish)} editions; Wolne {len(polish)} editions/{len(formats)} files; "
          f"Unglue {len(works)} works/{len(files)} files")
    if args.write:
        tmp = OUTPUT.with_suffix(".tmp")
        tmp.write_text(content)
        tmp.replace(OUTPUT)
    elif content != previous:
        sys.exit("Snapshot differs. Review current publisher classifications before replacing it.")


if __name__ == "__main__":
    main()
