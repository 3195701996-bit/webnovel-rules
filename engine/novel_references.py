"""Portable paragraph references. Reading a reference never fetches sources or saves progress."""
import base64
import hashlib
import json
import re
from functools import lru_cache

from engine import novel_locations as loc
from engine.app_utils import cache_key_of

PREFIX = "wnref:1:"
QUOTE_LENGTH = 72
HEX = re.compile(r"[a-f0-9]{64}")
MAX_REFERENCE = 2048


class OtherEdition(loc.LocationError):
    def __init__(self, quote):
        super().__init__("引用来自另一个作品版本，要在当前书的已下载正文中查找吗？", 409)
        self.quote = quote


def _integer(value):
    return type(value) is int and 0 <= value < 10**10


def _encode(fields):
    raw = json.dumps(fields, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    payload = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    check = hashlib.sha256(raw).hexdigest()[:16]
    return f"{PREFIX}{payload}.{check}"


def _decode(reference):
    invalid = loc.LocationError("段落引用不完整或格式无法识别，请重新复制")
    if not isinstance(reference, str) or len(reference) > MAX_REFERENCE or not reference.startswith(PREFIX):
        raise invalid
    match = re.fullmatch(r"([A-Za-z0-9_-]+)\.([a-f0-9]{16})", reference[len(PREFIX):])
    if not match:
        raise invalid
    try:
        payload = match[1]
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        if hashlib.sha256(raw).hexdigest()[:16] != match[2]:
            raise invalid
        fields = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise invalid from None
    if not isinstance(fields, dict) or set(fields) != {"book", "chapter", "revision", "paragraph", "start", "quote"}:
        raise invalid
    quote = fields["quote"]
    if (not all(isinstance(fields[k], str) and HEX.fullmatch(fields[k]) for k in ("book", "chapter", "revision"))
            or not all(_integer(fields[k]) for k in ("paragraph", "start"))
            or not isinstance(quote, str) or not 1 <= len(quote) <= QUOTE_LENGTH
            or any(c in "\n\r" or 0xd800 <= ord(c) <= 0xdfff for c in quote)):
        raise invalid
    return fields


@lru_cache(maxsize=8)
def _catalog(urls):
    ambiguous = loc.ambiguous_cache_keys(urls)
    ordinals = {loc.digest(url): i for i, url in enumerate(urls, 1)
                if url and cache_key_of(url) not in ambiguous}
    signature = loc.digest(json.dumps(urls, ensure_ascii=False, separators=(",", ":")))
    return ordinals, signature


def create(directory, chapters, book_key, anchor):
    if not isinstance(anchor, dict):
        raise loc.LocationError("缺少正文段落")
    url = anchor.get("url")
    paragraph, start = anchor.get("paragraph"), anchor.get("start", 0)
    if not isinstance(url, str) or not url or not _integer(paragraph) or not _integer(start):
        raise loc.LocationError("章节或段落位置无效")
    urls = loc.chapter_urls(chapters)
    if url not in urls:
        raise loc.LocationError("所选章节已从目录移除，请重新选择", 409)
    chapter_id = loc.digest(url)
    ordinal = _catalog(urls)[0].get(chapter_id)
    page = loc.local_chapter(directory, chapters, ordinal, urls=urls) if ordinal else None
    if not page:
        raise loc.LocationError("无法唯一定位这章的本地正文，请重新选择", 409)
    chapter, lines = page
    if chapter["revision"] != anchor.get("revision"):
        raise loc.LocationError("章节已修订，请重新选择要引用的段落", 409)
    if paragraph >= len(lines) or lines[paragraph] in chapter["images"] or start >= len(lines[paragraph]):
        raise loc.LocationError("请选择有正文的段落")
    quote = lines[paragraph][start:start + QUOTE_LENGTH]
    fields = dict(book=loc.digest(book_key), chapter=chapter_id, revision=chapter["revision"],
                  paragraph=paragraph, start=start, quote=quote)
    return dict(reference=_encode(fields), title=chapter["name"], paragraph=paragraph, quote=quote)


def resolve(directory, chapters, book_key, reference, cursor="", confirm_other_edition=False):
    fields = _decode(reference)
    if type(confirm_other_edition) is not bool or not isinstance(cursor, str):
        raise loc.LocationError("查找选项无效")
    current_book = loc.digest(book_key)
    same_book = current_book == fields["book"]
    if not same_book and not confirm_other_edition:
        raise OtherEdition(fields["quote"])
    urls = loc.chapter_urls(chapters)
    ordinals, catalog_signature = _catalog(urls)
    ambiguous = loc.ambiguous_cache_keys(urls)
    quote = fields["quote"]
    if same_book and not cursor and (idx := ordinals.get(fields["chapter"])):
        page = loc.local_chapter(directory, chapters, idx, urls=urls, ambiguous=ambiguous)
        if page and page[0]["revision"] == fields["revision"]:
            ch, lines = page
            p, at = fields["paragraph"], fields["start"]
            if p < len(lines) and lines[p] not in ch["images"] and lines[p].startswith(quote, at):
                item = loc.location(ch, lines, p, at, at + len(quote))
                return dict(mode="exact", quote=quote, items=[item], next="", missing=0)

    signature = loc.digest(reference + current_book + catalog_signature)[:24]
    # Look ahead so two occurrences sharing characters remain individually selectable.
    pattern = re.compile("(?=(" + re.escape(quote) + "))")
    result = loc.scan_local_text(directory, chapters, urls, signature, cursor, pattern, match_group=1)
    return dict(mode="matches", quote=quote, items=result["items"], next=result["next"] or "", missing=result["missing"])
