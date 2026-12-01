"""Search only ranges displayed in the current local novel editions."""

import base64
import binascii
import json
import re
import sqlite3
from dataclasses import dataclass, field

from . import novel_locations as loc
from . import novel_recap as recap
from .novel_annotations import edition_id
from .txt_catalog import CatalogConflict, catalog_change

PAGE_BOOKS = 24
PAGE_CHAPTERS = 60
PAGE_HITS = 30


def _pack(fields):
    return base64.urlsafe_b64encode(
        json.dumps(fields, separators=(",", ":")).encode()
    ).decode()


def _unpack(token, signature):
    try:
        if len(token) > 512:
            raise ValueError
        parts = json.loads(base64.b64decode(token, altchars=b"-_", validate=True))
        if not isinstance(parts, list) or len(parts) != 7:
            raise ValueError
        scope, book, catalog, chapter, paragraph, offset, revision = parts
        if not all(
            type(x) is int and 0 <= x < 2**53
            for x in (book, chapter, paragraph, offset)
        ):
            raise ValueError
        if not all(
            isinstance(x, str) and (not x or re.fullmatch("[0-9a-f]{64}", x))
            for x in (catalog, revision)
        ):
            raise ValueError
        if not catalog and (chapter or paragraph or offset or revision):
            raise ValueError
        if not revision and (paragraph or offset):
            raise ValueError
    except (ValueError, UnicodeError, binascii.Error, RecursionError):
        raise loc.LocationError("检索页码无效，请重新查找。") from None
    if scope != signature:
        raise loc.LocationError("书架或关键词已变化，请重新查找。", 409)
    return book, catalog, chapter, paragraph, offset, revision


def _anchor(edition, chapter, line, paragraph, start, end, span_start, span_end):
    return {
        "read_edition": edition,
        "url": chapter["url"],
        "chapter_url": chapter["url"],
        "title": chapter["name"],
        "index": chapter["index"],
        "chapter_index": chapter["index"],
        "revision": chapter["revision"],
        "paragraph": paragraph,
        "start": start,
        "end": end,
        "quote": line[start:end],
        "before": line[max(span_start, start - loc.CONTEXT) : start],
        "after": line[end : min(span_end, end + loc.CONTEXT)],
    }


def _hits(db, pattern, edition, page, minimum):
    ch, lines = page
    rows = db.execute(
        """SELECT paragraph,start,end FROM passages
           WHERE edition=? AND url=? AND revision=? AND paragraph>=?
           ORDER BY paragraph,start""",
        (edition, ch["url"], ch["revision"], minimum[0]),
    )
    for p, start, stop in rows:
        if (
            not all(type(n) is int for n in (p, start, stop))
            or not 0 <= p < len(lines)
            or not 0 <= start < stop <= len(lines[p])
        ):
            continue
        if lines[p] in ch["images"]:
            continue
        offset = max(start, minimum[1]) if p == minimum[0] else start
        for hit in pattern.finditer(lines[p], offset, stop):
            a, b = hit.span()
            # Restrict both the preview and the anchor context to the displayed range.
            yield _anchor(edition, ch, lines[p], p, a, b, start, stop)


@dataclass
class _Batch:
    items: list = field(default_factory=list)
    remaining: int = field(default_factory=lambda: PAGE_CHAPTERS)
    skipped: int = 0


def _scan_book(directory, state, db, pattern, resume, batch):
    catalog, first_chapter, start_p, offset, revision = resume
    edition = edition_id(directory.name, state)
    entries = state["chapters"]
    book = state.get("book") or {}
    urls = loc.chapter_urls(entries)
    known = {}
    for url, stamp in db.execute(
        "SELECT DISTINCT url,revision FROM passages WHERE edition=?", (edition,)
    ):
        known.setdefault(url, set()).add(stamp)
    visited = [i for i, url in enumerate(urls) if url in known]
    book_stamp = loc.digest(json.dumps([edition, urls, visited], ensure_ascii=False))
    if catalog and (catalog != book_stamp or first_chapter >= len(visited)):
        raise loc.LocationError("已读目录已变化，请重新查找。", 409)
    ambiguous = loc.ambiguous_cache_keys(urls)
    for j in range(first_chapter, len(visited)):
        if not batch.remaining:
            return book_stamp, j, 0, 0, ""
        batch.remaining -= 1
        index = visited[j] + 1
        page = recap._chapter(directory, entries, index, urls, ambiguous)
        anchored = bool(revision) and j == first_chapter
        if anchored and (not page or page[0]["revision"] != revision):
            raise loc.LocationError("上一页的正文已变化，请重新查找。", 409)
        if not page or page[0]["revision"] not in known[urls[index - 1]]:
            batch.skipped += 1
            continue
        minimum = (start_p, offset) if anchored else (0, 0)
        for anchor in _hits(db, pattern, edition, page, minimum):
            if len(batch.items) == PAGE_HITS:
                return (
                    book_stamp,
                    j,
                    anchor["paragraph"],
                    anchor["start"],
                    anchor["revision"],
                )
            batch.items.append(
                {
                    "key": directory.name,
                    "book_title": book.get("name") or directory.name,
                    "source": book.get("source_uid") or "",
                    "anchor": anchor,
                    "excerpt": anchor["before"] + anchor["quote"] + anchor["after"],
                }
            )
    return None


