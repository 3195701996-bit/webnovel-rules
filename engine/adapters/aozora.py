"""Japanese fiction from Aozora Bunko's NDC 913 catalog, excluding K-classified cards."""
import gzip
import json
import pkgutil
import re
import threading
import unicodedata
from collections import OrderedDict
from functools import lru_cache
from urllib.parse import quote, unquote, urldefrag

from lxml import html

from . import BaseSourceAdapter
from .content_evidence import content_topics

SITE = "https://www.aozora.gr.jp"
PAGE_SIZE = 30
# tools/build_aozora_catalog.py retains only cards explicitly classified as 913.
_CATALOG_CLASS = ("NDC 913",)
# Normalize ordinary katakana and hiragana to the same search spelling.
_KANA = {code: code - 0x60 for code in range(0x30A1, 0x30F7)}


def _term(value):
    return "".join(unicodedata.normalize("NFKC", value).translate(_KANA).casefold().split())


@lru_cache(maxsize=1)
def _catalog():
    works = json.loads(gzip.decompress(pkgutil.get_data(__package__, "aozora_catalog.json.gz")))
    cards, articles = {}, {}
    for work in works:
        work["terms"] = tuple(_term(s) for s in (
            work["title"], work["subtitle"], work["reading"], *work["authors"], *work["translators"]) if s)
        cards[SITE + work["card"]] = work
        articles[SITE + work["article"]] = work
    return cards, articles


def is_catalog_card(book_url: str) -> bool:
    """Return whether the full official card URL is in the current offline catalog."""
    return book_url in _catalog()[0]


def _title(work):
    return "　".join(filter(None, (work["title"], work["subtitle"])))


def _image_text(node):
    alt = node.get("alt", "")
    if "gaiji" in node.get("class", "").split():
        # The official image filename is a JIS X 0213 plane-row-cell coordinate.
        match = re.fullmatch(r"([12])-(\d{1,2})-(\d{1,2})\.png", node.get("src", "").rsplit("/", 1)[-1])
        if match:
            plane, row, cell = map(int, match.groups())
            if 1 <= row <= 94 and 1 <= cell <= 94:
                encoded = (b"\x8f" if plane == 2 else b"") + bytes((0xA0 + row, 0xA0 + cell))
                try:
                    return encoded.decode("euc_jis_2004")
                except (UnicodeDecodeError, LookupError):
                    pass
    return alt


def _sections(document, title, page_url=None):
    from ..online_illustrations import ChapterPictures
    illustrations = ChapterPictures()
    # The Fetcher already decoded the original Shift_JIS bytes.
    root = html.fromstring(document.encode("utf-8"), parser=html.HTMLParser(encoding="UTF-8"))
    bodies = root.find_class("main_text")
    if len(bodies) != 1:
        raise ValueError("青空文库未返回作品正文")
    body = bodies[0]
    for node in body.xpath(".//rt | .//rp | .//script | .//style"):
        node.drop_tree()

    sections, parts, hierarchy = {}, [], {}
    heading_tags = {"h1", "h2", "h3", "h4", "h5", "h6"}
    current_key, current_name = "opening", title
    seen_keys = {current_key}
    heading_count = 0

    def flush():
        text = "\n".join(line.rstrip() for line in "".join(parts).splitlines() if line.strip()).strip()
        if text:
            sections[current_key] = (current_name, illustrations.finish(text))
        parts.clear()
        illustrations.tokens.clear()

    def visit(node):
        nonlocal current_key, current_name, heading_count
        if not isinstance(node.tag, str):
            return
        tag = node.tag
        if tag in heading_tags and (name := " ".join(node.text_content().split())):
            flush()
            level = int(tag[1])
            for depth in list(hierarchy):
                if depth >= level:
                    del hierarchy[depth]
            hierarchy[level] = name
            current_name = " · ".join(hierarchy.values())
            heading_count += 1
            anchors = node.xpath("descendant-or-self::*[@id]/@id")
            current_key = anchors[0] if anchors else f"section-{heading_count}"
            if current_key in seen_keys:
                current_key = f"section-{heading_count}-{current_key}"
            seen_keys.add(current_key)
            return
        if tag == "br":
            parts.append("\n")
            return
        if tag == "img":
            marker = illustrations.token(node, page_url)
            parts.append("\n" + marker + "\n" if marker else _image_text(node))
            return
        block = tag in ("p", "div", "li", "blockquote", "tr")
        if block:
            parts.append("\n")
        if node.text:
            parts.append(node.text)
        for child in node:
            visit(child)
            if child.tail:
                parts.append(child.tail)
        if block:
            parts.append("\n")

    visit(body)
    flush()
    if not sections:
        raise ValueError("青空文库正文为空")
    return sections


