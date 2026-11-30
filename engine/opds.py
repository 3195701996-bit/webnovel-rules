"""Read public Atom/JSON publication catalogs and their direct acquisitions."""

import json
import re
import time
from contextlib import contextmanager
from copy import deepcopy
from tempfile import SpooledTemporaryFile
from urllib.parse import quote, urlencode, urljoin, urlsplit

from lxml import etree, html
import requests

from .netproxy import proxy_dict
from .urlsec import pin_curl_session, url_is_public, url_is_public_resolved

CATALOGS = [
    {"title": "古登堡计划", "url": "https://opds-test.pglaf.org/opds/"},
    {"title": "textos.info 西语书库", "url": "https://www.textos.info/catalogo.atom"},
    {"title": "Wolne Lektury 波兰文学", "url": "https://wolnelektury.pl/opds/"},
    {"title": "Unglue.it 开放电子书", "url": "https://unglue.it/api/opds/epub/"},
]
ACQUIRE = "http://opds-spec.org/acquisition"
FORMATS = {"application/epub+zip": "epub", "application/vnd.comicbook+zip": "cbz",
           "application/x-cbz": "cbz", "application/vnd.comicbook+cbz": "cbz", "text/plain": "txt"}
ATOM = "{http://www.w3.org/2005/Atom}"
XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"


class CatalogUnavailable(Exception):
    pass


def address(base, href):
    if not isinstance(href, str) or not href.strip():
        return ""
    try:
        url = urljoin(base, href.strip())
        parts = urlsplit(url)
        if parts.username is not None or parts.password is not None or not url_is_public(url):
            return ""
        # This HTTPS catalog still publishes absolute HTTP links to its own books.
        if parts.scheme == "http" and parts.netloc == "wolnelektury.pl" and urlsplit(base).hostname == parts.hostname:
            return parts._replace(scheme="https").geturl()
        return url
    except ValueError:
        return ""


@contextmanager
def resource(url, limit, seconds):
    deadline = time.monotonic() + seconds
    with requests.Session() as session, SpooledTemporaryFile(max_size=2 << 20) as output:
        session.trust_env = False
        session.proxies.update(proxy_dict() or {})
        for _ in range(6):
            if not address("", url):
                raise ValueError("书目和文件需要有效的公网 HTTP 或 HTTPS 地址")
            allowed, reason = url_is_public_resolved(url)
            if not allowed:
                raise CatalogUnavailable("无法连接书目地址，" + reason)
            pin_curl_session(session, url)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            with session.get(url, stream=True, allow_redirects=False,
                             timeout=(min(8, remaining), min(15, remaining))) as response:
                if response.is_redirect:
                    url = address(url, response.headers.get("Location"))
                    continue
                if response.status_code != 200:
                    raise CatalogUnavailable(f"书目服务返回 HTTP {response.status_code}")
                for block in response.iter_content(64 << 10):
                    if time.monotonic() >= deadline:
                        raise CatalogUnavailable("书目服务读取超时")
                    if output.tell() + len(block) > limit:
                        raise ValueError("书目或文件超出单次读取上限")
                    output.write(block)
                output.seek(0)
                yield url, response.headers.get("Content-Type", "").split(";")[0].strip().lower(), output
                return
        raise CatalogUnavailable("书目服务响应超时或跳转过多")


def _items(value):
    return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []


def _text(value):
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        return "、".join(filter(None, (_text(item) for item in value)))
    if isinstance(value, dict):
        if "name" in value:
            return _text(value["name"])
        for key in ("zh-CN", "zh", "en", *value):
            if isinstance(value.get(key), str) and value[key]:
                return value[key]
    return ""


def _relations(link):
    value = link.get("rel", [])
    return value.split() if isinstance(value, str) else value if isinstance(value, list) else []


def _description(markup):
    if not markup:
        return ""
    try:
        root = html.fragment_fromstring(markup, create_parent="div")
    except (ValueError, etree.ParserError):
        return ""
    for element in root.xpath(".//script|.//style|.//template"):
        element.drop_tree()
    for element in root.xpath(".//p|.//br|.//div|.//li"):
        element.tail = "\n" + (element.tail or "")
    return "\n".join(line.strip() for line in root.text_content().splitlines() if line.strip())


