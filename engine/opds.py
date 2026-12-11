"""Read public Atom/JSON publication catalogs and their direct acquisitions."""

import json
import math
import threading
import re
import time
import unicodedata
from contextlib import contextmanager
from copy import deepcopy
from tempfile import SpooledTemporaryFile
from urllib.parse import parse_qs, quote, unquote, urlencode, urljoin, urlsplit

from lxml import etree, html
import requests
from urllib3.exceptions import ReadTimeoutError

from . import opds_audience_data as catalog_data
from .netproxy import proxy_dict
from .opds_acquisition_aliases import unglue_redirect_source
from .opds_subjects import child_literary_form, derivative_subject, retained_subject
from .urlsec import pin_curl_session, url_is_public, url_is_public_resolved

CATALOGS = [
    {"title": "古登堡计划", "url": "https://opds-test.pglaf.org/opds/"},
    {"title": "textos.info 西语书库", "url": "https://www.textos.info/catalogo.atom"},
    {"title": "Wolne Lektury 波兰文学", "url": "https://wolnelektury.pl/opds/"},
    {"title": "Unglue.it 开放电子书", "url": "https://unglue.it/api/opds/epub/"},
]
PSE = "{http://vaemendis.net/opds-pse/ns}"
PSE_REL = "http://vaemendis.net/opds-pse/stream"
ACQUIRE = "http://opds-spec.org/acquisition"
FORMATS = {"application/epub+zip": "epub", "application/vnd.comicbook+zip": "cbz",
           "application/x-cbz": "cbz", "application/vnd.comicbook+cbz": "cbz", "text/plain": "txt"}
ATOM = "{http://www.w3.org/2005/Atom}"
XML_BASE = "{http://www.w3.org/XML/1998/namespace}base"


# Scope by the fetched feed URL, never xml:base, a book title or a claimed self link.
# Only public catalog endpoints are included (e.g. not Wolne Lektury user shelves).
_PRESET_PATHS = {
    "opds-test.pglaf.org": r"/opds/(?:|bookshelves|bookshelf_groups|loccs|subjects|search|publications|also)",
    "www.textos.info": r"/(?:catalogo|populares|novedades|autor(?:es)?|titulos?|etiquetas?|busqueda)\.atom(?:&.*)?",
    "wolnelektury.pl": r"/opds/(?:|(?:genre|kind|author|epoch|search)(?:/.*)?)",
    "unglue.it": r"/api/opds/(?:epub(?:/.*)?|kw\.[^/]+/?)",
}
# Both publisher sites serve the reviewed cards and files at the same paths.
# Edition hosts do not make a reader's shelf a preset catalog.
_WL_EDITION_HOSTS = {"wolnelektury.pl", "eink.wolnelektury.pl"}
_SCHEMA = ("http://schema.org/", "https://schema.org/")
_RSS1 = "{http://purl.org/rss/1.0/}"
_DC_AUDIENCE = "{http://purl.org/dc/terms/}audience"
_RDF_RESOURCE = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}resource"
_AUDIENCE_FIELDS = ("audience", "http://purl.org/dc/terms/audience", *(ns + "audience" for ns in _SCHEMA))
_AUDIENCE_SCHEMES = {*_AUDIENCE_FIELDS, "age-group", "readership"}
_AUDIENCE_PREFIX = re.compile(
    r"^(?:target audience|audience|readership|适读对象|適讀對象|目标读者|目標讀者|受众|受眾)\s*[:：]\s*", re.IGNORECASE)
_FOR_READERS = re.compile(r"^(?:for\s+|面向\s*|适合\s*|適合\s*)", re.IGNORECASE)
_OTHER_READERS = re.compile(r"\b(?:adults?|teens?|families|parents?|teachers?|educators?|researchers?|professionals?)\b"
                            r"|成人|家[长長]|教[师師]|教育工作者|研究者|青少年")