# All sections live in the same official XHTML. Chapter downloads may run on
# separate adapter instances. Share parsed files, keeping only three recent works.
_cache = OrderedDict()
_cache_lock = threading.Lock()
_work_locks = tuple(threading.Lock() for _ in range(16))


@lru_cache(maxsize=3)
def _catalog_order(key):
    works = list(_catalog()[0].values())
    if key == "catalog:translation":
        works = [work for work in works if work["translators"]]
    works.sort(key=lambda w: (_term(w["reading"]), w["card"]))
    if key != "catalog:kana":
        works.sort(key=lambda w: w["updated"], reverse=True)
    return works


class Adapter(BaseSourceAdapter):
    catalog_categories = {"catalog:updated": "按作品文件更新日期", "catalog:kana": "按书名读音",
                          "catalog:translation": "译作"}

    def _result(self, work):
        return dict(name=_title(work), author="、".join(work["authors"]), book_url=SITE + work["card"],
                    kind="日本文学", content_topics=content_topics(_CATALOG_CLASS),
                    cover="", intro=self._credit(work), source_uid=self.source["uid"],
                    source_name=self.source["bookSourceName"], update_time=work["updated"])

    def browse_catalog(self, key, page):
        if key not in self.catalog_categories or page < 1:
            return []
        start = (page - 1) * PAGE_SIZE
        return [self._result(work) for work in _catalog_order(key)[start:start + PAGE_SIZE]]

    preserve_search_text = True

    _last_toc_url = None

    def search(self, keyword, page=1):
        term = _term(keyword)
        if not term or page < 1:
            return []
        cards, _ = _catalog()
        matches = [w for w in cards.values() if any(term in item for item in w["terms"])]
        matches.sort(key=lambda w: (term != _term(w["title"]), term not in w["terms"]))
        start = (page - 1) * PAGE_SIZE
        results = []
        for work in matches[start:start + PAGE_SIZE]:
            if any(term in _term(work[k]) for k in ("title", "subtitle", "reading")):
                field = "name"
            elif any(term in _term(name) for name in work["authors"]):
                field = "author"
            else:
                field = "translator"
            results.append(dict(self._result(work), catalog_match=field))
        return results

    @staticmethod
    def _credit(work):
        return "译者：" + "、".join(work["translators"]) if work["translators"] else ""

    def _work(self, book_url):
        work = _catalog()[0].get(book_url)
        if work is None:
            raise ValueError("作品不在青空文库小说书目中")
        return work

    def get_book(self, book_url, fast=False):
        work = self._work(book_url)
        return dict(name=_title(work), author="、".join(work["authors"]), intro=self._credit(work),
                    kind="日本文学", content_topics=content_topics(_CATALOG_CLASS),
                    language="ja", update_time=work["updated"], toc_url=book_url)

    def _load(self, work, *, for_toc=False):
        url = SITE + work["article"]
        lock = _work_locks[hash(url) % len(_work_locks)]
        if not lock.acquire(timeout=self._remaining_timeout(25)):
            raise TimeoutError("青空文库正文仍在加载")
        try:
            with _cache_lock:
                if url in _cache and (not for_toc or url == self._last_toc_url):
                    _cache.move_to_end(url)
                    return _cache[url]
            sections = _sections(self._get(url, timeout=20, retries=1), _title(work), url)
            with _cache_lock:
                _cache[url] = sections
                if for_toc:
                    self._last_toc_url = url
                while len(_cache) > 3:
                    _cache.popitem(last=False)
            return sections
        finally:
            lock.release()

    def get_toc(self, book):
        work = self._work(book.book_url)
        url = SITE + work["article"]
        return [dict(name=name, url=url + "#" + quote(key, safe=""))
                for key, (name, _) in self._load(work, for_toc=True).items()]

    def get_content(self, chapter_url):
        url, fragment = urldefrag(chapter_url)
        work = _catalog()[1].get(url)
        if work is None or not fragment:
            raise ValueError("无效的青空文库章节地址")
        chapter = self._load(work).get(unquote(fragment))
        if chapter is None:
            raise ValueError("该章节在青空文库正文中不存在")
        return chapter[1]
