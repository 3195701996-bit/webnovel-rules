"""Resolve pasted work links into the same download requests as the detail screens."""

import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit

from flask import Blueprint, jsonify, request, url_for
from werkzeug.exceptions import NotFound

from engine import source_mgr
from engine.app_utils import book_key_of
from engine.manga import manager
from engine.manga.copy_web import WEB_DOMAINS
from engine.rss import normalized_public_url
from server import manga_metadata, state

bp = Blueprint("download_links", __name__)

_DEX_ID = r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}"
_WORK_PATHS = {
    "mangadex.org": ("mangadex", rf"/title/({_DEX_ID})(?:/[^/]+)?"),
    "baozimh.com": ("baozi", r"/comic/([^/]+)"),
    "nhentai.net": ("nhentai", r"/g/([1-9][0-9]*)"),
    "xkcd.com": ("xkcd", r"/([1-9][0-9]{0,8})"),
    "xkcd.tw": ("xkcd_tw", r"/([1-9][0-9]{0,8})"),
}
_WORK_PATHS.update(
    {
        urlsplit(url).hostname.removeprefix("www."): ("copymanga", r"/comic/([^/]+)")
        for url in WEB_DOMAINS
    }
)


def _invalid_text(value):
    return "\\" in value or any(ord(c) < 32 or ord(c) == 127 for c in value)


def _manga(source, key, title):
    from engine.config import IS_MOBILE

    if key == "." or _invalid_text(key):
        raise ValueError("漫画标识无效")
    source = state._safe_seg(source, "漫画源")
    key = state._safe_comic_id(source, key)
    if source == "baozi":
        key = state._safe_seg(key.removesuffix(".html"), "漫画")
    if source == "mangadex" and re.fullmatch(_DEX_ID, key):
        key = key.lower()
    state._load_manga_adapters()
    if manager.local_only_work(source, key) or source == "local_cbz":
        raise ValueError("这部漫画仅支持本地阅读")
    adapter = manager.adapter_class(source)
    if adapter is None or (IS_MOBILE and source == "copymanga_web"):
        raise ValueError("此设备未启用该漫画源")
    title = title or manga_metadata.source_fields(source, key).get("title") or key
    label = adapter.name
    if source.startswith("ext_"):
        from engine.manga.source_packages import active

        installed = active(source)
        if not installed:
            raise ValueError("此设备未启用该漫画源")
        label = installed["package"]["name"]
    return {
        "kind": "manga",
        "source": source,
        "source_name": label,
        "key": key,
        "title": title,
        "endpoint": url_for(
            "manga.api_manga_download_start", source=source, comic_id=key
        ),
        "body": {"title": title},
    }


def _source_matches(rule, parts):
    try:
        base = urlsplit(normalized_public_url(rule.get("bookSourceUrl"), "书源地址"))
    except ValueError:
        return False
    # A default-port HTTP site can also be opened via HTTPS. A custom port or
    # directory is part of a rule's identity, particularly on shared hosting.
    if parts.hostname != base.hostname or parts.port != base.port:
        return False
    if parts.hostname == "ixdzs8.com":
        return bool(re.fullmatch(r"/read/[0-9]+/?", parts.path))
    if parts.hostname == "m.jhsssd.com":
        return bool(re.fullmatch(r"/[0-9]+/?", parts.path))
    search = rule.get("searchUrl")
    if isinstance(search, str) and parts.path == urlsplit(search.split(",", 1)[0]).path:
        return False
    prefix = base.path.rstrip("/") + "/"
    return parts.path.startswith(prefix) and parts.path != prefix


def _novels(url, title, rules, source=""):
    if _invalid_text(url):
        raise ValueError("作品地址无效")
    url = normalized_public_url(url, "作品地址")
    parts = urlsplit(url)
    matches = []
    for rule in rules:
        uid = rule.get("uid")
        if not uid or (source and uid != source):
            continue
        if uid in {"quanben.io", "quanben5.com"}:
            # Both official adapters return the same content mirror in search.
            domain = parts.hostname.removeprefix("www.")
            own = domain == uid or (source and domain == "quanben5.com")
            if (
                not own
                or parts.port is not None
                or not re.fullmatch(r"/n/[^/]+/?", parts.path)
            ):
                continue
        elif not _source_matches(rule, parts):
            continue
        if source_mgr.withdrawn_novel_edition(uid, url):
            continue
        if uid == "zh.wikisource.org":
            from engine.adapters.wikisource import EDITIONS, _title

            if _title(url) not in EDITIONS:
                continue
        matches.append(
            {
                "kind": "novel",
                "source": uid,
                "source_name": rule.get("bookSourceName") or uid,
                "key": url,
                "title": title or unquote(parts.path.rstrip("/").rsplit("/", 1)[-1]),
                "endpoint": url_for("novel.api_task_create"),
                "body": {"source_uid": uid, "book_url": url},
            }
        )
    if not matches:
        raise ValueError("找不到支持此作品地址的已启用书源")
    return matches