_CHILD_AUDIENCES = {
    "child", "children", "kid", "kids", "young children", "toddlers", "preschool", "preschoolers", "preschool children",
    "primary school children", "elementary school children", "kindergarteners", "niños", "dzieci",
    "https://ns.editeur.org/onix/en/28/02",
    "儿童", "兒童", "少儿", "少兒", "幼儿", "幼兒", "婴幼儿", "嬰幼兒", "低龄儿童", "低齡兒童",
    "学龄前儿童", "學齡前兒童", "学龄前", "學齡前", "小学生", "小學生", "小朋友", "儿童读者", "兒童讀者",
    "儿童读物", "兒童讀物", "少儿读物", "少兒讀物",
    "幼児", "未就学児", "小学校低学年",
}
# Library of Congress MARC 008/22 linked-data terms. Only pre (0–5) and
# pri (6–8) are wholly within the low-age band. "Juvenile" has no precise age.
_LC_AUDIENCE_SCHEMES = {"http://id.loc.gov/vocabulary/maudience", "https://id.loc.gov/vocabulary/maudience"}
_LC_AUDIENCES = {"pre": "preschool", "pri": "primary school children", "pad": "pre-adolescent",
                 "ado": "adolescent", "adu": "adult", "spe": "specialized", "gen": "general", "juv": "unspecified"}
_GENERIC_AUDIENCES = {"", "general", "general audience", "general readers", "learner", "student",
                      "unknown", "unspecified", "not specified", "n/a", "一般", "一般读者", "一般讀者",
                      "普通读者", "普通讀者", "未知", "未标注", "未標註", "未注明", "未註明"}
_BISAC = "https://www.bisg.org/#bisac"  # Readium Web Publication Manifest subject.scheme
_PG_SHELVES = "https://www.gutenberg.org/ebooks/bookshelf/"
_PG_SUBJECTS = "https://www.gutenberg.org/ebooks/subject/"


def _preset(url):
    parts = urlsplit(url)
    pattern = _PRESET_PATHS.get(parts.hostname)
    if (pattern and parts.scheme == "https" and parts.netloc.lower() in (parts.hostname, parts.hostname + ":443")
            and re.fullmatch(pattern, parts.path)):
        return parts.hostname
    return ""


def _children_heading(value):
    # LC H 1690 juvenile form subdivisions; BISAC differentiates JUV/JNF from YA.
    # "Children" as a subject and "... -- History and criticism" do not specify readership.
    term = value.casefold().strip()
    if " / " in term:
        return term.split(" / ", 1)[0] in {"juvenile fiction", "juvenile nonfiction"}
    return child_literary_form(term)


def _children_category(url, preset):
    if not preset or _preset(url) != preset:
        return False
    parts = urlsplit(url)
    if preset == "opds-test.pglaf.org":
        ids = parse_qs(parts.query).get("id", [])
        return ((parts.path == "/opds/bookshelves" and len(ids) == 1 and ids[0] in catalog_data.PG_CHILD_SHELVES)
                # Children's stories; picture books for children (including the US subdivision).
                or (parts.path == "/opds/subjects" and ids in (["1415"], ["3376"], ["3605"])))
    if preset == "www.textos.info":
        # The catalog really uses etiqueta.atom&tag=...&page=2, not just ?tag=...
        path, _, params = parts.path.partition("&")
        tags = parse_qs("&".join((params, parts.query))).get("tag", [])
        return path == "/etiqueta.atom" and len(tags) == 1 and tags[0] in catalog_data.TEXTOS_TAGS
    if preset == "unglue.it" and parts.path.startswith("/api/opds/kw."):
        return _children_heading(unquote(parts.path[len("/api/opds/kw."):].rstrip("/")))
    return False


def _children_subject(preset, scheme, code, label):
    if scheme == "http://purl.org/dc/terms/LCSH":
        return _children_heading(label or code)
    if scheme == _BISAC:
        return re.fullmatch(r"(?:JUV|JNF)[0-9]{6}", code) is not None
    if scheme == "https://www.textos.info/etiquetas":
        # The service sometimes truncates term while retaining the complete category label.
        return code in catalog_data.TEXTOS_TAGS or "-".join(label.casefold().split()) in catalog_data.TEXTOS_TAGS
    if scheme == _PG_SHELVES:
        return code in catalog_data.PG_CHILD_SHELVES
    if scheme == _PG_SUBJECTS:
        return _children_heading(label)
    return preset == "unglue.it" and not scheme and _children_heading(code)


def _schema_values(record, field):
    """Read a compact or fully qualified Schema.org field, including JSON-LD value arrays."""
    for namespace in ("", *_SCHEMA):
        key = namespace + field
        if key in record:
            value = record[key]
            yield from value if isinstance(value, list) else [value]


def _json_literal(value):
    return value.get("@value") if isinstance(value, dict) else value


