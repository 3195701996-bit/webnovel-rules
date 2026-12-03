"""Read publisher-supplied RSS and Atom text without loading linked pages or images."""
import hashlib
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin, urlsplit

import requests
from lxml import etree, html

from . import opds
from .opds import address, resource
from .urlsec import DNSResolveUnavailable, PinUnavailable

ATOM = opds.ATOM
DC = "{http://purl.org/dc/elements/1.1/}"
CONTENT = "{http://purl.org/rss/1.0/modules/content/}encoded"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"
RSS1 = "{http://purl.org/rss/1.0/}"
_BLOCK = {
    "address", "article", "aside", "blockquote", "dd", "div", "dl", "dt", "figcaption",
    "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "ol", "p", "pre", "section", "table", "tr", "ul",
}
_SKIP = {"script", "style", "noscript", "template", "form", "iframe", "object", "svg", "audio", "video"}


class FeedUnavailable(Exception):
    """Reader-facing fetch or feed format error."""


class ExcludedReadership(FeedUnavailable):
    """The document declares a readership outside this catalog."""


EXCLUDED_CHANNEL = "发布方将此订阅标为低龄读物"


class FeedEntries(list):
    """Accepted rows, plus identities explicitly withheld in this publisher snapshot."""

    def __init__(self, accepted, withheld_ids):
        super().__init__(accepted)
        self.withheld_ids = withheld_ids


def normalized_public_url(value, label):
    if not isinstance(value, str) or len(value) > 4096 or not address("", value):
        raise ValueError(f"请输入有效的公网 HTTP 或 HTTPS {label}")
    parts = urlsplit(value.strip())
    try:
        port = parts.port
    except ValueError:
        raise ValueError(f"{label}端口无效") from None
    host = parts.hostname.lower()
    if ":" in host:
        host = f"[{host}]"
    if port is not None and port != (443 if parts.scheme == "https" else 80):
        host += f":{port}"
    return parts._replace(netloc=host, path=parts.path or "/", fragment="").geturl()


def subscription_url(value):
    return normalized_public_url(value, "订阅地址")


def markup_text(root):
    parts = []
    blocks = []

    def flush(literal=False):
        text = "".join(parts)
        parts.clear()
        if literal:
            text = text.strip("\n")
        else:
            text = re.sub(r"[ \t]*\n[ \t]*", "\n", text)
            text = re.sub(r"\n{3,}", "\n\n", text).strip()
        if text:
            blocks.append(text)

    def append(value, literal):
        if value:
            parts.append(value if literal else re.sub(r"\s+", " ", value))

    def visit(node, literal=False):
        if not isinstance(node.tag, str):
            return
        tag = etree.QName(node).localname.lower() if node.tag.startswith("{") else node.tag.lower()
        if tag in _SKIP:
            return
        pre = tag == "pre" and not literal
        if pre:
            flush()
        keep = literal or pre
        block = tag in _BLOCK and not keep
        if block:
            parts.append("\n\n")
        elif tag == "br":
            parts.append("\n")
        append(node.text, keep)
        for child in node:
            visit(child, keep)
            append(child.tail, keep)
        if pre:
            flush(literal=True)
        elif block:
            parts.append("\n\n")

    visit(root)
    flush()
    return "\n\n".join(blocks)


def _content(node, kind):
    if node is None:
        return ""
    if len(node) and kind in ("html", "xhtml"):
        return markup_text(node)
    value = (node.text or "").strip()
    if kind == "html" and value:
        try:
            return markup_text(html.fragment_fromstring(value, create_parent="div"))
        except (ValueError, etree.ParserError):
            return value
    return value if kind in ("text", "text/plain") else ""


