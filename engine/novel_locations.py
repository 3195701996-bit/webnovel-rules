"""Locations in cached novel text. All offsets on disk are Unicode code points."""
from functools import lru_cache
import hashlib
import heapq
import re
from pathlib import Path

from engine import han_display, novel_name_aliases
from engine.app_utils import cache_key_of

PAGE_HITS = 30
PAGE_CHAPTERS = 120
CONTEXT = 40
MAX_QUERY = 120
MAX_SOURCE_QUOTE = MAX_QUERY * novel_name_aliases.MAX_NAME


class LocationError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def resume_position(chapters, record, *, local_import=None):
    """Project an existing position onto this TOC without changing the saved record."""
    if not isinstance(record, dict) or not record:
        return {}
    if (isinstance(local_import, dict) and local_import.get("format") == "txt"
            and "chapter_apply_revision" in local_import and not record.get("chapter_url")
            and not record.get("name")):
        # An index-only legacy client knows the initial import's chapter ordinals.
        # Its late writes must follow that original edition, just like shelf reads.
        idx = record.get("idx", record.get("index"))
        if type(idx) is int and idx > 0:
            record = dict(record, chapter_url=f"urn:webnovel:local:{local_import.get('sha256')}:{idx}")
    url = record.get("chapter_url") or ""
    title = record.get("name")
    title = title.strip()[:100] if isinstance(title, str) else ""
    field = "url" if url else "name"
    if url or (title and any(isinstance(c, dict) and c.get("name") for c in chapters)):
        def identity(c):
            if not isinstance(c, dict):
                return None
            value = c.get(field)
            if not isinstance(value, str):
                return None
            return value if url else value.strip()[:100]
        wanted = url or title
        matches = [i for i, c in enumerate(chapters) if identity(c) == wanted]
        if not matches and not url:
            # Some old clients appended a subtitle to a plain numbered TOC entry.
            heading = re.fullmatch(r"(第[0-9]+章)\s+.+", title)
            if heading:
                matches = [i for i, c in enumerate(chapters) if identity(c) == heading[1]]
        if len(matches) == 1:
            i = matches[0]
            return dict(record, idx=i + 1, chapter_url=chapters[i].get("url") or "",
                        name=chapters[i].get("name") or title)
        message = ("有多个同名章节，请从目录选择要读的章节" if len(matches) > 1 and field == "name"
                   else "原章节已移除或无法唯一定位，请从目录选择")
        return dict(record, idx=0, needs_selection=True, note=message)
    # Old index-only records cannot identify a moved chapter.
    idx = record.get("idx", record.get("index", 0))
    if type(idx) is int and 1 <= idx <= len(chapters) and isinstance(chapters[idx - 1], dict):
        return dict(record, idx=idx, chapter_url=chapters[idx - 1].get("url") or "")
    return dict(record, idx=0, needs_selection=True, note="原章节序号已失效，请从目录选择")


def is_chapter_heading(first, name):
    def norm(value):
        return re.sub(r"\s+", "", re.sub(r"^[0-9]+[、.\s]*", "", value))

    if first == name:
        return True
    normalized = norm(first)
    return len(normalized) > 2 and normalized == norm(name)


def chapter_name(entry, index):
    value = entry.get("name")
    return (value.strip() if isinstance(value, str) else "") or f"第{index}章"


def chapter_text(name, content):
    """Canonical text and revision shared by the reader and saved text locations."""
    content = content.strip()
    first = content.partition("\n")[0].strip()
    return {"content": content, "skip_title": is_chapter_heading(first, name),
            "revision": digest(name + "\0" + content)}


def chapter_payload(chapters, index, content):
    entry = chapters[index - 1]
    name = chapter_name(entry, index)
    return dict(index=index, name=name, url=entry.get("url", ""), downloaded=True,
                **chapter_text(name, content), images=entry.get("images") or {}, total=len(chapters),
                prev=index - 1 if index > 1 else None, next=index + 1 if index < len(chapters) else None)


def chapter_urls(chapters):
    """Keep ordinals even if an old catalog has a damaged or empty row."""
    return tuple(entry["url"] if isinstance(entry, dict) and isinstance(entry.get("url"), str)
                 else "" for entry in chapters)


@lru_cache(maxsize=16)
def ambiguous_cache_keys(urls):
    # Legacy cache filenames drop URL prefixes and replace punctuation. A unique
    # full URL can therefore still open a different chapter's file.
    seen = set()
    ambiguous = set()
    for url in urls:
        if url:
            key = cache_key_of(url)
            if key in seen:
                ambiguous.add(key)
            seen.add(key)
    return frozenset(ambiguous)


