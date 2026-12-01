"""Ordered ComicRack references and edition-bound local reading targets."""
import hashlib
import json
import re
import sqlite3
import unicodedata
from collections import defaultdict
from contextlib import closing, contextmanager
from pathlib import Path
from uuid import uuid4

from lxml import etree

MAX_ENTRIES = 3000
MAX_BYTES = 2 * 1024 * 1024
FIELDS = ("series", "number", "volume", "year")
TARGET = ("source", "comic_id", "chapter_id")


class ListError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def text(value, limit):
    if not isinstance(value, str) or len(value) > limit or any(
        unicodedata.category(char) in ("Cc", "Cs") for char in value.strip()
    ):
        raise ListError("清单字段无效或过长")
    return value.strip()


def name_of(value):
    name = text(value, 256)
    if not name:
        raise ListError("请输入清单名称")
    return name


def parse_cbl(raw):
    if len(raw) > MAX_BYTES:
        raise ListError("CBL 超过 2 MiB", 413)
    try:
        root = etree.fromstring(raw, etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True))
    except etree.XMLSyntaxError as exc:
        raise ListError("无法解析 ComicRack XML") from exc
    if root.getroottree().docinfo.doctype or etree.QName(root).localname != "ReadingList":
        raise ListError("需要无 DTD 的 ComicRack ReadingList")
    books = root.findall("./{*}Books/{*}Book")
    if not 1 <= len(books) <= MAX_ENTRIES:
        raise ListError("CBL 须含 1 至 3000 个有序 Book 条目")
    name = name_of(root.findtext("{*}Name") or "")
    specs = [{k: text(book.get(k.capitalize(), ""), 512) for k in FIELDS} for book in books]
    fingerprint = hashlib.sha256(json.dumps([name, specs], ensure_ascii=False).encode()).hexdigest()
    return name, specs, fingerprint


def folded(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


def ordinal(value):
    value = folded(value)
    return re.sub(r"^0+(?=[0-9])", "", value)


def identity(target):
    if not isinstance(target, dict) or any(not isinstance(target.get(k), str) for k in TARGET):
        raise ListError("卷册需要来源、作品和章节标识")
    return tuple(target[k] for k in TARGET)


class Catalog:
    def __init__(self, books):
        self.books = {}
        self.index = defaultdict(list)
        for book in books:
            key = identity(book["target"])
            self.books[key] = book
            if book["series"] and book["number"]:
                self.index[folded(book["series"]), ordinal(book["number"])].append(book)

    def matches(self, spec):
        series, number = folded(spec["series"]), ordinal(spec["number"])
        volume = ordinal(spec["volume"])
        found = []
        for label in dict.fromkeys([series, folded(f"{spec['series']} ({spec['volume']})")] if volume else [series]):
            for book in self.index.get((label, number), ()):
                if volume and book["volume"] and ordinal(book["volume"]) != volume:
                    continue
                if spec["year"] and book["year"] and spec["year"] != book["year"]:
                    continue
                found.append(book)
        return found

    @staticmethod
    def confirmed(spec, candidates):
        if len(candidates) != 1:
            return False
        book = candidates[0]
        return bool(not spec["volume"] or book["volume"] or folded(book["series"]) != folded(spec["series"]))

    def lookup(self, target):
        book = self.books.get(identity(target))
        if book is None:
            raise ListError("所选版本的本地卷册已不可读，请重新核对", 409)
        return book

    def view(self, row):
        if row["target"] is None:
            candidates = self.matches(row["spec"])
        else:
            book = self.books.get(identity(row["target"]))
            candidates = [book] if book else []
        if not candidates:
            status = "missing"
        elif row["target"] or self.confirmed(row["spec"], candidates):
            status = "ready"
        else:
            status = "ambiguous"
        return dict(row, status=status, book=candidates[0] if status == "ready" else None,
                    candidates=candidates[:20] if status == "ambiguous" else [], match_count=len(candidates))


def entry(spec, target):
    return dict(id=uuid4().hex, spec=spec, target=target)


@contextmanager
def database(directory, write=False):
    path = Path(directory) / "comic-read-lists.sqlite3"
    with closing(sqlite3.connect(path, timeout=8)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("""CREATE TABLE IF NOT EXISTS lists (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, fingerprint TEXT UNIQUE,
            revision INTEGER NOT NULL, entries TEXT NOT NULL, position TEXT)""")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db


def read(db, list_id):
    row = db.execute("SELECT * FROM lists WHERE id=?", (list_id,)).fetchone()
    if not row:
        raise ListError("阅读清单不存在", 404)
    return dict(id=row["id"], name=row["name"], revision=row["revision"],
                position=row["position"], entries=json.loads(row["entries"]))


def create(db, name, specs, fingerprint, catalog):
    if fingerprint:
        existing = db.execute("SELECT id FROM lists WHERE fingerprint=?", (fingerprint,)).fetchone()
        if existing:
            return read(db, existing["id"]), False
    rows = []
    for spec in specs:
        matches = catalog.matches(spec)
        rows.append(entry(spec, matches[0]["target"] if catalog.confirmed(spec, matches) else None))
    list_id = uuid4().hex
    db.execute("INSERT INTO lists VALUES(?,?,?,1,?,NULL)", (list_id, name, fingerprint, json.dumps(rows)))
    return read(db, list_id), True


def edit(db, current, revision, name, entries, catalog):
    if type(revision) is not int or revision != current["revision"]:
        raise ListError("清单已改变，请重新读取后编辑", 409)
    name = name_of(name)
    if not isinstance(entries, list) or len(entries) > MAX_ENTRIES:
        raise ListError("清单最多 3000 项")
    original = {r["id"]: r for r in current["entries"]}
    rows = []
    position = current["position"]
    for item in entries:
        if not isinstance(item, dict):
            raise ListError("清单项无效")
        if "id" in item:
            key = item["id"]
            if not isinstance(key, str) or key not in original:
                raise ListError("清单项重复或已不存在")
            row = original.pop(key)
            if "target" in item and item["target"] != row["target"]:
                row["target"] = catalog.lookup(item["target"])["target"]
                if position == key:
                    position = None
        else:
            book = catalog.lookup(item.get("target"))
            row = entry({k: book[k] for k in FIELDS}, book["target"])
        rows.append(row)
    if position in original:
        position = None
    db.execute("UPDATE lists SET name=?, entries=?, position=?, revision=revision+1 WHERE id=?",
               (name, json.dumps(rows), position, current["id"]))
    return read(db, current["id"])


def remember(db, current, entry_id, target, catalog):
    row = next((r for r in current["entries"] if r["id"] == entry_id), None)
    if row is None:
        raise ListError("此册已从清单移除", 409)
    book = catalog.view(row)["book"]
    if not book or identity(book["target"]) != identity(target):
        raise ListError("清单卷册或版本已改变，请重新核对", 409)
    if row["target"] is None:
        # A previously missing reference became readable. Pin the confirmed edition.
        row["target"] = book["target"]
        db.execute("UPDATE lists SET revision=revision+1, entries=? WHERE id=?",
                   (json.dumps(current["entries"]), current["id"]))
    db.execute("UPDATE lists SET position=? WHERE id=?", (entry_id, current["id"]))