def _iso(raw):
    if not raw:
        return ""
    try:
        try:
            result = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except ValueError:
            result = parsedate_to_datetime(raw.strip())
        return (result if result.tzinfo else result.replace(tzinfo=timezone.utc)).astimezone(
            timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    except (ValueError, TypeError, OverflowError):
        return ""


def _atom_text(entry, key):
    node = entry.find(ATOM + key)
    if node is None or node.get("src"):
        return ""
    kind = node.get("type", "text").split(";", 1)[0].lower()
    return _content(node, {"text/html": "html", "application/xhtml+xml": "xhtml"}.get(kind, kind))


def _enclosure(node, ns, base):
    atom = ns == ATOM
    for item in node.findall(ns + ("link" if atom else "enclosure")):
        if atom and item.get("rel") != "enclosure":
            continue
        url = address(item.base or base, item.get("href" if atom else "url"))
        if not url or len(url) > 4096 or opds.excluded_official_edition(url):
            continue
        mime = item.get("type", "").partition(";")[0].strip().lower()
        fmt = {"audio/mpeg": "mp3", "audio/mp3": "mp3", "audio/mp4": "m4b",
               "audio/x-m4b": "m4b", "audio/x-m4a": "m4b"}.get(mime)
        if not fmt and mime in ("", "application/octet-stream"):
            fmt = urlsplit(url).path.lower().rsplit(".", 1)[-1]
        if fmt not in ("mp3", "m4b"):
            continue
        length = item.get("length", "").strip()
        size = int(length) if re.fullmatch(r"[0-9]{1,18}", length) else 0
        return {"url": url, "format": fmt, "size": size or None}
    return None


def _entry(node, ns, base, feed_author, withheld_ids):
    if ns == ATOM:
        link = ""
        for child in node.findall(ATOM + "link"):
            if child.get("rel", "alternate") == "alternate":
                href = address(child.base or base, child.get("href"))
                if href and (not link or child.get("type") in ("text/html", "application/xhtml+xml")):
                    link = href
                    if child.get("type") in ("text/html", "application/xhtml+xml"):
                        break
        author = node.findtext(ATOM + "author/" + ATOM + "name") or feed_author
        published = _iso(node.findtext(ATOM + "published")) or _iso(node.findtext(ATOM + "updated"))
        identity = node.findtext(ATOM + "id")
    else:
        loc = node.find(ns + "link")
        guid = node.find(ns + "guid")
        link = address(loc.base or base, loc.text) if loc is not None else ""
        if (not link and guid is not None and guid.get("isPermaLink", "true").casefold() == "true"
                and (guid.text or "").strip().startswith(("http://", "https://"))):
            link = address("", guid.text)
        author = node.findtext(DC + "creator") or node.findtext(ns + "author") or ""
        published = _iso(node.findtext(ns + "pubDate")) or _iso(node.findtext(DC + "date"))
        identity = node.findtext(ns + "guid") or node.get(RDF + "about") or node.findtext(DC + "identifier")
    identity = (identity or "").strip()
    fingerprint = identity or link
    withheld = (opds.excluded_syndication_content(node) or opds.excluded_official_edition(link)
                or opds.excluded_official_edition(identity))
    # For a withheld entry only compute the existing cache key. Most publishers
    # supply a GUID or link, so we need not process its title or body at all.
    if not withheld or not fingerprint:
        if ns == ATOM:
            title = _atom_text(node, "title")
            full = _atom_text(node, "content")
            content = full or _atom_text(node, "summary")
        else:
            title = _content(node.find(ns + "title"), "html")
            full = _content(node.find(CONTENT), "html")
            content = full or _content(node.find(ns + "description"), "html")
        enclosure = None if withheld else _enclosure(node, ns, base)
        if not (title or content or link or enclosure):
            return None
        if not fingerprint:
            fingerprint = enclosure["url"] if enclosure and not (title or content) else f"{title}\x00{published}\x00{author}\x00{content}"
    eid = hashlib.sha256(fingerprint.encode()).hexdigest()
    if withheld:
        withheld_ids.add(eid)
        return None
    row = {"id": eid, "title": " ".join(title.split()) or "无标题文章",
           "catalog_id": identity if identity.lower().startswith(("https://", "http://")) else "",
           "author": " ".join(author.split()), "published": published, "link": link, "text": content,
           "feed_kind": "content" if full else ("summary" if content else "link")}
    if enclosure:
        row["enclosure"] = enclosure
    return row


def _rdf_items(root, channel):
    # RSS 1.0 puts membership/order in rdf:Seq, independently of XML sibling order.
    nodes = root.findall(RSS1 + "item")
    sequence = channel.find(RSS1 + "items/" + RDF + "Seq")
    if sequence is None:
        if len(root.findall(RSS1 + "channel")) > 1:
            raise FeedUnavailable("订阅包含多个频道，缺少当前频道的文章清单")
        return nodes
    items = {}
    for node in nodes:
        ref = node.get(RDF + "about")
        if ref:
            items.setdefault(urljoin(node.base, ref), node)
    selected = []
    for member in sequence.findall(RDF + "li"):
        ref = member.get(RDF + "resource")
        if ref:
            node = items.pop(urljoin(member.base, ref), None)
            if node is not None:
                selected.append(node)
    return selected


def parse(data, base):
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False)
    try:
        root = etree.fromstring(data, parser, base_url=base)
    except (etree.XMLSyntaxError, ValueError):
        raise FeedUnavailable("此地址没有返回有效的 RSS 或 Atom 订阅") from None
    if root.getroottree().docinfo.doctype:
        raise FeedUnavailable("订阅文档包含不支持的 DTD 声明")
    if root.tag == ATOM + "feed":
        channel = root
        ns = ATOM
        nodes = root.findall(ATOM + "entry")
    elif root.tag == "rss" and root.find("channel") is not None:
        channel = root.find("channel")
        ns = ""
        nodes = channel.findall("item")
    elif root.tag == RDF + "RDF" and root.find(RSS1 + "channel") is not None:
        channel = root.find(RSS1 + "channel")
        ns = RSS1
    else:
        raise FeedUnavailable("请使用 RSS 或 Atom 订阅地址")
    if opds.excluded_syndication_content(channel):
        raise ExcludedReadership(EXCLUDED_CHANNEL)
    if ns == RSS1:
        nodes = _rdf_items(root, channel)
    if len(nodes) > 2000:
        raise FeedUnavailable("单次订阅超过 2000 篇，请使用出版方的分页订阅地址")
    title = _atom_text(channel, "title") if ns == ATOM else _content(channel.find(ns + "title"), "html")
    author = channel.findtext(ATOM + "author/" + ATOM + "name") or ""
    entries = {}
    withheld_ids = set()
    for node in nodes:
        item = _entry(node, ns, base, author, withheld_ids)
        if item:
            entries.setdefault(item["id"], item)
    for eid in withheld_ids:
        entries.pop(eid, None)
    return " ".join(title.split()) or urlsplit(base).hostname, FeedEntries(entries.values(), withheld_ids)


def fetch(url):
    try:
        with resource(url, 5 << 20, 30) as (final, _, body):
            return parse(body.read(), final)
    except opds.CatalogUnavailable as exc:
        if "非公网" in str(exc):
            raise FeedUnavailable("订阅地址解析为非公网 IP，请检查网络或 VPN 的 DNS 规则后重试") from None
        match = re.search(r"HTTP (\d{3})", str(exc))
        if match:
            raise FeedUnavailable(f"订阅服务返回 HTTP {match[1]}，请稍后重试") from None
        raise FeedUnavailable("订阅服务暂时无法连接，请稍后重试") from None
    except (requests.RequestException, PinUnavailable, DNSResolveUnavailable, ValueError, OSError):
        raise FeedUnavailable("无法读取订阅，请检查地址或网络后重试") from None