def local_chapter(directory, chapters, index, *, urls=None, ambiguous=None):
    urls = chapter_urls(chapters) if urls is None else urls
    url = urls[index - 1]
    if ambiguous is None:
        ambiguous = ambiguous_cache_keys(urls)
    if not url or cache_key_of(url) in ambiguous:
        return None
    try:
        body = (Path(directory) / (cache_key_of(url) + ".cache")).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        return None
    if not body.strip():
        return None
    ch = chapter_payload(chapters, index, body)
    return ch, visible_lines(ch)


def visible_lines(ch):
    lines = (line.strip() for line in ch["content"].split("\n"))
    return [line for line in lines if line][int(ch["skip_title"]):]


def around(lines, p, start, end):
    left = lines[p][max(0, start - CONTEXT):start]
    right = lines[p][end:end + CONTEXT]
    if p and len(left) < CONTEXT:
        left = (lines[p - 1][-CONTEXT:] + "\n" + left)[-CONTEXT:]
    if p + 1 < len(lines) and len(right) < CONTEXT:
        right = (right + "\n" + lines[p + 1][:CONTEXT])[:CONTEXT]
    return left, right


def location(ch, lines, p, start, end):
    before, after = around(lines, p, start, end)
    return dict(url=ch["url"], title=ch["name"], index=ch["index"], revision=ch["revision"],
                paragraph=p, start=start, quote=lines[p][start:end], before=before, after=after)


def search(directory, chapters, query, cursor="", han="original", *, aliases=()):
    if not isinstance(query, str) or not isinstance(cursor, str) or not isinstance(han, str):
        raise LocationError("查找条件格式无效")
    if not aliases:
        query = query.strip()
    if not query.strip() or len(query) > MAX_QUERY or any(0xd800 <= ord(c) <= 0xdfff for c in query):
        raise LocationError("请输入 1 至 120 个字符")
    urls = chapter_urls(chapters)
    transform = None
    signature = query
    if han != "original":
        if han not in han_display.PREFIX:
            raise LocationError("未知的字形选项")
        try:
            transform = han_display.converter(han)
        except (ImportError, OSError) as exc:
            raise LocationError("字形词典暂时不可用，可切回原文查找", 503) from exc
        signature = f"han:{han}\0{query}"
    try:
        names = novel_name_aliases.DisplayNames(aliases)
    except ValueError as exc:
        raise LocationError(str(exc)) from exc
    if names.rules:
        signature = f"names:{names.signature}\0{signature}"
    edition = digest("\0".join((signature, *urls)))[:24]
    pattern = re.compile(re.escape(query), re.IGNORECASE)
    return scan_local_text(directory, chapters, urls, edition, cursor, pattern, transform=transform,
                           names=names if names.rules else None)


def _match_spans(pattern, line, offset, group, transform, names):
    if names:
        displayed, segments = names.project(line, transform)
    else:
        displayed, segments = transform(line) if transform else line, ()
    if displayed == line and not segments:
        for match in pattern.finditer(line, offset):
            yield match.span(group)
        return
    # Both streams are ordered in original coordinates, including overlapping hits.
    raw = (m.span(group) for m in pattern.finditer(line))
    shown = (m.span(group) for m in pattern.finditer(displayed))
    if segments:
        projected = ((novel_name_aliases.source_position(segments, a),
                      novel_name_aliases.source_position(segments, b, end=True)) for a, b in shown)
        yield from _alias_hits(raw, projected, offset)
        return
    previous = None
    for span in heapq.merge(raw, shown):
        if span[0] >= offset and span != previous:
            yield span
        previous = span


def _alias_hits(raw, shown, offset):
    # A shared syllable in two names (e.g. 林峰 → 林工) is one reading location.
    # Prefer the displayed hit's complete source name over a raw submatch inside it.
    current = next(raw, None)
    previous = None
    covered_end = -1
    for start, end in shown:
        if (start, end) == previous:
            continue
        while current is not None and current[0] < start:
            if current[0] >= offset and current[1] > covered_end:
                yield current
            current = next(raw, None)
        previous = start, end
        covered_end = end  # displayed occurrences and their source endpoints are ordered
        if start >= offset:
            yield previous
    while current is not None:
        if current[0] >= offset and current[1] > covered_end:
            yield current
        current = next(raw, None)