def _book(title, authors, links, base, languages=None, description=""):
    choices = []
    for link in links:
        rel = _relations(link)
        mime = str(link.get("type", "")).split(";")[0].strip().lower()
        fmt = FORMATS.get(mime)
        url = address(base, link.get("href"))
        if mime == "application/zip" and urlsplit(url).path.lower().endswith(".cbz"):
            fmt = "cbz"
        if not url or not fmt or not any(r in (ACQUIRE, ACQUIRE + "/open-access", ACQUIRE + "/sample") for r in rel):
            continue
        label = _text(link.get("title")) or fmt.upper()
        choice = dict(title=label, url=url, format=fmt, sample=ACQUIRE + "/sample" in rel)
        length = link.get("length")
        if isinstance(length, (int, str)) and re.fullmatch(r"[0-9]{1,15}", str(length)):
            length = int(length)
            if length:
                choice["bytes"] = length
                for unit, divisor in (("GiB", 1 << 30), ("MiB", 1 << 20), ("KiB", 1 << 10), ("B", 1)):
                    if length >= divisor:
                        choice["size_label"] = f"{length / divisor:.1f}".removesuffix(".0") + " " + unit
                        break
        choices.append(choice)
    book = dict(title=title, author=authors, files=choices)
    if isinstance(languages, str):
        languages = [languages]
    if isinstance(languages, list):
        tags = [v.strip() for v in languages if isinstance(v, str) and
                re.fullmatch(r"[a-zA-Z]{2,8}(?:-[a-zA-Z0-9]{1,8})*", v.strip())]
        if tags:
            book["languages"] = list(dict.fromkeys(tags))
    if description:
        book["description"] = description.strip()
    return book


def _nav(base, link, default=""):
    url = address(base, link.get("href"))
    if url and not link.get("templated") and "{" not in url:
        return dict(title=_text(link.get("title")) or default or url, url=url)


def _json_section(group, base, title):
    nav = []
    for link in _items(group.get("navigation")):
        entry = _nav(base, link)
        if entry:
            nav.append(entry)
    books = []
    for pub in _items(group.get("publications")):
        meta = pub.get("metadata")
        if isinstance(meta, dict):
            books.append(_book(_text(meta.get("title")) or "无题", _text(meta.get("author")),
                               _items(pub.get("links")), base, meta.get("language"),
                               _description(_text(meta.get("description")))))
    return dict(title=title, navigation=nav, books=books)


def _json_feed(root, url):
    if not isinstance(root, dict) or not isinstance(root.get("metadata"), dict) or not any(
            key in root for key in ("navigation", "groups", "publications", "catalogs")):
        raise ValueError("地址未返回 OPDS 书目")
    sections = [_json_section(root, url, "")]
    for group in _items(root.get("groups")):
        title = _text((group.get("metadata") or {}).get("title"))
        section = _json_section(group, url, title)
        for link in _items(group.get("links")):
            if "self" in _relations(link):
                item = _nav(url, link, "查看全部")
                if item:
                    section["navigation"].append(item)
        sections.append(section)
    for catalog in _items(root.get("catalogs")):
        for link in _items(catalog.get("links")):
            if "catalog" in _relations(link) and "opds" in str(link.get("type", "")):
                item = _nav(url, link, _text((catalog.get("metadata") or {}).get("title")))
                if item:
                    sections[0]["navigation"].append(item)
    facets = []
    for group in _items(root.get("facets")):
        choices = []
        for link in _items(group.get("links")):
            nav = _nav(url, link)
            if nav:
                choices.append(dict(**nav, active="self" in _relations(link)))
        if choices:
            facets.append(dict(title=_text((group.get("metadata") or {}).get("title")) or "筛选", choices=choices))
    return _text(root["metadata"].get("title")), sections, _items(root.get("links")), facets


def _atom_links(node, base):
    links = []
    for link in node.findall(ATOM + "link"):
        attrib = dict(link.attrib)
        attrib["href"] = address(urljoin(base, attrib.get(XML_BASE, "")), attrib.get("href"))
        links.append(attrib)
    return links


