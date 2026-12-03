"""Capture a reader's explicit first-to-last chapter range with its original page boundaries."""
import hashlib
import json
import posixpath
import re
import time
from io import BytesIO
from urllib.parse import parse_qsl, unquote, urljoin, urlsplit
from zipfile import ZIP_STORED, ZipFile

from lxml import etree, html

from . import web_capture as capture
from .epub_export import EpubWriter
from .local_books import import_local_novel
from .manga.base import html_fromstring_safe

MAX_CHAPTERS = 50
MAX_PAGES = 100
MAX_SECONDS = 60
NEXT_CHAPTER = {"下一章", "下章", "下一回", "下一話", "下一话", "next chapter"}
NEXT_PAGE = {"下一页", "下一頁", "下页", "下頁", "next page"}


def _path(url):
    return posixpath.normpath(unquote(urlsplit(url).path).replace("\\", "/"))


class WorkRange:
    def __init__(self, start, end):
        self.start = capture.source_url(start)
        self.end = capture.source_url(end)
        parts = urlsplit(self.start)
        self.origin = parts.scheme, parts.netloc
        self.directory = posixpath.commonpath([posixpath.dirname(_path(self.start)),
                                               posixpath.dirname(_path(self.end))])
        shared = set(parse_qsl(parts.query)) & set(parse_qsl(urlsplit(self.end).query))
        self.parameters = ({(key, value) for key, value in shared
                            if key.casefold() not in {"page", "p", "offset", "pagenum"}}
                           if _path(self.start) == _path(self.end) else set())
        self.check(self.start)
        self.check(self.end)

    def check(self, url):
        parts = urlsplit(capture.source_url(url))
        if ((parts.scheme, parts.netloc) != self.origin
                or posixpath.commonpath([self.directory, _path(url)]) != self.directory
                or not self.parameters.issubset(parse_qsl(parts.query))):
            raise capture.CaptureError("章节链接离开了指定作品的地址范围", 422)
        if parts.fragment:
            raise capture.CaptureError("此章节使用动态网页地址，无法读取独立正文", 422)


def _links(root, base):
    pages, chapters = set(), set()
    for a in root.xpath("//a[@href][not(ancestor::aside or ancestor::*[@hidden or @aria-hidden='true'])]"):
        labels = [a.get("aria-label") or "", a.text_content(), a.get("title") or ""]
        for title in labels:
            label = " ".join(title.split()).strip(" ‹›«»←→<>❮❯").casefold()
            if label in NEXT_CHAPTER or label in NEXT_PAGE:
                href = a.get("href", "").strip()
                if href and not href.startswith("#"):
                    targets = chapters if label in NEXT_CHAPTER else pages
                    targets.add(capture.source_url(urljoin(base, href)))
                a.drop_tree()
                break
    return pages, chapters


def _single(links):
    if len(links) > 1:
        raise capture.CaptureError("页面给出了多个不同的后续地址，无法确认阅读顺序", 422)
    return next(iter(links), "")


