"""Derive optional spoken material while keeping the ordinary reader's paragraph coordinates."""
import re
from functools import lru_cache

from . import epub_import as epub
from . import novel_locations as locations
from . import publisher_layout as publication


def _roles(node):
    return {role.removeprefix("doc-") for role in publication._semantics(node)}


def _note_lookup(archive, member, types):
    @lru_cache(maxsize=4)
    def document(path):
        root = epub._xml(archive, path, html=True)
        anchors = {}
        notes = []
        for node in root.iter():
            for name in publication._names(node):
                anchors[name] = None if name in anchors else node
            if _roles(node) & {"footnote", "endnote"}:
                notes.append(node)
        return anchors, notes

    def words(node):
        if epub._name(node) in {"script", "style", "head", "nav", ""} or "backlink" in _roles(node):
            return
        if node.text:
            yield node.text
        for child in node:
            if epub._name(child) in epub._BLOCKS:
                yield " "
            yield from words(child)
            if child.tail:
                yield child.tail

    @lru_cache(maxsize=256)
    def resolve(href):
        target, fragment = publication._optional_link(member, href)
        if types.get(target) not in {"application/xhtml+xml", "text/html"}:
            return ""
        try:
            ids, notes = document(target)
        except ValueError:
            return ""
        node = ids.get(fragment) if fragment else notes[0] if len(notes) == 1 else None
        if node is None:
            return ""
        owner = next((p for p in node.iterancestors() if _roles(p) & {"footnote", "endnote"}), node)
        return " ".join("".join(words(owner)).split())

    return resolve


class SpeechBlocks:
    """Observe the existing EPUB splitter so optional spans cannot create extra reader paragraphs."""

    def __init__(self, lookup):
        self.lookup = lookup
        self.pending = []
        self.current = []
        self.sections = []

    def append(self, role, text):
        if role == "silent" or not text:
            return
        self.pending.append((role, text))

    def enter(self, node, inherited):
        if inherited == "silent":
            return inherited
        roles = _roles(node)
        if "pagebreak" in roles:
            label = node.get("aria-label") or node.get("title")
            if label:
                self.append("page", label)
                return "silent"
            return "page"
        if "noteref" in roles:
            note = self.lookup(node.get("href", ""))
            if note:
                self.append("note", note)
                return "silent"
            return "note"
        if roles & {"footnote", "endnote", "endnotes"}:
            return "note"
        if "backlink" in roles and inherited == "note":
            return "silent"
        return inherited

    def emit(self, block):
        if isinstance(block, dict) and not block.get("decorative"):
            self.append("image", block.get("alt"))
        self.current.append(self.pending)
        self.pending = []

    def finish_section(self):
        # Empty page markers at the very end still belong to the last readable paragraph.
        if self.pending and self.current:
            self.current[-1].extend(self.pending)
        self.sections.append(self.current)
        self.pending = []
        self.current = []


def _segments(runs):
    from itertools import groupby

    result = []
    for role, parts in groupby(runs, key=lambda item: item[0]):
        text = re.sub(r"\s+", " ", "".join(part[1] for part in parts))
        if text:
            result.append({"role": role, "text": text})
    if result:
        result[0]["text"] = result[0]["text"].lstrip()
        result[-1]["text"] = result[-1]["text"].rstrip()
    return [part for part in result if part["text"]]


def _cached(lines, images):
    result = []
    for line in lines:
        if line not in images:
            result.append([{"role": "text", "text": line}])
            continue
        image = images[line]
        alt = image.get("alt", "")
        result.append([{"role": "image", "text": alt}] if alt and not image.get("decorative") else [])
    return result


def _original(directory, saved, chapter, lines):
    with publication.open_publication(directory, saved) as (archive, digest, types, _, mapping):
        match = re.fullmatch(r"urn:webnovel:local:" + digest + r":([1-9][0-9]{0,7})", chapter["url"])
        if not match:
            raise ValueError("所选章节与 EPUB 原件不一致")
        index = int(match[1]) - 1
        entry, start = mapping.source_for(archive, index)
        capture = SpeechBlocks(_note_lookup(archive, entry[0], types))
        sections = epub._spine_sections(archive, entry, mapping.toc.get(entry[0], {}), start + 1,
                                        set(), None, {}, mapping.encrypted, speech=capture)
        title, blocks, _ = sections[index - start]
        _, content = epub._chapter_cache(title, chapter["url"], blocks)
        original = locations.chapter_text(chapter["name"], content)
        if locations.visible_lines(original) != lines:
            return None
        projection = capture.sections[index - start][int(original["skip_title"]):]
        if len(projection) != len(lines):
            raise ValueError("出版朗读位置与当前段落不一致")
        return [_segments(runs) for runs in projection]


def for_chapter(directory, saved, url, revision):
    chapters = saved.get("chapters") or []
    urls = locations.chapter_urls(chapters)
    if urls.count(url) != 1:
        raise locations.LocationError("所选章节已变化，请重新打开", 409)
    read = locations.local_chapter(directory, chapters, urls.index(url) + 1, urls=urls)
    if not read:
        raise locations.LocationError("此章节没有可唯一定位的本地正文", 409)
    chapter, lines = read
    if chapter["revision"] != revision:
        raise locations.LocationError("正文已变化，请重新打开本章", 409)
    source = "cached-text"
    segments = None
    if (saved.get("local_import") or {}).get("format") == "epub":
        segments = _original(directory, saved, chapter, lines)
        if segments is not None:
            source = "publication"
    if segments is None:
        segments = _cached(lines, chapter.get("images") or {})
    return {"chapter_url": url, "revision": revision, "paragraphs": segments, "source": source}