def search(folders, load_catalog, query, cursor=""):
    query = query.strip()
    if not 1 <= len(query) <= loc.MAX_QUERY or any(
        ord(c) < 32 or 0xD800 <= ord(c) <= 0xDFFF for c in query
    ):
        raise loc.LocationError("请输入 1 至 120 个原文字符。")
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    # A book without recorded passages never needs its catalog or any chapter opened.
    books = sorted(
        (p for p in folders if (p / recap.STORE).is_file()), key=lambda p: p.name
    )
    signature = loc.digest(
        json.dumps([query, [p.name for p in books]], ensure_ascii=False)
    )
    new_book = ("", 0, 0, 0, "")
    start_book, *position = _unpack(cursor, signature) if cursor else (0, *new_book)
    if cursor and start_book >= len(books):
        raise loc.LocationError("书架已变化，请重新查找。", 409)
    batch = _Batch()
    next_page = None
    for b in range(start_book, len(books)):
        if b - start_book == PAGE_BOOKS or not batch.remaining:
            next_page = _pack([signature, b, *new_book])
            break
        directory = books[b]
        resume = position if b == start_book else new_book
        try:
            with catalog_change(directory), recap._database(directory) as db:
                if db is None:
                    raise loc.LocationError("这本书的已读记录已变化，请重新查找。", 409)
                continuation = _scan_book(
                    directory, load_catalog(directory), db, pattern, resume, batch
                )
            if continuation:
                next_page = _pack([signature, b, *continuation])
                break
        except (loc.LocationError, sqlite3.Error, OSError, CatalogConflict) as exc:
            if resume[0]:
                if isinstance(exc, loc.LocationError):
                    raise
                raise loc.LocationError(
                    "无法重新打开上一页的书，请重新查找。", 409
                ) from exc
            batch.skipped += 1
    return {"items": batch.items, "skipped": batch.skipped, "next": next_page}


def resolve(directory, state, anchor):
    """Open the exact reviewed hit; editions with identical titles/text stay separate."""
    stale = "这条检索结果已变化，请重新查找已读正文。"
    edition = edition_id(directory.name, state)
    if anchor.get("read_edition") != edition:
        raise loc.LocationError(stale, 409)
    urls = loc.chapter_urls(state["chapters"])
    url = anchor.get("url")
    if not isinstance(url, str) or not url or urls.count(url) != 1:
        raise loc.LocationError(stale, 409)
    page = recap._chapter(
        directory,
        state["chapters"],
        urls.index(url) + 1,
        urls,
        loc.ambiguous_cache_keys(urls),
    )
    if not page or page[0]["revision"] != anchor.get("revision"):
        raise loc.LocationError(stale, 409)
    ch, lines = page
    p, a, quote = anchor.get("paragraph"), anchor.get("start"), anchor.get("quote")
    if (
        type(p) is not int
        or type(a) is not int
        or not isinstance(quote, str)
        or not 1 <= len(quote) <= loc.MAX_QUERY
        or not 0 <= p < len(lines)
        or not 0 <= a < len(lines[p])
    ):
        raise loc.LocationError("正文位置无效。")
    end = a + len(quote)
    if lines[p] in ch["images"] or not lines[p].startswith(quote, a):
        raise loc.LocationError(stale, 409)
    with recap._database(directory) as db:
        span = (
            db.execute(
                """SELECT start,end FROM passages WHERE edition=? AND url=? AND revision=?
               AND paragraph=? AND start<=? AND end>=?""",
                (edition, url, ch["revision"], p, a, end),
            ).fetchone()
            if db is not None
            else None
        )
    if not span or not 0 <= span[0] <= a < end <= span[1] <= len(lines[p]):
        raise loc.LocationError(stale, 409)
    return ch, _anchor(edition, ch, lines[p], p, a, end, *span)