def _json_age_bound(group, field):
    bounds = [_json_literal(v) for v in _schema_values(group, field)]
    if not bounds:
        return None
    # Conflicting bounds inside a single declaration do not specify one age range.
    return bounds[0] if all(v == bounds[0] for v in bounds) else ""


def _json_audience_labels(value):
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, dict):
            fields = [v for key in ("audienceType", "educationalRole") for v in _schema_values(item, key) if v] or [
                item.get("@value") or item.get("@id")]
            for field in fields:
                yield from _json_audience_labels(field)
        else:
            yield item


def _child_age_range(value) -> bool | None:
    """Only a closed 0–11 readership band is child-only. None means no usable range."""
    if not isinstance(value, str):
        return None
    value = unicodedata.normalize("NFKC", value).strip().casefold()
    value = re.sub(r"^(?:(?:children|kids)\s+)?(?:ages?|aged)\s+", "", value)
    if re.fullmatch(r"[0-9]{1,3}\s*[-–+]", value):
        return False  # The publisher left the upper age open.
    match = re.fullmatch(r"([0-9]{1,3})\s*(?:[-–—~至到]|to)\s*([0-9]{1,3})"
                         r"(?:\s*years(?: old)?|\s*[岁歲](?:的?[儿兒]童|幼[儿兒])?)?", value)
    if not match:
        return None
    lower, upper = map(int, match.groups())
    if lower > upper:
        return None
    return upper <= 11


def _suggested_age_band(lower, upper):
    """Compare Schema.org PeopleAudience bounds in years, keeping separate audiences separate."""
    def years(value):
        if isinstance(value, dict):
            value = value.get("@value")
        raw = str(value).strip()
        if re.fullmatch(r"[0-9]{1,3}(?:\.[0-9]+)?", raw):
            return float(raw)
        return None

    minimum = 0 if lower is None else years(lower)
    if minimum is None:
        return None
    if upper is None:
        return False if lower is not None else None
    maximum = years(upper)
    if maximum is None or minimum > maximum:
        return None
    return maximum < 12


def _official_path(url):
    try:
        parts = urlsplit(url.strip())
        if (parts.scheme in ("http", "https") and parts.hostname and
                parts.netloc.lower() in (parts.hostname, parts.hostname + (":443" if parts.scheme == "https" else ":80"))):
            path = requests.utils.unquote_unreserved(parts.path)
            if "/." in path and not path.startswith("//"):
                path = urljoin("/", path)  # Resolve URL dot segments; keep encoded separators distinct.
            return parts.hostname, path
    except (AttributeError, ValueError):
        pass
    return "", ""


def _edition_evidence(identifier):
    # A fragment or query can identify a different publication. Only acquisition links
    # get to ignore transport parameters such as Unglue's ?feed=opds.
    if not identifier or "?" in identifier or "#" in identifier:
        return ""
    host, path = _official_path(identifier)
    if host == "www.gutenberg.org":
        match = re.fullmatch(r"/ebooks/([1-9][0-9]{0,8})", path)
        if match:
            number = int(match[1])
            if number in catalog_data.PG_RETAIN:
                return "retain"
            if number in catalog_data.PG_EDITIONS:
                return "child"
            if number in catalog_data.PG_UNCORROBORATED:
                return "uncorroborated"
    # Both sites redirect a slashless reviewed card to its trailing-slash URL.
    if host in _WL_EDITION_HOSTS and path.removesuffix("/") + "/" in catalog_data.WL_BOOK_PATHS:
        return "child"
    if host == "www.textos.info" and path in catalog_data.TEXTOS_BOOK_PATHS:
        return "child"
    if host == "unglue.it" and path in catalog_data.UNGLUE_WORK_PATHS:
        return "child"
    return ""


