"""Offline co-reading notes revealed by a verified passage in the recipient's edition."""

from collections import Counter
from contextlib import closing, contextmanager
import json
import re
import sqlite3
from uuid import uuid4

from . import novel_locations as loc, novel_recap as recap
from .app_utils import cache_key_of
from .novel_annotations import edition_id
from .reading_time import image_markers

FORMAT = "webnovel-buddy-notes"
STORE = "_buddy_notes.sqlite3"
PAGE = 24
LIMIT = 128
HASH = re.compile(r"[a-f0-9]{64}")
ID = re.compile(r"[a-f0-9]{32}")
FIELDS = ("id", "chapter", "revision", "paragraph", "start", "end", "text")


def _digest(parts):
    return loc.digest(json.dumps(parts, ensure_ascii=False, separators=(",", ":")))


def portable_edition(state):
    imported = state.get("local_import") or {}
    book = state.get("book") or {}
    if not isinstance(imported, dict) or not isinstance(book, dict):
        raise loc.LocationError("无法核对本书版本，请检查本地目录", 409)
    original = imported.get("sha256")
    if isinstance(original, str) and HASH.fullmatch(original):
        return _digest(["original", original])
    source, url = book.get("source_uid"), book.get("book_url") or book.get("url")
    if isinstance(source, str) and source and isinstance(url, str) and url:
        return _digest(["source", source, url])
    raise loc.LocationError("这本书缺少可以跨设备核对的版本标识", 409)


@contextmanager
def _store(directory, write=False):
    path = directory / STORE
    if path.is_symlink():
        raise loc.LocationError("无法读取本书的共读留言", 409)
    if not write and not path.exists():
        yield None
        return
    uri = path.absolute().as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, timeout=8)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if write:
            db.execute("""CREATE TABLE IF NOT EXISTS notes(
                edition TEXT NOT NULL, id TEXT NOT NULL, own INTEGER NOT NULL,
                chapter TEXT NOT NULL, revision TEXT NOT NULL, paragraph INTEGER NOT NULL,
                start INTEGER NOT NULL, end INTEGER NOT NULL, text TEXT NOT NULL,
                PRIMARY KEY(edition,id))""")
        yield db


def _hex(value, pattern):
    return isinstance(value, str) and pattern.fullmatch(value) is not None


def _text(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= 2000
        or any((ord(ch) < 32 and ch not in "\t\n\r") or 0xD800 <= ord(ch) <= 0xDFFF for ch in value)
    ):
        raise loc.LocationError("留言须包含 1 至 2000 个可读字符")
    return value.strip()


def _note(obj):
    if (
        not isinstance(obj, dict)
        or set(obj) != set(FIELDS)
        or not _hex(obj["id"], ID)
        or not _hex(obj["chapter"], HASH)
        or not _hex(obj["revision"], HASH)
    ):
        raise loc.LocationError("留言文件中的章节或记录标识无效")
    p, a, b = (obj[k] for k in ("paragraph", "start", "end"))
    if (
        any(type(n) is not int for n in (p, a, b))
        or not 0 <= p < 2**31
        or not 0 <= a < b < 2**31
        or b - a > 128
    ):
        raise loc.LocationError("留言的阅读位置无效")
    return {**obj, "text": _text(obj["text"])}


