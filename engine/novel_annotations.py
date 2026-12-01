"""Edition-scoped highlights on exact ranges in the reader's visible original text."""
from bisect import bisect_left, bisect_right
from contextlib import closing, contextmanager
import json
import re
import sqlite3
import unicodedata
from uuid import uuid4

from engine import novel_locations as loc
from engine.app_utils import cache_key_of, text_write_lock
from engine.reading_time import image_markers

MAX_QUOTE = 4096
MAX_NOTE = 2000
MAX_URL = 8192
COLORS = ("yellow", "green", "blue", "rose")
STORE = "_annotations.sqlite3"
RECHECK = "原文已变化或无法唯一定位这处划线，请核对原章后重新选择。"


def _string(value, limit, label, *, empty=False):
    if not isinstance(value, str) or (not empty and not value) or len(value) > limit:
        raise loc.LocationError(f"{label}长度须为 {0 if empty else 1} 至 {limit} 个 Unicode 码点")
    if any(0xd800 <= ord(c) <= 0xdfff for c in value):
        raise loc.LocationError(f"{label}含无效 Unicode 字符")
    return value


def _style(color, note):
    if color not in COLORS:
        raise loc.LocationError("划线颜色应为 yellow、green、blue 或 rose")
    return color, _string(note, MAX_NOTE, "批注", empty=True)


def _edition(directory, state):
    # Titles/TOC order are editable. A replaced source edition at the same
    # directory, or a copy of this store into a sibling book, cannot inherit marks.
    book = state.get("book") or {}
    imported = state.get("local_import") or {}
    if not isinstance(book, dict) or not isinstance(imported, dict):
        raise loc.LocationError("无法确认本书版本，请检查本地目录", 409)
    identity = [directory.name, book.get("source_uid"), book.get("book_url"), imported.get("sha256")]
    return loc.digest(json.dumps(identity, ensure_ascii=False, separators=(",", ":")))


def _paragraphs(directory, chapters, url):
    _string(url, MAX_URL, "章节标识")
    urls = loc.chapter_urls(chapters)
    if urls.count(url) != 1:
        raise loc.LocationError("原章节已移除或标识重复，请核对目录", 409)
    index = urls.index(url) + 1
    path = directory / (cache_key_of(url) + ".cache")
    with text_write_lock(path):
        page = None if path.is_symlink() else loc.local_chapter(directory, chapters, index, urls=urls)
    if not page:
        raise loc.LocationError("无法确认原章节的本地正文，请核对后再试", 409)
    chapter, lines = page
    return chapter, _Text(lines, image_markers(chapters[index - 1]))


class _Text:
    """Flatten visible lines with one newline, retaining original code-point coordinates."""
    def __init__(self, lines, markers):
        self.lines = lines
        self.markers = markers
        self.text = "\n".join(lines)
        self.starts = []
        self.images = []
        offset = 0
        for index, line in enumerate(lines):
            self.starts.append(offset)
            if line in markers:
                self.images.append(index)
            offset += len(line) + 1

    def offset(self, point):
        if not isinstance(point, dict):
            raise loc.LocationError("选区端点需要 paragraph 和 offset")
        p, offset = point.get("paragraph"), point.get("offset")
        if (type(p) is not int or type(offset) is not int or not 0 <= p < len(self.lines)
                or not 0 <= offset <= len(self.lines[p])):
            raise loc.LocationError("选区超出原文段落或 Unicode 码点范围")
        return self.starts[p] + offset

    def point(self, absolute):
        p = bisect_right(self.starts, absolute) - 1
        return {"paragraph": p, "offset": absolute - self.starts[p]}

    def selectable(self, start, end):
        i = bisect_left(self.images, start["paragraph"])
        return i == len(self.images) or self.images[i] > end["paragraph"]

    def context(self, start, end):
        # Keep nearby textual evidence only. Image placeholders are not words that a
        # reader could select or hear as part of the original passage.
        p, a = start["paragraph"], start["offset"]
        q, b = end["paragraph"], end["offset"]
        left = loc.around(self.lines, p, a, a)[0]
        right = loc.around(self.lines, q, b, b)[1]
        if p and self.lines[p - 1] in self.markers:
            left = self.lines[p][max(0, a - loc.CONTEXT):a]
        if q + 1 < len(self.lines) and self.lines[q + 1] in self.markers:
            right = self.lines[q][b:b + loc.CONTEXT]
        return left, right

    def occurrences(self, quote):
        at = self.text.find(quote)
        while at != -1:
            start, end = self.point(at), self.point(at + len(quote))
            if self.selectable(start, end):
                yield start, end
            at = self.text.find(quote, at + 1)  # Overlapping occurrences count too.

    def matching_context(self, span, before, after):
        left, right = self.context(*span)
        return left.endswith(before) and right.startswith(after)

    def evidence(self, start, end, quote):
        before, after = self.context(start, end)
        # Whitespace, punctuation or one isolated glyph cannot identify a passage.
        if sum(c.isalnum() or unicodedata.category(c).startswith("S") for c in before + after) >= 2:
            for span in self.occurrences(quote):
                if span[0] != start and self.matching_context(span, before, after):
                    break
            else:
                return before, after
        # The user selected a real range in this revision. A surviving identical
        # passage after deletion of the selected copy must never impersonate it.
        return "", ""

    def relocate(self, quote, before, after):
        if before or after:
            candidates = self.occurrences(quote)
            match = next(candidates, None)
            if match and next(candidates, None) is None and self.matching_context(match, before, after):
                return match
        raise loc.LocationError(RECHECK, 409)