def _excluded_acquisition(url):
    host, path = _official_path(url)
    if host in _WL_EDITION_HOSTS:
        return path in catalog_data.WL_FILE_PATHS
    if host == "www.textos.info":
        book, _, fmt = path.rpartition("/")
        return fmt in ("epub", "mobi", "pdf") and book in catalog_data.TEXTOS_BOOK_PATHS
    if host == "unglue.it":
        return path in catalog_data.UNGLUE_FILE_PATHS
    if host in ("www.gutenberg.org", "gutenberg.pglaf.org"):
        # Publisher RDF lists the /ebooks and /files formats; the public cache
        # uses the edition number in both the directory and generated filename.
        number = r"([1-9][0-9]{0,8})"
        match = re.fullmatch(rf"/cache/epub/{number}/pg\1(?:(?:-images(?:-3)?)?\.epub|\.txt)", path)
        if not match and host == "www.gutenberg.org":
            match = (re.fullmatch(rf"/ebooks/{number}\.(?:epub3\.images|epub\.(?:noimages|images)|txt\.utf-8)", path)
                     or re.fullmatch(rf"/files/{number}/\1(?:-[08])?\.txt", path))
        if not match and host == "gutenberg.pglaf.org":
            # Official mirror index, e.g. /1/4/8/3/14838/ lists 14838-0.txt.
            # LICENSE.txt and other material in that directory are independent.
            directory, _, filename = path.rpartition("/")
            match = re.fullmatch(rf"{number}(?:-[08])?\.txt", filename)
            if match:
                edition = match[1]
                if directory != f"/{'/'.join(edition[:-1] or '0')}/{edition}":
                    return False
        return bool(match and int(match[1]) in catalog_data.PG_EDITIONS)
    return unglue_redirect_source(host, path) in catalog_data.UNGLUE_FILE_PATHS


def require_available_acquisition(url):
    if _excluded_acquisition(url):
        raise ValueError("该官方版本标为儿童读物，无法从在线书目导入")


def excluded_official_edition(url):
    """Recognize a withdrawn book card or download still held by an older online result."""
    return _edition_evidence(url) == "child" or _excluded_acquisition(url)


def _audience_label(value):
    label = " ".join(value.casefold().split())
    scheme, _, code = label.rpartition("/")
    if scheme in _LC_AUDIENCE_SCHEMES:
        return _LC_AUDIENCES.get(code, label)
    return _FOR_READERS.sub("", _AUDIENCE_PREFIX.sub("", label))


def _declared_readership(audience, age_bands, subjects=(), preset="") -> bool | None:
    # Some feeds label every edition "General" alongside more precise book metadata.
    # A learner can be any age. Check the edition's age/subject when that is the only label.
    labels = {_audience_label(value) for value in audience if isinstance(value, str)}
    labels.update(_LC_AUDIENCES[code] for scheme, code, _ in subjects
                  if isinstance(scheme, str) and scheme in _LC_AUDIENCE_SCHEMES and code in _LC_AUDIENCES)
    specific_audiences = labels - _GENERIC_AUDIENCES
    if specific_audiences:
        return all(label in _CHILD_AUDIENCES or _child_age_range(label) is True for label in specific_audiences)
    for scheme, code, label in subjects:
        if scheme == _BISAC and code == "LIT009000":
            return False  # Literary Criticism / Children's & Young Adult Literature
        if scheme in (_PG_SUBJECTS, "http://purl.org/dc/terms/LCSH") or (not scheme and preset == "unglue.it"):
            if retained_subject(label or code) or derivative_subject(label or code):
                return False
    age_bands = [band for band in age_bands if band is not None]
    return all(age_bands) if age_bands else None


def _publication_children(preset, identifier, subjects, files, dedicated, audience, age_bands):
    evidence = _edition_evidence(identifier)
    if evidence == "child" or any(_excluded_acquisition(url) for url in files):
        return True
    declared = _declared_readership(audience, age_bands, subjects, preset)
    if declared is not None:
        return declared
    if evidence == "retain":
        return False
    if evidence == "uncorroborated":
        dedicated = False
        subjects = [s for s in subjects if s[0] != _PG_SHELVES]
    return dedicated or any(_children_subject(preset, *subject) for subject in subjects)


def _is_full_acquisition(link):
    return any(rel in (ACQUIRE, ACQUIRE + "/open-access") for rel in _relations(link))


def _json_children(meta, preset, links, base, dedicated, resolve=None):
    resolve = resolve or address
    audience = []
    for key in _AUDIENCE_FIELDS:
        group = meta.get(key, [])
        audience.extend(group if isinstance(group, list) else [group])
    age_bands = [_child_age_range(_json_literal(age)) for age in _schema_values(meta, "typicalAgeRange")]
    for group in audience:
        if isinstance(group, dict):
            age_bands.append(_suggested_age_band(_json_age_bound(group, "suggestedMinAge"),
                                                 _json_age_bound(group, "suggestedMaxAge")))
    subjects = meta.get("subject")
    headings = [(item.get("scheme"), _text(item.get("code")), _text(item.get("name")))
                for item in _items(subjects if isinstance(subjects, list) else [subjects])]
    files = (resolve(base, link.get("href")) for link in links if _is_full_acquisition(link))
    return _publication_children(preset, _text(meta.get("identifier")), headings, files, dedicated,
                                 _json_audience_labels(audience), age_bands)


