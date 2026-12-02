"""Build an extractive recap from ranges displayed in this edition of a novel."""

import re
import sqlite3
import stat
from array import array
from contextlib import closing, contextmanager
from functools import lru_cache
from itertools import groupby

from . import novel_locations as loc
from .app_utils import cache_key_of, file_fingerprint, text_write_lock
from .novel_annotations import edition_id
from .reading_time import image_markers

STORE = "_recap.sqlite3"
MAX_PASSAGES = 64
MAX_CHAPTERS = 4
QUOTE_LENGTH = 144
EMPTY = "还没有可用于回顾的已读片段。"
END_SENTENCE = re.compile(r"""[。！？!?]+[”’」』"]*|\.(?=\s|$)""")


@contextmanager
def _database(directory, *, write=False):
    path = directory / STORE
    if path.is_symlink():
        raise loc.LocationError("回顾记录无法读取，请检查本地文件。", 503)
    if not write and not path.exists():
        yield None
        return
    uri = path.absolute().as_uri() + ("?mode=rwc" if write else "?mode=ro")
    with closing(sqlite3.connect(uri, uri=True, timeout=6)) as db, db:
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if write:
            db.execute("""CREATE TABLE IF NOT EXISTS passages (
                edition TEXT, url TEXT, revision TEXT, paragraph INTEGER, start INTEGER, end INTEGER,
                PRIMARY KEY (edition, url, revision, paragraph, start)) WITHOUT ROWID""")
            db.execute("""CREATE TABLE IF NOT EXISTS cursor (
                edition TEXT PRIMARY KEY, url TEXT, revision TEXT, paragraph INTEGER, end INTEGER)""")
        yield db


def _stamp(path):
    try:
        result = path.lstat()
        return file_fingerprint(result) if stat.S_ISREG(result.st_mode) else None
    except FileNotFoundError:
        return None


def _chapter(directory, chapters, index, urls, ambiguous):
    path = directory / (cache_key_of(urls[index - 1]) + ".cache")
    with text_write_lock(path):
        if _stamp(path):
            return loc.local_chapter(
                directory, chapters, index, urls=urls, ambiguous=ambiguous
            )


@lru_cache(maxsize=12)
def _layout(path, stamp, name, markers):
    """Keep only paragraph lengths; scrolling an unchanged chapter requires no body read."""
    try:
        document = loc.chapter_text(name, path.read_text(encoding="utf-8"))
    except (FileNotFoundError, UnicodeError):
        return None
    if _stamp(path) != stamp:
        return None
    limits = array(
        "I",
        (0 if line in markers else len(line) for line in loc.visible_lines(document)),
    )
    return document["revision"], limits


def current_layout(directory, key, entry, index):
    """Resolve the current revision and text-only paragraph bounds under the reader lock."""
    path = directory / (key + ".cache")
    with text_write_lock(path):
        stamp = _stamp(path)
        return (
            _layout(
                path,
                stamp,
                loc.chapter_name(entry, index),
                frozenset(image_markers(entry)),
            )
            if stamp
            else None
        )


def _positions(passages, limits):
    positions = []
    for item in passages:
        if not isinstance(item, dict):
            raise loc.LocationError("已读片段格式无效。")
        p, a, b = (item.get(key) for key in ("paragraph", "start", "end"))
        if (
            any(type(n) is not int for n in (p, a, b))
            or not 0 <= p < len(limits)
            or not 0 <= a < b <= limits[p]
        ):
            raise loc.LocationError("已读片段超出可见正文范围。")
        positions.append((p, a, b))
    return positions


def record(directory, state, url, revision, passages):
    if (
        not isinstance(url, str)
        or not 0 < len(url) <= 8192
        or not isinstance(revision, str)
        or not re.fullmatch(r"[a-f0-9]{64}", revision)
        or not isinstance(passages, list)
        or not 1 <= len(passages) <= MAX_PASSAGES
    ):
        raise loc.LocationError("请提供当前章节、正文版本及可见片段。")
    chapters = state["chapters"]
    urls = loc.chapter_urls(chapters)
    if urls.count(url) != 1:
        raise loc.LocationError("无法唯一定位这段正文。", 409)
    index = urls.index(url) + 1
    key = cache_key_of(url)
    if key in loc.ambiguous_cache_keys(urls):
        raise loc.LocationError("多个章节共用同一份正文，无法确认片段。", 409)
    layout = current_layout(directory, key, chapters[index - 1], index)
    if not layout or layout[0] != revision:
        raise loc.LocationError("本地正文版本已变化，请重新打开章节。", 409)
    spans = _positions(passages, layout[1])
    edition = edition_id(directory.name, state)
    prefix = (edition, url, revision)
    with _database(directory, write=True) as db:
        for paragraph, start, end in spans:
            # Merge only overlapping or touching ranges. A gap may contain unseen text.
            args = (*prefix, paragraph, end, start)
            where = "edition=? AND url=? AND revision=? AND paragraph=? AND start<=? AND end>=?"
            lower, upper = db.execute(
                "SELECT MIN(start), MAX(end) FROM passages WHERE " + where, args
            ).fetchone()
            if lower is not None:
                db.execute("DELETE FROM passages WHERE " + where, args)
                start, end = min(start, lower), max(end, upper)
            db.execute(
                "INSERT INTO passages VALUES (?,?,?,?,?,?)",
                (*prefix, paragraph, start, end),
            )
        # The current screen can move backwards while the union of actual reads grows.
        p, end = max((p, b) for p, _, b in spans)
        db.execute(
            "INSERT OR REPLACE INTO cursor VALUES (?,?,?,?,?)", (*prefix, p, end)
        )


