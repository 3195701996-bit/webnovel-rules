"""Count the text a novel reader actually shows. Times are whole seconds."""
from itertools import dropwhile
import re
import unicodedata

from engine.novel_locations import is_chapter_heading


# Han (including extensions and compatibility forms), Japanese syllabaries and
# Korean letters/syllables. Punctuation between these blocks is not a reading unit.
_CJK = re.compile(
    r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U0002ee5f"
    r"\U0002f800-\U0002fa1f\U00030000-\U000323af\u3005-\u3007"
    r"\u3041-\u3096\u309d-\u309f\u30a1-\u30fa\u30fc-\u30ff\u31f0-\u31ff"
    r"\uff66-\uff9d\u1100-\u11ff\u3131-\u318e\ua960-\ua97c\uac00-\ud7a3\ud7b0-\ud7fb]+"
)
# Fast path for the common Latin text case. For decomposed scripts, marks
# continue the current word; they cannot start a word of their own.
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)*")


def _word_count(span):
    if span.isascii():
        return sum(1 for _ in _WORD.finditer(span))
    inside = False
    after_quote = False
    words = 0
    for char in span:
        if char.isalnum():
            if not inside:
                words += 1
            inside = True
            after_quote = False
        elif inside and not after_quote and unicodedata.category(char).startswith("M"):
            continue
        elif inside and not after_quote and char in "'’":
            after_quote = True
        else:
            inside = after_quote = False
    return words


def count_lines(lines, image_markers=()):
    cjk = words = 0
    for line in lines:
        if line in image_markers:
            continue
        start = 0
        for run in _CJK.finditer(line):
            if start < run.start():
                words += _word_count(line[start:run.start()])
            cjk += run.end() - run.start()
            start = run.end()
        if start < len(line):
            words += _word_count(line[start:])
    return cjk, words


def image_markers(chapter):
    images = chapter.get("images")
    missing = chapter.get("unavailable_images")
    markers = set(images) if isinstance(images, dict) else set()
    if isinstance(missing, list):
        markers.update(value for value in missing if isinstance(value, str))
    return markers


def count_chapter_lines(lines, title, markers):
    nonblank = (line for raw in lines if (line := raw.strip()))
    return count_lines(dropwhile(lambda line: is_chapter_heading(line, title), nonblank), markers)


def estimate_seconds(counts, cjk_cpm, wpm):
    cjk, words = counts
    rate = cjk_cpm * wpm
    return (60 * (cjk * wpm + words * cjk_cpm) + rate - 1) // rate
