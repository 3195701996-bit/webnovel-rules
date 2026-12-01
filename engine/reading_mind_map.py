"""Build a local reading map with a verifiable passage behind each connection."""

from collections import Counter
import re
import unicodedata

from engine import annotation_topics, novel_annotations, novel_locations as loc, novel_recap
from engine.novel_annotations import edition_id
from engine.reading_time import image_markers

PAGE = 50
MAX_CHAPTERS = 24
MAX_TOPICS = 8
QUOTE = 96
# Typographically marked concepts are useful across scripts and need no dictionary.
NAMED = re.compile(r"《([^《》\n]{1,32})》|【([^【】\n]{1,32})】|\*\*([^*\n]{1,32})\*\*")
DEFINED = re.compile(r"^([\u3400-\u9fff]{2,12})(?=是指|指的是|[：:])")
PROPER_NAME = re.compile(r"\b[A-Z][a-z]+(?:[ -][A-Z][a-z]+){1,2}\b|\b[A-Z]{2,8}\b")
HEADING = re.compile(r"^(?:#{1,6}\s+|第[\d一二三四五六七八九十百]+[节節部幕场場]\s*)")


def _title(state):
    return (state.get("book") or {}).get("name") or "未命名作品"


def catalog(directory, state, page, query):
    try:
        page = int(page)
    except (ValueError, TypeError):
        raise loc.LocationError("请输入有效的目录页码") from None
    if page < 1 or len(query) > 120:
        raise loc.LocationError("目录页码或搜索词超出范围")
    query = query.strip().casefold()
    urls = loc.chapter_urls(state["chapters"])
    counts = Counter(urls)
    rows, total = [], 0
    for index, url in enumerate(urls, 1):
        if not url or counts[url] != 1:
            continue
        name = loc.chapter_name(state["chapters"][index - 1], index)
        if query in name.casefold():
            if (page - 1) * PAGE <= total < page * PAGE:
                rows.append(dict(url=url, index=index, title=name))
            total += 1
    return dict(
        edition=edition_id(directory.name, state),
        title=_title(state),
        page=page,
        pages=(total + PAGE - 1) // PAGE,
        total=total,
        items=rows,
    )


def _passage(ch, lines, paragraph, at, edition):
    line = lines[paragraph]
    start = min(max(0, at - 16), max(0, len(line) - QUOTE))
    end = min(len(line), start + QUOTE)
    anchor = loc.location(ch, lines, paragraph, start, end)
    anchor["map_edition"] = edition
    ident = loc.digest(f"{edition}\0{ch['url']}\0{ch['revision']}\0{paragraph}\0{start}")
    return dict(id=ident, label=anchor["quote"], anchor=anchor, topics=[])


def _named_terms(line):
    for match in NAMED.finditer(line):
        yield match[match.lastindex].strip(), match.start(match.lastindex)
    if definition := DEFINED.match(line):
        yield definition[1], definition.start(1)
    for match in PROPER_NAME.finditer(line):
        yield match[0], match.start()


def _word_char(char):
    # A Han character can adjoin a Latin name in bilingual prose without
    # forming a single word. Accents and combining marks belong to the name.
    return (
        char.isdecimal()
        or unicodedata.category(char).startswith("M")
        or unicodedata.name(char, "").startswith(("LATIN ", "GREEK ", "CYRILLIC "))
    )


def _requested_terms(line, patterns):
    for label, pattern in patterns:
        for match in pattern.finditer(line):
            start, end = match.span()
            if start and _word_char(label[0]) and _word_char(line[start - 1]):
                continue
            if end < len(line) and _word_char(label[-1]) and _word_char(line[end]):
                continue
            yield label, start
            break


