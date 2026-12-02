"""Interactive Open Library edition lookup. Network input consists only of explicit search terms or catalog IDs."""
import json
import re
import threading
import time
from functools import lru_cache
from urllib.parse import urlencode, urljoin, urlsplit

import requests

from engine.epub_assets import raster_info

SITE = "https://openlibrary.org"
COVERS = "https://covers.openlibrary.org"
UA = "WebNovelReader/4.0 (+https://github.com/3195701996-bit/webnovel-rules)"
EDITION = re.compile(r"OL[0-9]+M")
WORK = re.compile(r"OL[0-9]+W")
_gate = threading.Lock()
_next = 0.0


class CatalogUnavailable(Exception):
    pass


def _get(url, limit):
    global _next
    from engine.netproxy import proxy_dict
    for _ in range(4):
        with _gate:
            now = time.monotonic()
            delay = _next - now
            if delay > 3:
                raise CatalogUnavailable("书目服务繁忙，请稍后再试")
            if delay > 0:
                time.sleep(delay)
            _next = time.monotonic() + 1.05
        try:
            with requests.get(url, headers={"User-Agent": UA}, proxies=proxy_dict(url) or {},
                              allow_redirects=False, stream=True, timeout=(4, 8)) as r:
                if r.is_redirect:
                    url = urljoin(url, r.headers.get("Location", ""))
                    dst = urlsplit(url)
                    if (dst.scheme != "https" or dst.username or dst.password or dst.port not in (None, 443)
                            or dst.hostname not in {"openlibrary.org", "covers.openlibrary.org", "archive.org"}
                            and not (dst.hostname or "").endswith(".archive.org")):
                        raise CatalogUnavailable("书目服务返回了未知站点")
                    continue
                if r.status_code == 429:
                    try:
                        retry = int(r.headers.get("Retry-After", 60))
                    except ValueError:
                        retry = 60
                    with _gate:
                        _next = max(_next, time.monotonic() + max(1, retry))
                    raise CatalogUnavailable("Open Library 已限流，请稍后重试")
                if r.status_code != 200:
                    raise CatalogUnavailable(f"Open Library 返回 HTTP {r.status_code}")
                out = bytearray()
                for block in r.iter_content(65536):
                    if len(out) + len(block) > limit:
                        raise CatalogUnavailable("书目响应过大")
                    out.extend(block)
                return bytes(out)
        except requests.RequestException as e:
            raise CatalogUnavailable("无法连接 Open Library，请重试") from e
    raise CatalogUnavailable("书目服务跳转次数过多")


@lru_cache(maxsize=96)
def _json(path, hour):
    try:
        record = json.loads(_get(SITE + path, 1 << 20))
        if not isinstance(record, dict):
            raise ValueError()
        return record
    except (ValueError, UnicodeError) as e:
        raise CatalogUnavailable("无法读取书目响应") from e


def lookup(path):
    return _json(path, int(time.time() // 3600))


def isbn_number(value):
    n = re.sub(r"[\s-]", "", value).upper()
    if re.fullmatch(r"[0-9]{9}[0-9X]", n):
        if sum((10 - i) * (10 if s == "X" else int(s)) for i, s in enumerate(n)) % 11 == 0:
            stem = "978" + n[:9]
            return stem + str(-sum(int(s) * (3 if i % 2 else 1) for i, s in enumerate(stem)) % 10)
    if re.fullmatch(r"97[89][0-9]{10}", n) and sum(int(s) * (3 if i % 2 else 1) for i, s in enumerate(n)) % 10 == 0:
        return n
    return ""


def strings(value):
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [x.strip() for x in value if isinstance(x, str) and x.strip()] if isinstance(value, list) else []


def edition_row(row, work, author):
    if not isinstance(row, dict):
        return None
    code = str(row.get("key", "")).removeprefix("/books/")
    if not EDITION.fullmatch(code) or not isinstance(row.get("title"), str) or not row["title"].strip():
        return None
    return dict(edition=code, work=work, title=row["title"][:256], author=author[:300],
                publisher="、".join(strings(row.get("publisher") or row.get("publishers")))[:300],
                date="、".join(strings(row.get("publish_date")))[:100],
                isbn=strings(row.get("isbn")) or strings(row.get("isbn_13")) + strings(row.get("isbn_10")))


def search(isbn, title, author):
    if isbn:
        number = isbn_number(isbn)
        if not number:
            raise ValueError("ISBN 校验失败，请输入 ISBN-10 或 ISBN-13")
        terms = {"isbn": number}
    else:
        if not title or not author:
            raise ValueError("请同时填写书名和作者，或输入 ISBN")
        terms = {"title": title, "author": author}
    fields = "key,title,author_name,editions,editions.key,editions.title,editions.isbn,editions.publisher,editions.publish_date"
    data = lookup("/search.json?" + urlencode(dict(terms, fields=fields, limit=8)))
    if not isinstance(data.get("docs"), list):
        raise CatalogUnavailable("书目搜索响应缺少结果列表")
    rows = []
    for doc in data["docs"]:
        work = doc.get("key", "").removeprefix("/works/")
        if WORK.fullmatch(work):
            for ed in doc.get("editions", {}).get("docs", []):
                row = edition_row(ed, work, "、".join(strings(doc.get("author_name"))))
                if row and (not isbn or number in {isbn_number(x) for x in row["isbn"]}):
                    if isbn:
                        row["queried_isbn"] = number
                    rows.append(row)
    return rows


def editions(row, offset):
    data = lookup(f"/works/{row['work']}/editions.json?limit=12&offset={offset}")
    entries = data.get("entries")
    if not isinstance(entries, list):
        raise CatalogUnavailable("无法读取同作版本列表")
    rows = [r for ed in entries if (r := edition_row(ed, row["work"], row["author"]))]
    return rows, bool(entries and data.get("links", {}).get("next"))


def details(row):
    raw = lookup(f"/books/{row['edition']}.json")
    if raw.get("key") != "/books/" + row["edition"] or not any(
        w.get("key") == "/works/" + row["work"] for w in raw.get("works", []) if isinstance(w, dict)
    ):
        raise CatalogUnavailable("版本关联已变化，请重新搜索")
    result = edition_row(raw, row["work"], row["author"])
    if not result:
        raise CatalogUnavailable("版本资料不完整")
    if row.get("queried_isbn") and row["queried_isbn"] not in {isbn_number(i) for i in result["isbn"]}:
        raise CatalogUnavailable("该版 ISBN 与搜索记录不一致，请重新核对版本")
    desc = raw.get("description")
    result["description_scope"] = "edition" if desc else "work"
    if not desc:
        desc = lookup(f"/works/{row['work']}.json").get("description")
    if isinstance(desc, dict):
        desc = desc.get("value")
    result["description"] = desc.strip()[:8000] if isinstance(desc, str) else ""
    result["cover_id"] = next((i for i in raw.get("covers", []) if type(i) is int and i > 0), 0)
    return result


@lru_cache(maxsize=4)
def cover(cover_id):
    data = _get(f"{COVERS}/b/id/{cover_id}-M.jpg?default=false", 4 << 20)
    try:
        name, _, _ = raster_info(data, "书目封面")
        if not name.endswith((".jpg", ".png", ".webp")):
            raise ValueError()
    except ValueError as e:
        raise CatalogUnavailable("版本封面无法解码") from e
    return name, data