def _revision(book):
    try:
        data = json.dumps(book, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    except (ValueError, RecursionError):
        raise capture.CaptureError("预览文本格式无效", 422) from None
    return hashlib.sha256(data).hexdigest()


def _title(value):
    if not isinstance(value, str) or len(value) > 300 or capture.CONTROLS.search(value):
        raise capture.CaptureError("请输入 300 字以内的书名")
    return " ".join(value.split())


def preview(start, end, title=""):
    scope = WorkRange(start, end)
    title = _title(title)
    rows = []
    book = {"title": title, "start_url": scope.start, "end_url": scope.end, "chapters": rows}
    url = scope.start
    visited = set()
    deadline = time.monotonic() + MAX_SECONDS
    size = fetched = 0
    work_title = ""
    reason = ""
    try:
        while url:
            if len(rows) >= MAX_CHAPTERS:
                raise capture.CaptureError("已达本次章节上限，请缩小首末章范围", 422)
            first = url
            pages, texts, adjacent = [], [], set()
            heading = ""
            end_here = first == scope.end
            while url:
                scope.check(url)
                if url in visited:
                    raise capture.CaptureError("章节导航回到了已经读取的页面", 422)
                remaining = deadline - time.monotonic()
                if fetched >= MAX_PAGES or remaining <= 0:
                    raise capture.CaptureError("已达本次读取上限，请缩小首末章范围", 422)
                final, media, decoded = capture.read_page(url, validate_url=scope.check, timeout=min(20, remaining))
                scope.check(final)
                if final in visited:
                    raise capture.CaptureError("跳转回到了已经读取的页面", 422)
                visited.update((url, final))
                fetched += 1
                pages.append(final)
                if len(pages) == 1:
                    end_here |= final == scope.end
                if media == "text/plain":
                    text = decoded.strip()
                    url = ""
                else:
                    root = html_fromstring_safe(html, decoded).getroottree().getroot()
                    source_work = " ".join(root.xpath("string(//meta[@property='og:novel:book_name']/@content)").split())
                    if source_work:
                        if work_title and source_work != work_title:
                            raise capture.CaptureError("来源网页的作品名称已改变", 422)
                        work_title = source_work
                    base = urljoin(final, root.xpath("string(//base[@href]/@href)") or final)
                    paging, following = _links(root, base)
                    adjacent.update(following)
                    heading_node = root.xpath("(//article//h1)[1]") or root.xpath("(//main//h1)[1]") or root.xpath("(//h1)[1]")
                    page_title = ""
                    if heading_node:
                        page_title = " ".join(heading_node[0].text_content().split())
                        heading_node[0].drop_tree()
                    doc_title, text = capture.article_content(root)
                    heading = heading or page_title or doc_title
                    url = _single(paging)
                    if url and (url in adjacent or (url == scope.end and not end_here)):
                        raise capture.CaptureError("分页与章节地址冲突，无法确认章节边界", 422)
                if not text or capture.CONTROLS.search(text):
                    raise capture.CaptureError("未能读取本页有效正文", 422)
                size += len(text) + 2
                if size > capture.LIMIT:
                    raise capture.CaptureError("预览正文超过 20 万字，请缩小首末章范围", 422)
                texts.append(text)
            heading = (heading or f"第 {len(rows) + 1} 章")[:300]
            rows.append({"title": heading, "url": first, "pages": pages, "text": "\n\n".join(texts)})
            if end_here:
                book["title"] = title or work_title[:300] or rows[0]["title"]
                return {"book": book, "complete": True, "reason": "", "revision": _revision(book)}
            url = _single(adjacent)
            if not url:
                raise capture.CaptureError("当前章没有可确认的下一章链接", 422)
    except (capture.CaptureError, etree.ParserError) as exc:
        reason = str(exc) if isinstance(exc, capture.CaptureError) else "无法解析章节网页"
    book["title"] = title or work_title[:300] or (rows[0]["title"] if rows else "")
    return {"book": book, "complete": False, "reason": reason + "，尚未抵达末章。", "revision": ""}


def save(books, book, revision):
    if not isinstance(book, dict) or not revision or _revision(book) != revision:
        raise capture.CaptureError("预览不完整或已改变，请重新预览", 409)
    title = _title(book.get("title"))
    scope = WorkRange(book.get("start_url"), book.get("end_url"))
    rows = book.get("chapters")
    if not title or not isinstance(rows, list) or not 0 < len(rows) <= MAX_CHAPTERS:
        raise capture.CaptureError("预览目录无效", 422)
    out = BytesIO()
    size = 0
    visited = set()
    with ZipFile(out, "w", compression=ZIP_STORED) as archive:
        # These generated bytes are also the local edition identity of existing saved ranges.
        writer = EpubWriter(archive, reproducible=True, describe_accessibility=False)
        for row in rows:
            if not isinstance(row, dict):
                raise capture.CaptureError("预览章节无效", 422)
            chapter = _title(row.get("title"))
            text, pages = row.get("text"), row.get("pages")
            if not chapter or not isinstance(text, str) or not text.strip() or capture.CONTROLS.search(text):
                raise capture.CaptureError("预览章节缺少有效正文", 422)
            if not isinstance(pages, list) or not pages or len(pages) + len(visited) > MAX_PAGES:
                raise capture.CaptureError("预览页数无效", 422)
            scope.check(row.get("url"))
            for page in pages:
                scope.check(page)
                if page in visited:
                    raise capture.CaptureError("预览含有重复页面", 422)
                visited.add(page)
            size += len(text)
            if size > capture.LIMIT:
                raise capture.CaptureError("预览正文过长", 422)
            writer.chapter(chapter, text, {}, original_url=row["url"])
        if rows[0]["url"] != scope.start or scope.end not in (rows[-1]["url"], rows[-1]["pages"][0]):
            raise capture.CaptureError("预览尚未包含首末两章", 422)
        writer.finish(revision, title, "", "")
    out.seek(0)
    return import_local_novel(books, "章节合册.epub", out, display_title=title,
                              tag_source="web:" + urlsplit(scope.start).hostname, tag_type="web")