def _chapter_map(ch, lines, markers, edition, patterns, notes):
    # Retain short quotations only. The rest of this chapter can be released
    # before opening the next one, even for a multi-volume selection.
    paragraphs = [p for p, line in enumerate(lines) if line not in markers]
    if not paragraphs:
        return None
    representatives = {paragraphs[0], paragraphs[len(paragraphs) // 2], paragraphs[-1]}
    sections = [p for p in paragraphs if HEADING.match(lines[p])]
    if sections:
        representatives.update((sections[0], sections[len(sections) // 2], sections[-1]))
    base = [_passage(ch, lines, p, 0, edition) for p in sorted(representatives)]
    examples = {}

    def remember(label, p, at):
        if not label or (label not in examples and len(examples) >= 64):
            return
        samples = examples.setdefault(label, [])
        if len(samples) < 2 and (not samples or samples[-1]["anchor"]["paragraph"] != p):
            samples.append(_passage(ch, lines, p, at, edition))

    for mark in notes:
        if mark["chapter_revision"] != ch["revision"] or not mark.get("tags"):
            continue
        p, offset = mark["start"]["paragraph"], mark["start"]["offset"]
        first_line = mark["quote"].partition("\n")[0]
        if (
            0 <= p < len(lines)
            and first_line
            and lines[p] not in markers
            and offset >= 0
            and lines[p].startswith(first_line, offset)
        ):
            for label in mark["tags"]:
                remember(label, p, offset)

    for p in paragraphs:
        line = lines[p]
        matches = _requested_terms(line, patterns) if patterns else _named_terms(line)
        for label, at in matches:
            remember(label, p, at)
    return base, examples


def build(directory, state, data):
    edition = edition_id(directory.name, state)
    if data.get("edition") != edition:
        raise loc.LocationError("本书版本已变化，请重新选择内容", 409)
    selected = data.get("chapters")
    if (
        not isinstance(selected, list)
        or not 1 <= len(selected) <= MAX_CHAPTERS
        or not all(isinstance(url, str) and 0 < len(url) <= 8192 for url in selected)
        or len(set(selected)) != len(selected)
    ):
        raise loc.LocationError("请选择 1 至 24 个不同章节")
    requested = data.get("topics", [])
    if not isinstance(requested, list) or len(requested) > MAX_TOPICS:
        raise loc.LocationError("每张导图最多指定 8 个关键词")
    labels = annotation_topics.labels(requested)
    patterns = [(label, re.compile(re.escape(label), re.IGNORECASE)) for label in labels]
    chapters = state["chapters"]
    urls = loc.chapter_urls(chapters)
    ambiguous = loc.ambiguous_cache_keys(urls)
    positions = {url: i for i, url in enumerate(urls, 1)}
    counts = Counter(urls)
    unavailable, branches, frequency = [], [], Counter()
    for url in sorted(selected, key=lambda x: positions.get(x, len(urls) + 1)):
        index = positions.get(url)
        title = loc.chapter_name(chapters[index - 1], index) if index else ""
        page = novel_recap._chapter(directory, chapters, index, urls, ambiguous) if counts[url] == 1 else None
        notes = novel_annotations.iter_items(directory, state, url) if page and not patterns else ()
        excerpts = (
            _chapter_map(*page, image_markers(chapters[index - 1]), edition, patterns, notes) if page else None
        )
        if excerpts is None:
            reason = "章节已移除或标识重复" if counts[url] != 1 else "没有可确认的本地正文"
            unavailable.append(dict(url=url, title=title, reason=reason))
            continue
        base, topics = excerpts
        branches.append((dict(url=url, index=index, title=title), base, topics))
        frequency.update(topics.keys())  # Rank by chapters, not by repeats on one page.
    if not labels:
        labels = [label for label, _ in frequency.most_common(MAX_TOPICS)]
    links = {label: [] for label in labels}
    mapped = []
    for branch, base, examples in branches:
        nodes = {item["id"]: item for item in base}
        for label in labels:
            for node in examples.get(label, ()):
                entry = nodes.setdefault(node["id"], node)
                entry["topics"].append(label)
                links[label].append(entry["id"])
        passages = sorted(nodes.values(), key=lambda n: (n["anchor"]["paragraph"], n["anchor"]["start"]))
        mapped.append(dict(branch, passages=passages))
    return dict(
        edition=edition,
        title=_title(state),
        chapters=mapped,
        topics=[dict(label=k, passages=v) for k, v in links.items()],
        unavailable=unavailable,
    )


def resolve(directory, state, anchor):
    stale = "导图所指的版本或原文已变化，请重新生成"
    edition = edition_id(directory.name, state)
    if anchor.get("map_edition") != edition:
        raise loc.LocationError(stale, 409)
    urls = loc.chapter_urls(state["chapters"])
    url = anchor.get("url")
    if not isinstance(url, str) or not url or urls.count(url) != 1:
        raise loc.LocationError(stale, 409)
    index = urls.index(url) + 1
    page = novel_recap._chapter(directory, state["chapters"], index, urls, loc.ambiguous_cache_keys(urls))
    if not page or page[0]["revision"] != anchor.get("revision"):
        raise loc.LocationError(stale, 409)
    ch, lines = page
    p, start, quote = anchor.get("paragraph"), anchor.get("start"), anchor.get("quote")
    if (
        type(p) is not int
        or type(start) is not int
        or not isinstance(quote, str)
        or not 1 <= len(quote) <= QUOTE
        or not 0 <= p < len(lines)
        or start < 0
        or lines[p] in image_markers(state["chapters"][index - 1])
        or not lines[p].startswith(quote, start)
    ):
        raise loc.LocationError(stale, 409)
    return ch, dict(loc.location(ch, lines, p, start, start + len(quote)), map_edition=edition)