def _category_audience(node):
    scheme = (node.get("scheme") or node.get("domain") or "").strip()
    label = " ".join((node.get("label") or node.get("term") or node.text or "").casefold().split())
    if scheme in _LC_AUDIENCE_SCHEMES:
        code = (node.get("term") or node.text or "").strip()
        return _LC_AUDIENCES.get(code)
    if scheme in _AUDIENCE_SCHEMES or (not scheme and _AUDIENCE_PREFIX.match(label)):
        return label
    if not scheme and (prefix := _FOR_READERS.match(label)):
        # A free category such as "for discussion" describes the article's purpose.
        target = label[prefix.end():]
        if target in _CHILD_AUDIENCES or _child_age_range(target) is not None or _OTHER_READERS.search(target):
            return target
    return None


def _xml_audience(element):
    tags = (_DC_AUDIENCE, "audience", _RSS1 + "audience", ATOM + "audience")
    audience = [node.get(_RDF_RESOURCE) or node.text for tag in tags for node in element.findall(tag)]
    age_bands = []
    # A general category can name an article's subject. Only a declared readership
    # vocabulary or an explicit phrase such as "for kids" identifies its readers.
    for tag in ("category", _RSS1 + "category", ATOM + "category"):
        audience.extend(_category_audience(node) for node in element.findall(tag))
    for ns in _SCHEMA:
        age_bands.extend(_child_age_range(node.text) for node in element.findall(f"{{{ns}}}typicalAgeRange"))
        audience.extend(node.text for field in ("audienceType", "educationalRole")
                        for node in element.findall(f"{{{ns}}}{field}"))
        for node in element.findall(f"{{{ns}}}audience"):
            for group in [node, *node.findall(f"{{{ns}}}PeopleAudience")]:
                age_bands.append(_suggested_age_band(group.findtext(f"{{{ns}}}suggestedMinAge"),
                                                      group.findtext(f"{{{ns}}}suggestedMaxAge")))
            types = node.findall(f".//{{{ns}}}audienceType")
            roles = node.findall(f".//{{{ns}}}educationalRole")
            labels = [field.text for field in types + roles if field.text and field.text.strip()]
            audience.extend(labels or [node.get(_RDF_RESOURCE) or node.text])
    return audience, age_bands


def excluded_syndication_content(element) -> bool:
    """Check the publisher's readership for this RSS/Atom channel or entry only."""
    return _declared_readership(*_xml_audience(element)) is True


def _atom_children(entry, preset, links, dedicated):
    audience, age_bands = _xml_audience(entry)
    headings = [(node.get("scheme"), node.get("term", ""), node.get("label", ""))
                for node in entry.findall(ATOM + "category")]
    files = (link["href"] for link in links if _is_full_acquisition(link))
    return _publication_children(preset, entry.findtext(ATOM + "id", ""), headings, files, dedicated, audience, age_bands)


class ResourceTooLarge(ValueError):
    pass


class CatalogUnavailable(Exception):
    pass


class ResourceHTTPError(CatalogUnavailable):
    def __init__(self, url, status, retry_after):
        super().__init__(f"书目服务返回 HTTP {status}")
        self.url = url
        self.status = status
        self.retry_after = retry_after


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


# DNS and a peer trickling headers/body can outlive requests' per-recv timeout.
# Bound the caller's entire acquisition and cap abandoned native I/O workers.
_PUBLIC_TRANSFER_SLOTS = threading.BoundedSemaphore(4)


