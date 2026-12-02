"""Find exact, independently selectable lines at the edges of a chapter."""
from hashlib import sha256
import unicodedata

from .cleaner import is_chapter_heading
from .reading_time import image_markers


def line_key(line):
    return sha256(unicodedata.normalize("NFC", line.strip()).encode()).hexdigest()


def edges(lines, chapter):
    """Return (position, original line index, preceding text, following text)."""
    title = str(chapter.get("name") or "").strip()
    markers = image_markers(chapter)
    visible = [i for i, line in enumerate(lines) if line.strip()]
    if visible and (lines[visible[0]].strip().lstrip("\ufeff") == title
                    or is_chapter_heading(lines[visible[0]].strip().lstrip("\ufeff"))):
        visible.pop(0)
    body = [i for i in visible if lines[i].strip() not in markers]
    if len(body) < 2:
        return
    first = unicodedata.normalize("NFC", lines[body[0]].strip())
    if all(unicodedata.normalize("NFC", lines[i].strip()) == first for i in body[1:]):
        return
    for side, i in (("章首", body[0]), ("章末", body[-1])):
        text = lines[i].strip()
        if not 6 <= len(text) <= 320 or text == title or is_chapter_heading(text) or not any(c.isalnum() for c in text):
            continue
        offset = visible.index(i)
        before = lines[visible[offset - 1]].strip()[-140:] if offset else ""
        after = lines[visible[offset + 1]].strip()[:140] if offset + 1 < len(visible) else ""
        yield side, i, before, after


def trim_edges(raw, chapter, selections):
    """Replay reviewed boundary/text pairs, preserving every other byte and line break."""
    for side, key in selections:
        lines = raw.splitlines(keepends=True)
        for pos, index, _, _ in edges(lines, chapter):
            if pos == side and line_key(lines[index]) == key:
                del lines[index]
                raw = "".join(lines)
                break
    return raw