class ReadingGate:
    """All lookups in one request share a read snapshot and a small chapter cache."""

    def __init__(self, directory, state, read):
        self.directory = directory
        self.chapters = state["chapters"]
        self.edition = portable_edition(state)
        self.title = (state.get("book") or {}).get("name") or "未命名作品"
        self.local = edition_id(directory.name, state)
        self.read = read
        self.urls = loc.chapter_urls(self.chapters)
        self.ambiguous = loc.ambiguous_cache_keys(self.urls)
        counts = Counter(self.urls)
        self.indices = {url: i for i, url in enumerate(self.urls, 1) if url and counts[url] == 1}
        self.chapter_ids = {self.chapter_id(url): url for url in self.indices}
        self.layouts = {}
        self.last_url = None
        self.last_page = None

    def chapter_id(self, url):
        return _digest([self.edition, url])

    def page(self, url):
        if url != self.last_url:
            self.last_url = url
            index = self.indices.get(url)
            self.last_page = (
                recap._chapter(self.directory, self.chapters, index, self.urls, self.ambiguous)
                if index
                else None
            )
        return self.last_page

    def check(self, edition):
        if edition != self.edition:
            raise loc.LocationError("留言属于另一个版本，请分别核对原书或来源", 409)

    def visible(self, n):
        url = self.chapter_ids.get(n["chapter"])
        if not url or self.read is None:
            return False
        record = self.read.execute(
            """SELECT 1 FROM passages WHERE edition=? AND url=? AND revision=?
            AND paragraph=? AND start<=? AND end>=? LIMIT 1""",
            (self.local, url, n["revision"], n["paragraph"], n["start"], n["end"]),
        ).fetchone()
        if not record:
            return False
        if url not in self.layouts:
            index = self.indices[url]
            key = cache_key_of(url)
            self.layouts[url] = (
                None
                if key in self.ambiguous
                else recap.current_layout(self.directory, key, self.chapters[index - 1], index)
            )
        layout = self.layouts[url]
        p = n["paragraph"]
        return bool(
            layout
            and layout[0] == n["revision"]
            and 0 <= p < len(layout[1])
            and 0 <= n["start"] < n["end"] <= layout[1][p]
        )

    def positions(self, url, number):
        if url and url not in self.indices:
            raise loc.LocationError("选中的章节已变化，请重新打开共读", 409)
        if self.read is None:
            return [], False
        if not url:
            cursor = self.read.execute("SELECT url FROM cursor WHERE edition=?", (self.local,)).fetchone()
            current = cursor[0] if cursor else ""
        else:
            current = url
        # Iterate in two index-backed queries so that a large history does not
        # need sorting just to suggest places from the chapter last displayed.
        scopes = [("url=?", current)]
        if not url:
            scopes.append(("url<>?", current))
        skip = (number - 1) * PAGE
        result = []
        for clause, value in scopes:
            records = self.read.execute(
                f"""SELECT url,revision,paragraph,start,end FROM passages
                WHERE edition=? AND {clause} ORDER BY url,revision,paragraph,start""",
                (self.local, value),
            )
            for key, rev, p, a, b in records:
                page = self.page(key)
                if not page or page[0]["revision"] != rev or not 0 <= p < len(page[1]):
                    continue
                line = page[1][p]
                if not 0 <= a < b <= len(line) or line in image_markers(self.chapters[self.indices[key] - 1]):
                    continue
                if skip:
                    skip -= 1
                    continue
                if len(result) == PAGE:
                    return result, True
                a = max(a, b - 64)
                result.append(
                    dict(
                        chapter_url=key,
                        revision=rev,
                        paragraph=p,
                        start=a,
                        end=b,
                        label=line[a:b],
                        chapter=page[0]["name"],
                    )
                )
        return result, False


def listing(gate, chapter_url, page):
    if type(page) is not int or not 1 <= page <= 100000:
        raise loc.LocationError("共读位置页码无效")
    items, locked = [], 0
    with _store(gate.directory) as db:
        rows = (
            ()
            if db is None
            else db.execute("SELECT * FROM notes WHERE edition=? ORDER BY rowid DESC", (gate.edition,))
        )
        for n in rows:
            if not n["own"] and not gate.visible(n):
                locked += 1
                continue
            url = gate.chapter_ids.get(n["chapter"])
            idx = gate.indices.get(url)
            title = loc.chapter_name(gate.chapters[idx - 1], idx) if idx else "原章节已移除"
            items.append(
                dict(id=n["id"], own=bool(n["own"]), text=n["text"], chapter=title, paragraph=n["paragraph"])
            )
    positions, more = gate.positions(chapter_url, page)
    return dict(
        edition=gate.edition,
        title=gate.title,
        items=items,
        locked=locked,
        positions=positions,
        position_page=page,
        more_positions=more,
    )