def _read_public_resource(url, limit, deadline, include_charset, validate_url, output_file, transfer):
    cancelled = transfer.cancelled
    def check_budget():
        if cancelled.is_set() or time.monotonic() >= deadline:
            raise CatalogUnavailable("书目服务读取超时，请检查网络后重试")

    output = output_file if output_file is not None else SpooledTemporaryFile(max_size=2 << 20)
    try:
        with requests.Session() as session:
            session.trust_env = False
            session.proxies.update(proxy_dict() or {})
            for _ in range(6):
                check_budget()
                if validate_url is not None:
                    validate_url(url)
                if not address("", url):
                    raise ValueError("书目和文件需要有效的公网 HTTP 或 HTTPS 地址")
                allowed, reason = url_is_public_resolved(url)
                check_budget()  # A late DNS answer cannot initiate another connection.
                if not allowed:
                    raise CatalogUnavailable("无法连接书目地址，" + reason)
                pin_curl_session(session, url)
                check_budget()
                remaining = deadline - time.monotonic()
                with session.get(url, stream=True, allow_redirects=False,
                                 timeout=(min(8, remaining), min(15, remaining))) as response:
                    check_budget()
                    if response.is_redirect:
                        url = address(url, response.headers.get("Location"))
                        require_available_acquisition(url)
                        continue
                    if response.status_code != 200:
                        raise ResourceHTTPError(url, response.status_code, response.headers.get("Retry-After"))
                    advertised = response.headers.get("Content-Length", "")
                    if advertised.isascii() and advertised.isdigit() and int(advertised) > limit:
                        raise ResourceTooLarge("书目或文件超出单次读取上限")
                    for block in response.iter_content(min(64 << 10, limit + 1)):
                        # Serialize borrowed-file writes against caller abandonment. A timeout
                        # may leave an unpublished partial temp file, never a late write.
                        with transfer.lock:
                            check_budget()
                            if output.tell() + len(block) > limit:
                                raise ResourceTooLarge("书目或文件超出单次读取上限")
                            output.write(block)
                    with transfer.lock:
                        check_budget()
                        output.seek(0)
                    content_type = response.headers.get("Content-Type", "")
                    return url, content_type if include_charset else content_type.split(";")[0].strip().lower(), output
            raise CatalogUnavailable("书目服务跳转过多")
    except BaseException as exc:
        if output_file is None:
            output.close()
        if isinstance(exc, requests.Timeout) or (
                isinstance(exc, requests.ConnectionError) and exc.args
                and isinstance(exc.args[0], ReadTimeoutError)):
            raise CatalogUnavailable("书目服务读取超时，请检查网络后重试") from exc
        raise


class _PublicTransfer:
    """Only a complete file can cross from the bounded I/O worker to its caller."""
    def __init__(self, owns_stream):
        self.owns_stream = owns_stream
        self.done = threading.Event()
        self.cancelled = threading.Event()
        self.lock = threading.Lock()
        self.result = None
        self.error = None

    def run(self, slots, *args):
        result = None
        error = None
        try:
            result = _read_public_resource(*args, self)
        except BaseException as exc:
            error = exc
        finally:
            try:
                with self.lock:
                    if self.cancelled.is_set():
                        if result is not None and self.owns_stream:
                            result[2].close()
                    else:
                        self.result, self.error = result, error
            finally:
                slots.release()
                self.done.set()

    def abandon(self):
        with self.lock:
            self.cancelled.set()
            if self.result is not None and self.owns_stream:
                self.result[2].close()
            self.result = None


@contextmanager
def resource(url, limit, seconds, *, include_charset=False, validate_url=None, output_file=None):
    if not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("读取时限需要是正数")
    if type(limit) is not int or limit <= 0:
        raise ValueError("读取上限需要是正整数")
    deadline = time.monotonic() + seconds
    slots = _PUBLIC_TRANSFER_SLOTS
    if not slots.acquire(timeout=seconds):
        raise CatalogUnavailable("书目服务读取超时：其他读取尚未结束，请稍后重试")
    transfer = _PublicTransfer(owns_stream=output_file is None)
    # Borrowed destinations are temporary staging files; abandonment excludes all later writes.
    worker = threading.Thread(target=transfer.run,
        args=(slots, url, limit, deadline, include_charset, validate_url, output_file),
        name="public-catalog-transfer", daemon=True)
    try:
        worker.start()
    except BaseException:
        slots.release()
        raise
    try:
        if not transfer.done.wait(max(0, deadline - time.monotonic())):
            raise CatalogUnavailable("书目服务读取超时，请检查网络后重试")
        if transfer.error is not None:
            raise transfer.error
        with transfer.lock:
            final, mime, stream = transfer.result
            transfer.result = None
        try:
            yield final, mime, stream
        finally:
            if output_file is None:
                stream.close()
    finally:
        transfer.abandon()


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