def _local_detail(path, query, rules):
    def field(name):
        values = query.get(name, [])
        if len(values) > 1 or (values and any(ord(c) < 32 for c in values[0])):
            raise ValueError("作品链接中的参数无效")
        return values[0] if values else ""

    title = (field("name") or field("title"))[:256].strip()
    if path == "/manga_detail":
        return [_manga(field("source"), field("id"), title)]
    url, source = field("book_url"), field("source_uid")
    if not url and field("key"):
        key = state._safe_seg(field("key"), "书籍")
        path = Path(state.BOOKS_DIR) / key / "_state.json"
        if path.is_symlink() or path.parent.is_symlink():
            raise ValueError("本地作品位置已变化，请重新打开书库")
        saved = state.load_book_state(str(path))
        book = saved.get("book") if isinstance(saved, dict) else None
        if (
            not isinstance(book, dict)
            or saved.get("local_import")
            or not isinstance(book.get("book_url"), str)
        ):
            raise ValueError("此本地作品没有可重新下载的在线版本")
        url = book["book_url"]
        source = book.get("source_uid") or key.rpartition("_")[0]
        if not book.get("source_uid") and book_key_of(source, url) != key:
            raise ValueError("无法确定本地作品的原书源")
        title = title or book.get("name", "")
    if not source or not url:
        raise ValueError("小说详情链接缺少书源或作品地址")
    return _novels(url, title, rules, source)


def _resolve(raw, rules):
    if not raw or len(raw) > 4096 or _invalid_text(raw):
        raise ValueError("作品链接无效或过长")
    parts = urlsplit(raw)
    if parts.username is not None or parts.password is not None:
        raise ValueError("请提供不含登录凭据的作品链接")
    origin = urlsplit(request.host_url)
    if parts.path in {"/novel_detail", "/manga_detail"}:
        if (raw.startswith("/") and not raw.startswith("//")) or (
            parts.scheme == origin.scheme
            and parts.netloc.lower() == origin.netloc.lower()
        ):
            return _local_detail(
                parts.path, parse_qs(parts.query, max_num_fields=32), rules
            )
        raise ValueError("请使用当前书库的详情链接或原站作品地址")
    parts = urlsplit(normalized_public_url(raw, "作品地址"))
    host = parts.hostname.removeprefix("www.")
    spec = _WORK_PATHS.get(host)
    if spec:
        match = re.fullmatch(spec[1], unquote(parts.path).rstrip("/"))
        if not match or parts.port is not None:
            raise ValueError("请粘贴漫画作品详情页地址")
        return [_manga(spec[0], match[1], "")]
    return _novels(parts.geturl(), "", rules)


@bp.post("/api/download-links/preview")
def preview():
    data = request.get_json(silent=True)
    links = data.get("links") if isinstance(data, dict) else None
    if not isinstance(links, list) or not 1 <= len(links) <= 100:
        return jsonify(error="请提供 1 至 100 条作品链接"), 400
    rules = source_mgr.load_enabled()
    items, seen = [], {}
    for index, value in enumerate(links, 1):
        raw = value.strip() if isinstance(value, str) else ""
        item = {
            "url": raw[:4096],
            "title": "",
            "kind": "",
            "source": "",
            "key": "",
            "endpoint": "",
            "body": {},
            "options": [],
            "error": "",
        }
        try:
            candidates = _resolve(raw, rules)
            if len(candidates) == 1:
                choice = candidates[0]
                identity = (choice["kind"], choice["source"], choice["key"])
                if identity in seen:
                    raise ValueError(f"与第 {seen[identity]} 行重复")
                seen[identity] = index
                item.update(choice)
            else:
                item.update(
                    kind="novel", title=candidates[0]["title"], options=candidates
                )
        except NotFound:
            item["error"] = "作品标识无效"
        except ValueError as exc:
            item["error"] = str(exc)
        items.append(item)
    return jsonify(items=items)
