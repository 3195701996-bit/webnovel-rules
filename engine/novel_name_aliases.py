"""Literal, book-specific reading names and their original text coordinates."""
import json
import re
from bisect import bisect_right
from operator import itemgetter

MAX_RULES = 32
MAX_NAME = 80
_INVALID = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029\ud800-\udfff]")


def _name(value):
    if not isinstance(value, str) or not 1 <= len(value) <= MAX_NAME or not value.strip() or _INVALID.search(value):
        raise ValueError("名称须为 1 至 80 个字符的单行文字")
    return value


class DisplayNames:
    def __init__(self, rows):
        if not isinstance(rows, (list, tuple)) or len(rows) > MAX_RULES:
            raise ValueError("每本书最多可使用 32 条名称设置")
        rules = {}
        for row in rows:
            if not isinstance(row, dict) or row.keys() != {"source", "display"}:
                raise ValueError("每条名称设置均需包含原名和显示名")
            source, display = _name(row["source"]), _name(row["display"])
            if source in rules:
                raise ValueError("同一个原名只能设置一次")
            rules[source] = display
        self.signature = json.dumps(rules, ensure_ascii=False, sort_keys=True, separators=(",", ":")) if rules else ""
        self.rules = rules
        alternatives = sorted(rules, key=len, reverse=True)
        self.pattern = re.compile("|".join(map(re.escape, alternatives))) if rules else None

    def project(self, text, convert):
        """Build one segment per replacement. Han conversion preserves code-point counts."""
        if self.pattern is None:
            return convert(text) if convert else text, ()
        chunks, replacements = [], []
        previous = shown_length = 0
        for match in self.pattern.finditer(text):
            start, end = match.span()
            plain = text[previous:start]
            chunks.append(convert(plain) if convert and plain else plain)
            shown_length += len(plain)
            replacement = self.rules[match[0]]
            chunks.append(replacement)
            replacements.append((shown_length, shown_length + len(replacement), start, end))
            shown_length += len(replacement)
            previous = end
        if not replacements:
            return convert(text) if convert else text, ()
        tail = text[previous:]
        chunks.append(convert(tail) if convert and tail else tail)
        return "".join(chunks), replacements


def source_position(replacements, at, *, end=False):
    """A hit inside a displayed alias selects the complete source name."""
    index = bisect_right(replacements, at, key=itemgetter(0)) - 1
    if index < 0:
        return at
    shown_start, shown_end, source_start, source_end = replacements[index]
    if at == shown_start:
        return source_start
    if at < shown_end:
        return source_end if end else source_start
    return source_end + at - shown_end