def page_stream(url, mime, count, last_read=None):
    """Validate an Atom PSE template before showing it or writing it to the reader."""
    if mime not in ("image/jpeg", "image/png", "image/gif") or not isinstance(url, str) or len(url) > 4096:
        return None
    url = address("", url)
    if not url or "{pageNumber}" not in url or "{" in urlsplit(url).netloc or urlsplit(url).fragment:
        return None
    expanded = url.replace("{pageNumber}", "0").replace("{maxWidth}", "4096")
    if "{" in expanded or "}" in expanded or not address("", expanded):
        return None
    if not re.fullmatch(r"[0-9]{1,5}", str(count)) or not 1 <= int(count) <= 10000:
        return None
    result = dict(format="pse", url=url, count=int(count), mime=mime, title="逐页阅读", sample=False)
    if re.fullmatch(r"[0-9]{1,5}", str(last_read)) and 1 <= int(last_read) <= int(count):
        result["last_read"] = int(last_read)
    return result


def _book(title, authors, links, base, languages=None, description="", *, resolve=None, streams=True):
    resolve = resolve or address
    choices = []
    for link in links:
        rel = _relations(link)
        mime = str(link.get("type", "")).split(";")[0].strip().lower()
        fmt = FORMATS.get(mime)
        url = resolve(base, link.get("href"))
        if PSE_REL in rel:
            if not streams:
                continue
            stream = page_stream(url, mime, link.get(PSE + "count"), link.get(PSE + "lastRead"))
            if stream:
                choices.append(stream)
            continue
        if mime == "application/zip" and urlsplit(url).path.lower().endswith(".cbz"):
            fmt = "cbz"
        media_type = str(link.get("type", "")).lower()
        if streams and url and mime == "application/ld+json" and (
            "iiif.io/api/presentation/" in media_type or "manifest" in rel
        ) and (not rel or any(r in (ACQUIRE, ACQUIRE + "/open-access", "manifest", "alternate") for r in rel)):
            choices.append(dict(title=_text(link.get("title")) or "IIIF 扫描册", url=url, format="iiif", sample=False))
            continue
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


def _nav(base, link, default="", *, preset="", resolve=None):
    url = (resolve or address)(base, link.get("href"))
    if url and not link.get("templated") and "{" not in url and not _children_category(url, preset):
        return dict(title=_text(link.get("title")) or default or url, url=url)


def _json_section(group, base, title, preset, dedicated, resolve=None, streams=True):
    nav = []
    for link in _items(group.get("navigation")):
        entry = _nav(base, link, preset=preset, resolve=resolve)
        if entry:
            nav.append(entry)
    books = []
    for pub in _items(group.get("publications")):
        meta = pub.get("metadata")
        links = _items(pub.get("links"))
        if isinstance(meta, dict) and not (preset and _json_children(meta, preset, links, base, dedicated, resolve)):
            books.append(_book(_text(meta.get("title")) or "无题", _text(meta.get("author")),
                               links, base, meta.get("language"),
                               _description(_text(meta.get("description"))), resolve=resolve, streams=streams))
    return dict(title=title, navigation=nav, books=books)


def _json_feed(root, url, resolve=None, streams=True):
    resolve = resolve or address
    preset = _preset(url)
    if (preset == "opds-test.pglaf.org" and urlsplit(url).path == "/opds/publications"
            and isinstance(root, dict) and isinstance(root.get("metadata"), dict) and "links" in root
            and "publications" not in root):
        root = {"metadata": {"title": "Project Gutenberg"}, "publications": [root]}
    if not isinstance(root, dict) or not isinstance(root.get("metadata"), dict) or not any(
            key in root for key in ("navigation", "groups", "publications", "catalogs")):
        raise ValueError("地址未返回 OPDS 书目")
    dedicated = _children_category(url, preset)
    sections = [_json_section(root, url, "", preset, dedicated, resolve, streams)]
    for group in _items(root.get("groups")):
        title = _text((group.get("metadata") or {}).get("title"))
        child_group = any("self" in _relations(link) and _children_category(resolve(url, link.get("href")), preset)
                          for link in _items(group.get("links")))
        section = _json_section(group, url, title, preset, dedicated or child_group, resolve, streams)
        if child_group and not section["books"]:
            continue
        for link in _items(group.get("links")):
            if "self" in _relations(link):
                item = _nav(url, link, "查看全部", preset=preset, resolve=resolve)
                if item:
                    section["navigation"].append(item)
        sections.append(section)
    for catalog in _items(root.get("catalogs")):
        for link in _items(catalog.get("links")):
            if "catalog" in _relations(link) and "opds" in str(link.get("type", "")):
                item = _nav(url, link, _text((catalog.get("metadata") or {}).get("title")), preset=preset, resolve=resolve)
                if item:
                    sections[0]["navigation"].append(item)
    facets = []
    for group in _items(root.get("facets")):
        choices = []
        for link in _items(group.get("links")):
            nav = _nav(url, link, preset=preset, resolve=resolve)
            if nav:
                choices.append(dict(**nav, active="self" in _relations(link)))
        if choices:
            facets.append(dict(title=_text((group.get("metadata") or {}).get("title")) or "筛选", choices=choices))
    return _text(root["metadata"].get("title")), sections, _items(root.get("links")), facets


