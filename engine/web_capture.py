"""Turn a user-confirmed page or selection into an ordinary content-addressed TXT edition."""
import hashlib
import re
from dataclasses import dataclass
from email.message import Message
from io import BytesIO
from pathlib import Path
from urllib.parse import urlsplit

import requests
from lxml import etree, html

from . import opds, rss
from .local_books import import_local_novel
from .manga.base import decode_html, html_fromstring_safe
from .urlsec import DNSResolveUnavailable, PinUnavailable

LABELS = {"link": "仅链接", "article": "本页全文", "selection": "网页选段"}
LIMIT = 200_000
NO_TEXT = object()
HEADER = "网页收藏 · "
CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ud800-\udfff]")


class CaptureError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def source_url(value):
    if not isinstance(value, str) or re.search(r"[\s\\]", value.strip()) or CONTROLS.search(value):
        raise CaptureError("请输入完整的公网网页地址")
    try:
        normalized = rss.normalized_public_url(value, "网页地址")
        fragment = urlsplit(value.strip()).fragment
        # Hash-routed serials can identify distinct pages on the same HTTP path.
        return normalized + "#" + fragment if fragment.startswith(("/", "!")) else normalized
    except ValueError as exc:
        raise CaptureError(str(exc)) from None


def read_page(url, *, validate_url=None, timeout=20):
    try:
        options = {"validate_url": validate_url} if validate_url else {}
        with opds.resource(url, 3 << 20, timeout, include_charset=True, **options) as (final_url, mime, stream):
            headers = Message()
            headers["Content-Type"] = mime
            media = headers.get_content_type()
            if media not in ("text/plain", "text/html", "application/xhtml+xml"):
                raise CaptureError("此地址没有提供 HTML 或纯文本正文", 422)
            decoded = decode_html(stream.read(), headers.get_content_charset() or "")
    except CaptureError:
        raise
    except (opds.CatalogUnavailable, requests.RequestException, DNSResolveUnavailable,
            PinUnavailable, OSError, ValueError) as exc:
        raise CaptureError("无法读取来源网页，请检查地址或网络后重试，也可以只存链接", 502) from exc
    return final_url, media, decoded


def article_content(root):
    title = " ".join(root.xpath("string(//title)").split())
    for node in root.xpath("//title|//nav|//aside|//footer|//button|//header[not(ancestor::article)]|"
                           "//*[@hidden or @aria-hidden='true']"):
        node.drop_tree()
    for anchor in root.xpath("//a[starts-with(@href, '#') and contains(concat(' ', normalize-space(@class), ' '), ' headerlink ')]"):
        if anchor.text_content().strip() in {"¶", "#", "§", "🔗"}:
            anchor.drop_tree()
    sections = root.xpath("//article[not(ancestor::article)]")
    if not sections:
        main = root.xpath("//main|//*[@role='main']")
        sections = main[:1] or [root]
    return title, "\n\n".join(rss.markup_text(node) for node in sections)


def _article(url):
    _, media, decoded = read_page(url)
    if media == "text/plain":
        return "", decoded
    try:
        return article_content(html_fromstring_safe(html, decoded).getroottree().getroot())
    except (ValueError, etree.ParserError):
        raise CaptureError("未找到可保存的网页正文", 422) from None


@dataclass(frozen=True)
class Capture:
    url: str
    title: str
    scope: str
    text: str

    def document(self):
        return (f"{HEADER}{LABELS[self.scope]}\n来源：{self.url}\n标题：{self.title}\n\n"
                + self.text + "\n").encode("utf-8")

    @property
    def revision(self):
        return hashlib.sha256(self.document()).hexdigest()

    def import_book(self, books):
        filename = re.sub(r'[<>:"/\\|?*]', "_", self.title)[:80] + ".txt"
        return import_local_novel(books, filename, BytesIO(self.document()), display_title=self.title,
                                  tag_source="web:" + urlsplit(self.url).hostname, tag_type="web")


def prepare(url, title, scope, text=NO_TEXT, *, fetch=False):
    if not isinstance(scope, str) or scope not in LABELS:
        raise CaptureError("请选择仅链接、本页全文或网页选段")
    url = source_url(url)
    supplied = text is not NO_TEXT
    if not supplied:
        text = ""
    if not isinstance(title, str) or CONTROLS.search(title) or len(title) > 300:
        raise CaptureError("标题须为 300 字以内的文字")
    if not isinstance(text, str) or CONTROLS.search(text):
        raise CaptureError("正文包含无效字符")
    if scope == "link" and text:
        raise CaptureError("仅链接范围不能包含正文")
    if scope == "article" and not supplied and fetch:
        page_title, text = _article(url)
        title = title or page_title[:300]
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if scope != "link" and not text:
        raise CaptureError("没有可保存的正文，请重新选段或选择仅链接", 422)
    if len(text) > LIMIT or CONTROLS.search(text):
        raise CaptureError("正文须为 20 万字以内的有效文本，请缩小选择范围", 422)
    return Capture(url, " ".join(title.split()) or urlsplit(url).hostname, scope, text)


def provenance(original):
    """Read the bounded source header from the original, including restored local imports."""
    if original.parent.is_symlink() or original.is_symlink() or not original.is_file():
        return None
    try:
        with original.open("rb") as stream:
            first = stream.readline(80).decode().rstrip("\n")
            if first not in (HEADER + label for label in LABELS.values()):
                return None
            line = stream.readline(16400).decode()
        if line.startswith("来源：") and line.endswith("\n"):
            return {"url": source_url(line[3:-1]), "label": first[len(HEADER):]}
    except (ValueError, OSError):
        pass
    return None


def previous(books, capture):
    key = "local_" + capture.revision
    exact = False
    count = 0
    for file in Path(books).glob("local_*/original.txt"):
        if not (file.parent / "_state.json").is_file():
            continue
        info = provenance(file)
        if info and info["url"] == capture.url:
            count += 1
            exact |= file.parent.name == key
    return exact, count