def _atom_feed(data, url):
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    root = etree.fromstring(data, parser)
    if root.tag not in (ATOM + "feed", ATOM + "entry") or root.getroottree().docinfo.doctype:
        raise ValueError("地址未返回 OPDS Atom 书目")
    base = urljoin(url, root.get(XML_BASE, ""))
    section = dict(title="", navigation=[], books=[])
    for entry in root.findall(ATOM + "entry") if root.tag == ATOM + "feed" else [root]:
        title = _text(entry.findtext(ATOM + "title")) or "无题"
        entry_base = base if entry is root else urljoin(base, entry.get(XML_BASE, ""))
        links = _atom_links(entry, entry_base)
        authors = "、".join(filter(None, (_text(node.text) for node in entry.findall(ATOM + "author/" + ATOM + "name"))))
        summary = entry.find(ATOM + "summary")
        if summary is None:
            summary = entry.find(ATOM + "content")
        description = ""
        if summary is not None and not summary.get("src"):
            kind = summary.get("type", "text")
            if kind in ("html", "text/html"):
                description = _description(summary.text or "")
            elif kind in ("xhtml", "application/xhtml+xml"):
                fragment = deepcopy(summary)
                for element in fragment.iter():
                    if isinstance(element.tag, str):
                        element.tag = etree.QName(element).localname
                description = _description(etree.tostring(fragment, encoding="unicode", method="html", with_tail=False))
            elif kind in ("text", "text/plain"):
                description = summary.text or ""
        languages = [node.text for ns in ("http://purl.org/dc/terms/", "http://purl.org/dc/elements/1.1/")
                     for node in entry.findall(f"{{{ns}}}language")]
        book = _book(title, authors, links, entry_base, languages, description)
        routes = [link for link in links if "atom+xml" in link.get("type", "")
                  and not any(rel in ("self", "related") or rel.startswith(ACQUIRE)
                              for rel in _relations(link))]
        if book["files"] or not routes:
            section["books"].append(book)
        for link in ([] if book["files"] else routes):
            item = _nav(entry_base, link, title)
            if item:
                section["navigation"].append(item)
    links = _atom_links(root, base)
    groups = {}
    ns = "{http://opds-spec.org/2010/catalog}"
    for link in links:
        if "http://opds-spec.org/facet" in _relations(link):
            item = _nav(base, link)
            if item:
                name = link.get(ns + "facetGroup") or "筛选"
                groups.setdefault(name, []).append(dict(**item, active=link.get(ns + "activeFacet") == "true"))
    return _text(root.findtext(ATOM + "title")), [section], links, [dict(title=k, choices=v) for k, v in groups.items()]


def read_feed(data, url):
    try:
        if data.lstrip().startswith(b"{"):
            title, sections, links, facets = _json_feed(json.loads(data), url)
        else:
            title, sections, links, facets = _atom_feed(data, url)
    except (etree.XMLSyntaxError, json.JSONDecodeError, UnicodeError, AttributeError, RecursionError) as exc:
        raise ValueError("书目文件格式有误") from exc
    pages = []
    search = ""
    for link in links:
        rel = _relations(link)
        for relation, label in (("next", "下一页"), ("previous", "上一页"), ("prev", "上一页")):
            if relation in rel:
                item = _nav(url, link, label)
                if item:
                    pages.append(item)
        href = address(url, link.get("href"))
        if "search" in rel and (search_url(href, "test") or link.get("type") == "application/opensearchdescription+xml"):
            search = href
    return dict(title=title or "在线书目", url=url, sections=sections, pages=pages, search=search, facets=facets)


def search_url(template, term):
    """Expand the search terms supported by OPDS/OpenSearch catalogs."""
    if not template or not term:
        return ""
    result = template.replace("{searchTerms}", quote(term, safe=""))
    def expand(match):
        variables = match.group(2).split(",")
        name = next((k for k in ("query", "searchTerms", "q") if k in variables), "")
        return match.group(1) + urlencode({name: term}) if name else match.group(0)
    result = re.sub(r"\{([?&])([\w,]+)\}", expand, result)
    if result == template:
        return ""
    # OpenSearch catalogs can combine free text with separate author and title fields.
    if "{" in result:
        parts = urlsplit(result)
        query = [field for field in parts.query.split("&")
                 if not re.fullmatch(r"[^={}]+=\{(?:atom:(?:author|contributor|title)|[\w:.-]+\?)\}", field)]
        result = parts._replace(query="&".join(query)).geturl()
    return result if "{" not in result and "}" not in result else ""


def search_catalog(template, term):
    direct = search_url(template, term)
    if direct:
        return direct
    if not template or "{" in template:
        raise ValueError("此书目没有可用的搜索入口")
    with resource(template, 128 << 10, 12) as (final, _, stream):
        try:
            root = etree.fromstring(stream.read(), etree.XMLParser(
                resolve_entities=False, load_dtd=False, no_network=True))
        except etree.XMLSyntaxError as exc:
            raise ValueError("无法读取书目的搜索说明") from exc
    ns = "{http://a9.com/-/spec/opensearch/1.1/}"
    if root.tag == ns + "OpenSearchDescription" and not root.getroottree().docinfo.doctype:
        for item in root.findall(ns + "Url"):
            media = item.get("type", "").split(";")[0].strip()
            if media in ("application/atom+xml", "application/opds+json"):
                target = search_url(address(final, item.get("template")), term)
                if target:
                    return target
    raise ValueError("此书目缺少可读取的搜索结果格式")