@contextmanager
def _store(directory, *, write=False, create=False):
    path = directory / STORE
    if path.is_symlink():
        raise loc.LocationError("本书批注文件无法读取，请检查本地存储", 503)
    if not create and not path.exists():
        yield None
        return
    mode = "rwc" if create else ("rw" if write else "ro")
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=" + mode, uri=True, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if create:
            db.execute("""CREATE TABLE IF NOT EXISTS annotations (
                id TEXT PRIMARY KEY, edition TEXT NOT NULL, url TEXT NOT NULL, title TEXT NOT NULL,
                chapter_revision TEXT NOT NULL, p0 INTEGER NOT NULL, a0 INTEGER NOT NULL,
                p1 INTEGER NOT NULL, a1 INTEGER NOT NULL, quote TEXT NOT NULL,
                before_text TEXT NOT NULL, after_text TEXT NOT NULL,
                color TEXT NOT NULL, note TEXT NOT NULL, revision TEXT NOT NULL)""")
            db.execute("CREATE INDEX IF NOT EXISTS chapter_annotations ON annotations(edition, url)")
        yield db


def _item(row):
    item = {k: row[k] for k in ("id", "revision", "url", "title", "chapter_revision", "quote", "color", "note")}
    item["start"] = {"paragraph": row["p0"], "offset": row["a0"]}
    item["end"] = {"paragraph": row["p1"], "offset": row["a1"]}
    return item


def _row(db, edition, ident):
    row = None if db is None else db.execute(
        "SELECT * FROM annotations WHERE edition=? AND id=?", (edition, ident)).fetchone()
    if row is None:
        raise loc.LocationError("本书没有这条批注或批注已删除，请刷新列表", 404)
    return row


def list_items(directory, state, url):
    sql = "SELECT * FROM annotations WHERE edition=?"
    params = [_edition(directory, state)]
    if url is not None:
        params.append(_string(url, MAX_URL, "章节标识"))
        sql += " AND url=?"
    with _store(directory) as db:
        return [] if db is None else [_item(row) for row in db.execute(sql + " ORDER BY rowid", params)]


def create(directory, state, url, chapter_revision, start, end, quote, color, note):
    _string(quote, MAX_QUOTE, "划线摘录")
    _style(color, note)
    if not isinstance(chapter_revision, str) or not re.fullmatch(r"[0-9a-f]{64}", chapter_revision):
        raise loc.LocationError("请提供原章节的完整版本")
    chapter, text = _paragraphs(directory, state["chapters"], url)
    if chapter_revision != chapter["revision"]:
        raise loc.LocationError("章节版本已变化，请核对原文后重新划线", 409)
    a, b = text.offset(start), text.offset(end)
    if a >= b:
        raise loc.LocationError("请选择从前到后的非空原文")
    if b - a > MAX_QUOTE:
        raise loc.LocationError(f"划线选区最多 {MAX_QUOTE} 个 Unicode 码点")
    if not text.selectable(start, end):
        raise loc.LocationError("请选择连续的原文段落，选区不能包含插图")
    if text.text[a:b] != quote:
        raise loc.LocationError("选区与原文不一致，请核对原文后重新划线", 409)
    before, after = text.evidence(text.point(a), text.point(b), quote)
    ident, edition = uuid4().hex, _edition(directory, state)
    with _store(directory, write=True, create=True) as db:
        db.execute("""INSERT INTO annotations (id,edition,url,title,chapter_revision,p0,a0,p1,a1,quote,
                      before_text,after_text,color,note,revision) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (ident, edition, url, chapter["name"], chapter_revision, start["paragraph"], start["offset"],
                    end["paragraph"], end["offset"], quote, before, after, color, note, uuid4().hex))
        return _item(_row(db, edition, ident))


def change(directory, state, ident, revision, *, style=None):
    if not isinstance(revision, str) or not revision:
        raise loc.LocationError("请提供批注版本后再操作")
    edition = _edition(directory, state)
    with _store(directory, write=True) as db:
        row = _row(db, edition, ident)
        if revision != row["revision"]:
            raise loc.LocationError("批注已被修改，请刷新列表后核对", 409)
        if style is None:
            db.execute("DELETE FROM annotations WHERE edition=? AND id=?", (edition, ident))
            return None
        color, note = _style(*style)
        db.execute("UPDATE annotations SET color=?, note=?, revision=? WHERE edition=? AND id=?",
                   (color, note, uuid4().hex, edition, ident))
        return _item(_row(db, edition, ident))


def resolve(directory, state, ident):
    with _store(directory) as db:
        row = _row(db, _edition(directory, state), ident)
    item = _item(row)
    chapter, text = _paragraphs(directory, state["chapters"], item["url"])
    start, end, quote = item["start"], item["end"], item["quote"]
    if chapter["revision"] == item["chapter_revision"]:
        if not text.selectable(start, end) or text.text[text.offset(start):text.offset(end)] != quote:
            raise loc.LocationError(RECHECK, 409)
    else:
        start, end = text.relocate(quote, row["before_text"], row["after_text"])
    return dict(url=chapter["url"], index=chapter["index"], title=chapter["name"], revision=chapter["revision"],
                start=start, end=end, quote=quote)