def scan_local_text(directory, chapters, urls, edition, cursor, pattern, match_group=0, *, transform=None, names=None):
    """Page through cached text in TOC order. Cursors bind the query, edition and TOC."""
    idx, paragraph, start, revision = 1, 0, 0, "-"
    resume_end = 0
    if cursor:
        match = re.fullmatch(r"([0-9a-f]{24}):(\d{1,8}):(\d{1,8}):(\d{1,10}):(-|[0-9a-f]{64})(?::(\d{1,10}))?", cursor)
        if not match or match[1] != edition:
            raise LocationError("查找条件或目录已变化，请重新查找", 409)
        idx, paragraph, start = map(int, match.group(2, 3, 4))
        revision = match[5]
        resume_end = int(match[6] or 0)
        if not 1 <= idx <= len(chapters):
            raise LocationError("翻页位置无效")
    ambiguous = ambiguous_cache_keys(urls)
    hits, missing, scanned = [], 0, 0
    next_cursor = None
    for i in range(idx, min(len(chapters) + 1, idx + PAGE_CHAPTERS)):
        page = local_chapter(directory, chapters, i, urls=urls, ambiguous=ambiguous)
        if i == idx and revision != "-" and (not page or page[0]["revision"] != revision):
            raise LocationError("查找中的正文已变化，请重新查找", 409)
        if page:
            ch, lines = page
            first = paragraph if i == idx else 0
            for p in range(first, len(lines)):
                if lines[p] in ch["images"]:
                    continue
                offset = start if p == first and i == idx else 0
                for at, end in _match_spans(pattern, lines[p], offset, match_group, transform, names):
                    if i == idx and p == paragraph and at == start and end < resume_end:
                        continue
                    if len(hits) == PAGE_HITS:
                        next_cursor = f"{edition}:{i}:{p}:{at}:{ch['revision']}"
                        if names:
                            next_cursor += f":{end}"
                        return dict(items=hits, next=next_cursor, searched=scanned, missing=missing, total=len(chapters))
                    hits.append(location(ch, lines, p, at, end))
        else:
            missing += 1
        scanned += 1
    if idx + PAGE_CHAPTERS <= len(chapters):
        next_cursor = f"{edition}:{idx + PAGE_CHAPTERS}:0:0:-"
    return dict(items=hits, next=next_cursor, searched=scanned, missing=missing, total=len(chapters))


def resolve(directory, chapters, anchor, cursor=""):
    if not isinstance(anchor, dict) or not isinstance(anchor.get("url"), str) or not anchor["url"]:
        raise LocationError("章节标识缺失")
    urls = chapter_urls(chapters)
    indexes = [i for i, url in enumerate(urls, 1) if url == anchor["url"]]
    if len(indexes) != 1:
        raise LocationError("章节已移除或标识重复，请从目录重新选择", 409)
    ambiguous = ambiguous_cache_keys(urls)
    if cache_key_of(anchor["url"]) in ambiguous:
        raise LocationError("多个目录项共用同一份本地正文，无法确认原章节", 409)
    page = local_chapter(directory, chapters, indexes[0], urls=urls, ambiguous=ambiguous)
    if not page:
        raise LocationError("本章正文当前未保存在本机", 409)
    offset = 0
    if cursor:
        match = re.fullmatch(r"([0-9a-f]{64}):(\d{1,10})", cursor) if isinstance(cursor, str) else None
        if not match or match[1] != page[0]["revision"]:
            raise LocationError("候选位置已变化，请重新打开书签", 409)
        offset = int(match[2])
    ch, choices, count = resolve_in_chapter(page, anchor, offset)
    if offset and (offset >= count or not choices):
        raise LocationError("候选位置无效，请重新打开书签", 409)
    return ch, choices, count


def resolve_in_chapter(page, anchor, offset=0):
    ch, lines = page
    p, start = anchor.get("paragraph"), anchor.get("start", 0)
    if type(p) is not int or type(start) is not int or min(p, start) < 0:
        raise LocationError("段落位置无效")
    quote = anchor.get("quote")
    if quote is not None and (not isinstance(quote, str) or not 1 <= len(quote) <= MAX_SOURCE_QUOTE):
        raise LocationError("摘录长度无效")
    if anchor.get("revision") == ch["revision"] and p < len(lines) and lines[p] not in ch["images"]:
        excerpt = quote or lines[p][start:start + 72]
        if excerpt and lines[p].startswith(excerpt, start):
            return ch, [location(ch, lines, p, start, start + len(excerpt))], 1
    if not quote:
        raise LocationError("当前段落已变化，请重新打开章节后保存", 409)
    before, after = anchor.get("before", ""), anchor.get("after", "")
    if not all(isinstance(s, str) and len(s) <= CONTEXT for s in (before, after)):
        raise LocationError("摘录上下文无效")
    best, candidates, count = -1, [], 0
    for n, line in enumerate(lines):
        if line in ch["images"]:
            continue
        at = line.find(quote)
        while at >= 0:
            end = at + len(quote)
            left, right = around(lines, n, at, end)
            score = int(bool(before) and left.endswith(before)) + int(bool(after) and right.startswith(after))
            if score > best:
                best, candidates, count = score, [], 0
            if score == best:
                count += 1
                if count > offset and len(candidates) < PAGE_HITS:
                    candidates.append(location(ch, lines, n, at, end))
            at = line.find(quote, at + 1)
    if not count:
        raise LocationError("原摘录已变化，请重新查找正文", 409)
    return ch, candidates, count