def _atom_links(node, base, resolve=None):
    links = []
    for link in node.findall(ATOM + "link"):
        attrib = dict(link.attrib)
        attrib["href"] = (resolve or address)(urljoin(base, attrib.get(XML_BASE, "")), attrib.get("href"))
        links.append(attrib)
    return links


def _atom_feed(data, url, resolve=None, streams=True):
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    root = etree.fromstring(data, parser)
    if root.tag not in (ATOM + "feed", ATOM + "entry") or root.getroottree().docinfo.doctype:
        raise ValueError("地址未返回 OPDS Atom 书目")
    preset = _preset(url)
    dedicated = _children_category(url, preset)
    base = urljoin(url, root.get(XML_BASE, ""))
    section = dict(title="", navigation=[], books=[])
    for entry in root.findall(ATOM + "entry") if root.tag == ATOM + "feed" else [root]:
        title = _text(entry.findtext(ATOM + "title")) or "无题"
        entry_base = base if entry is root else urljoin(base, entry.get(XML_BASE, ""))
        links = _atom_links(entry, entry_base, resolve)
        if preset and _atom_children(entry, preset, links, dedicated):
            continue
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
        book = _book(title, authors, links, entry_base, languages, description, resolve=resolve, streams=streams)
        routes = [link for link in links if "atom+xml" in link.get("type", "")
                  and not any(rel in ("self", "related") or rel.startswith(ACQUIRE)
                              for rel in _relations(link))]
        if book["files"] or not routes:
            section["books"].append(book)
        for link in ([] if book["files"] else routes):
            item = _nav(entry_base, link, title, preset=preset, resolve=resolve)
            if item:
                section["navigation"].append(item)
    links = _atom_links(root, base, resolve)
    groups = {}
    ns = "{http://opds-spec.org/2010/catalog}"
    for link in links:
        if "http://opds-spec.org/facet" in _relations(link):
            item = _nav(base, link, preset=preset, resolve=resolve)
            if item:
                name = link.get(ns + "facetGroup") or "筛选"
                groups.setdefault(name, []).append(dict(**item, active=link.get(ns + "activeFacet") == "true"))
    title = _text(root.findtext(ATOM + "title"))
    if root.tag == ATOM + "entry" and not (section["books"] or section["navigation"]):
        title = ""
    return title, [section], links, [dict(title=k, choices=v) for k, v in groups.items()]


def read_feed(data, url, *, resolve=None, streams=True):
    resolve = resolve or address
    try:
        if data.lstrip().startswith(b"{"):
            title, sections, links, facets = _json_feed(json.loads(data), url, resolve, streams)
        else:
            title, sections, links, facets = _atom_feed(data, url, resolve, streams)
    except (etree.XMLSyntaxError, json.JSONDecodeError, UnicodeError, AttributeError, RecursionError) as exc:
        raise ValueError("书目文件格式有误") from exc
    pages = []
    search = ""
    for link in links:
        rel = _relations(link)
        for relation, label in (("next", "下一页"), ("previous", "上一页"), ("prev", "上一页")):
            if relation in rel:
                item = _nav(url, link, label, resolve=resolve)
                if item:
                    pages.append(item)
        href = resolve(url, link.get("href"))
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


def search_catalog(template, term, *, fetch=None, resolve=None):
    direct = search_url(template, term)
    if direct:
        return direct
    if not template or "{" in template:
        raise ValueError("此书目没有可用的搜索入口")
    with (fetch or resource)(template, 128 << 10, 12) as (final, _, stream):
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
                target = search_url((resolve or address)(final, item.get("template")), term)
                if target:
                    return target
    raise ValueError("此书目缺少可读取的搜索结果格式")