def _insert(db, edition, n, own):
    db.execute(
        "INSERT INTO notes(edition,own,id,chapter,revision,paragraph,start,end,text) VALUES (?,?,?,?,?,?,?,?,?)",
        (edition, int(own), *(n[k] for k in FIELDS)),
    )


def create(gate, data):
    gate.check(data.get("edition"))
    position = data.get("position")
    if not isinstance(position, dict) or not isinstance(position.get("chapter_url"), str):
        raise loc.LocationError("请选择已读原文位置")
    if position["chapter_url"] not in gate.indices:
        raise loc.LocationError("选中的章节已变化，请重新选择位置", 409)
    payload = {k: position.get(k) for k in ("revision", "paragraph", "start", "end")}
    n = _note(
        dict(payload, id=uuid4().hex, chapter=gate.chapter_id(position["chapter_url"]), text=data.get("text"))
    )
    if not gate.visible(n):
        raise loc.LocationError("当前版次中尚未读到这段原文，请重新选择位置", 409)
    with _store(gate.directory, True) as db:
        _insert(db, gate.edition, n, True)
    return n["id"]


def export(gate, data):
    gate.check(data.get("edition"))
    ids = data.get("ids")
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= LIMIT
        or not all(_hex(k, ID) for k in ids)
        or len(ids) != len(set(ids))
    ):
        raise loc.LocationError("请选择 1 至 128 条不同的本人留言")
    notes = []
    with _store(gate.directory) as db:
        for ident in ids:
            row = (
                db.execute(
                    "SELECT * FROM notes WHERE edition=? AND own=1 AND id=?", (gate.edition, ident)
                ).fetchone()
                if db
                else None
            )
            if row is None:
                raise loc.LocationError("只能导出本人所选且仍存在的留言", 409)
            notes.append({k: row[k] for k in FIELDS})
    return dict(format=FORMAT, version=1, edition=gate.edition, notes=notes)


def receive(gate, data, commit):
    if data.get("format") != FORMAT or type(data.get("version")) is not int or data["version"] != 1:
        raise loc.LocationError("请选择受支持的共读留言文件")
    gate.check(data.get("edition"))
    notes = data.get("notes")
    if not isinstance(notes, list) or not 1 <= len(notes) <= LIMIT:
        raise loc.LocationError("每个共读文件可包含 1 至 128 条留言")
    records = [_note(raw) for raw in notes]
    if len({n["id"] for n in records}) != len(notes):
        raise loc.LocationError("文件内含重复的留言标识")
    new, visible = 0, 0
    with _store(gate.directory, commit) as db:
        for n in records:
            row = (
                db.execute("SELECT * FROM notes WHERE edition=? AND id=?", (gate.edition, n["id"])).fetchone()
                if db
                else None
            )
            if row is not None and any(row[k] != n[k] for k in FIELDS):
                raise loc.LocationError("同一标识已有不同的留言，请核对文件", 409)
            if row is None:
                new += 1
                if commit:
                    _insert(db, gate.edition, n, False)
            if (row is not None and row["own"]) or gate.visible(n):
                visible += 1
    return dict(
        title=gate.title, new=new, existing=len(records) - new, visible=visible, locked=len(records) - visible
    )


def remove(gate, edition, ident):
    gate.check(edition)
    if not _hex(ident, ID) or not (gate.directory / STORE).exists():
        raise loc.LocationError("本书没有这条留言", 404)
    with _store(gate.directory, True) as db:
        if not db.execute("DELETE FROM notes WHERE edition=? AND id=?", (edition, ident)).rowcount:
            raise loc.LocationError("本书没有这条留言", 404)
