"""Parse a saved library query and match it against a single edition's metadata."""
import shlex
import unicodedata
from functools import lru_cache


def _fold(value):
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


@lru_cache(maxsize=256)
def _terms(query):
    # Double quotes include spaces in a phrase. Apostrophes are ordinary book-title characters.
    lexer = shlex.shlex(query.translate(str.maketrans({"“": '"', "”": '"'})), posix=True)
    lexer.whitespace_split = True
    lexer.quotes = '"'
    lexer.commenters = ""
    try:
        tokens = list(lexer)
    except ValueError as exc:
        raise ValueError("请检查搜索词的引号和转义符") from exc
    if len(tokens) > 32:
        raise ValueError("搜索词最多 32 项")
    terms = []
    for token in tokens:
        exclude = token.startswith("-")
        value = token[1:] if exclude else token
        prefix, separator, remainder = value.partition(":")
        field = prefix.casefold() if separator and prefix.casefold() in ("title", "author", "tag") else ""
        value = _fold(remainder if field else value)
        if not value:
            raise ValueError("请输入要匹配或排除的词")
        terms.append((field, value, exclude))
    return tuple(terms)


def validate_rule(data):
    if not isinstance(data, dict) or set(data) - {"q", "kind", "status"}:
        raise ValueError("书架筛选条件无效")
    q, kind, status = (data.get(key, "") for key in ("q", "kind", "status"))
    if (not isinstance(q, str) or len(q) > 512 or any(ord(c) < 32 for c in q)
            or kind not in ("", "novel", "manga")
            or status not in ("", "reading", "paused", "dropped", "unstarted")):
        raise ValueError("请检查书架的关键词、作品类型与阅读状态")
    q = q.strip()
    _terms(q)
    return dict(q=q, kind=kind, status=status)


def _values(value):
    parts = value if isinstance(value, (tuple, list)) else (value,)
    return tuple(_fold(part) for part in parts if isinstance(part, str) and part.strip())


def matches(rule, entry):
    if rule["kind"] and entry.get("kind") != rule["kind"]:
        return False
    if rule["status"] and entry.get("status") != rule["status"]:
        return False
    terms = _terms(rule["q"])
    if not terms:
        return True
    fields = {"title": _values(entry.get("title")), "author": _values(entry.get("author")),
              "tag": _values(entry.get("tags")) + _values(entry.get("personal_tags"))}
    fields[""] = fields["title"] + fields["author"] + fields["tag"]
    return all(any(value in label for label in fields[field]) != exclude for field, value, exclude in terms)