def _excerpt(lines, spans, bound):
    # Prefer a passage ending at visible sentence punctuation. Within the same class, prefer
    # the latest narrative point that fits, so rereading a chapter gives context.
    best = None
    for p, start, end in spans:
        if p < 0 or p >= len(lines) or not 0 <= start < end <= len(lines[p]):
            continue
        if bound:
            if p > bound[0]:
                break
            if p == bound[0]:
                end = min(end, bound[1])
        if end <= start:
            continue
        line = lines[p]
        left = start
        for right in END_SENTENCE.finditer(line, start, end):
            stop = right.end()
            best = _candidate(best, line, p, left, stop, sentence_end=True)
            left = stop
        best = _candidate(best, line, p, left, end, False)
    return best[1:] if best else None


def _candidate(best, line, paragraph, start, end, sentence_end):
    while start < end and line[start].isspace():
        start += 1
    while end > start and line[end - 1].isspace():
        end -= 1
    if start == end:
        return best
    quote = line[start : min(end, start + QUOTE_LENGTH)]
    if not any(ch.isalnum() for ch in quote):
        return best
    score = (
        len(quote) >= 8,
        sentence_end and end - start <= QUOTE_LENGTH,
        paragraph,
        start,
    )
    if best is None or score > best[0]:
        return score, paragraph, start, quote
    return best


def build(directory, state, progress):
    entries = []
    skipped = 0

    def result(note):
        return {"ok": True, "entries": entries, "skipped": skipped, "note": note}

    chapters = state["chapters"]
    edition = edition_id(directory.name, state)
    urls = loc.chapter_urls(chapters)
    ambiguous = loc.ambiguous_cache_keys(urls)
    with _database(directory) as db:
        if db is None:
            return result(EMPTY)
        cursor = db.execute(
            "SELECT url, revision, paragraph, end FROM cursor WHERE edition=?",
            (edition,),
        ).fetchone()
        if not cursor:
            return result(EMPTY)
        current = loc.resume_position(
            chapters,
            progress or {"chapter_url": cursor[0]},
            local_import=state.get("local_import"),
        )
        if not current.get("chapter_url") or current.get("needs_selection"):
            return result("请先从目录打开当前章节，确认续读位置后再查看回顾。")
        seen = {
            url
            for (url,) in db.execute(
                "SELECT DISTINCT url FROM passages WHERE edition=?", (edition,)
            )
        }
        # Work backward from the resume chapter. Titles and bodies of skipped
        # and future chapters never enter the response or the selection algorithm.
        for index in range(current["idx"], 0, -1):
            url = urls[index - 1]
            if url not in seen:
                continue
            if cache_key_of(url) in ambiguous or (
                index == current["idx"] and url != cursor[0]
            ):
                skipped += 1
                continue
            page = _chapter(directory, chapters, index, urls, ambiguous)
            if not page:
                skipped += 1
                continue
            ch, lines = page
            revision = ch["revision"]
            bound = None
            if index == current["idx"]:
                if cursor[1] != revision:
                    skipped += 1
                    continue
                bound = cursor[2:]
            spans = db.execute(
                """SELECT paragraph, start, end FROM passages
                WHERE edition=? AND url=? AND revision=? ORDER BY paragraph, start""",
                (edition, url, revision),
            )
            snippet = _excerpt(lines, spans, bound)
            if snippet:
                p, a, quote = snippet
                entries.append(
                    {
                        "index": index,
                        "chapter_url": url,
                        "title": ch["name"],
                        "paragraph": p,
                        "start": a,
                        "quote": quote,
                    }
                )
                if len(entries) >= MAX_CHAPTERS:
                    break
            else:
                skipped += 1
    entries.reverse()
    if skipped:
        return result("部分已读片段无法与当前正文或续读位置核对，已略过。")
    return result("" if entries else EMPTY)


def fully_displayed(directory, state, candidates):
    """Return current cached chapters with proven coverage from first to last character."""
    edition = edition_id(directory.name, state)
    with _database(directory) as db:
        if db is None:
            return set(), ""
        cursor = db.execute(
            "SELECT url FROM cursor WHERE edition=?", (edition,)
        ).fetchone()
        spans = db.execute(
            """SELECT url,revision,paragraph,end FROM passages
                              WHERE edition=? AND start=0 ORDER BY url,revision,paragraph""",
            (edition,),
        )
        covered = set()
        for (url, revision), rows in groupby(spans, key=lambda row: (row[0], row[1])):
            if url not in candidates:
                continue
            path, stamp, name, chapter = candidates[url]
            layout = _layout(path, stamp, name, frozenset(image_markers(chapter)))
            if (
                layout is None
                or layout[0] != revision
                or not layout[1]
                or not all(layout[1])
            ):
                continue
            ends = {paragraph: end for _, _, paragraph, end in rows}
            if len(ends) == len(layout[1]) and all(
                ends.get(i) == n for i, n in enumerate(layout[1])
            ):
                covered.add(url)
    return covered, cursor[0] if cursor else ""
