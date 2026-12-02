# -*- coding: utf-8 -*-
"""MangaDex 适配器（公开 API，无需签名）"""
import json
import re
import urllib.parse
import urllib.request

from ..adapters.content_evidence import content_topics
from .base import BrowsePage, Comic, ComicDetails, Chapter, MangaAdapter, MangaError

API = "https://api.mangadex.org"
UA = {"User-Agent": "webnovel_rules (+https://github.com/3195701996-bit/webnovel-rules)", "Accept": "application/json"}


def _endpoint(path, **params):
    return API + path + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")


def _image_base(value):
    try:
        parts = urllib.parse.urlsplit(value if isinstance(value, str) else "")
        host = parts.hostname or ""
        trusted = host == "uploads.mangadex.org" or re.fullmatch(r"(?:[a-z0-9-]+\.)+mangadex\.network", host)
        path = parts.path.strip("/")
        if (parts.scheme == "https" and trusted and parts.username is None and parts.password is None
                and not parts.query and not parts.fragment and (parts.port is None or parts.port > 0)
                and (not path or re.fullmatch(r"[a-zA-Z0-9_-]+(?:/[a-zA-Z0-9_-]+)*", path))):
            return value.rstrip("/")
    except ValueError:
        pass
    raise MangaError("MangaDex 未提供可用的图片服务器")


def _get(url, timeout=15):
    req = urllib.request.Request(url, headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            payload = r.read()
            if payload.lstrip().startswith(b"<"):
                raise MangaError("MangaDex 返回了网页，当前无法读取 API 数据。请稍后重试。")
            data = json.loads(payload)
            if not isinstance(data, dict) or data.get("result") == "error":
                raise MangaError("MangaDex 返回了错误的 API 响应")
            return data
    except MangaError:
        raise
    except Exception as e:
        raise MangaError(f"MangaDex 请求失败: {e}") from e


def _title_of(attrs):
    titles = dict(attrs.get("title") or {})
    for at in attrs.get("altTitles") or []:
        for lang, v in at.items():
            titles.setdefault(lang, v)
    for lang in ("zh", "zh-hk", "zh-tw", "en", "ja"):
        if titles.get(lang):
            return titles[lang]
    return next(iter(titles.values()), "")


def _cover_of(data):
    for rel in data.get("relationships") or []:
        if rel.get("type") == "cover_art":
            fn = (rel.get("attributes") or {}).get("fileName")
            if fn:
                return f"https://uploads.mangadex.org/covers/{data['id']}/{fn}.256.jpg"
    return ""


def _tag_metadata(attrs):
    tags = attrs.get("tags")
    display, labels = [], []
    if not isinstance(tags, list):
        return display, labels
    for tag in tags:
        attributes = tag.get("attributes") if isinstance(tag, dict) else None
        localized = attributes.get("name") if isinstance(attributes, dict) else None
        if not isinstance(localized, dict):
            continue
        english = localized.get("en", "")
        display.append(english)  # Existing cards display English tag names.
        if tag.get("type", "tag") == "tag":
            names = (english, *localized.values())
            labels.append(next((name for name in names if isinstance(name, str) and name.strip()), ""))
    return display, content_topics(labels, "community")


def _authors_of(data):
    return [r.get("attributes", {}).get("name", "")
            for r in (data.get("relationships") or [])
            if r.get("type") in ("author", "artist")
            and r.get("attributes", {}).get("name")]


class MangaDex(MangaAdapter):
    key = "mangadex"
    name = "MangaDex"
    version = "1.1.0"
    check_keyword = "Yotsuba"
    concurrent = 3

    def search(self, keyword, page=1):
        return self._list(page, title=keyword)

    def _list(self, page, **filters):
        data = _get(_endpoint("/manga", limit=30, offset=(max(1, page) - 1) * 30,
                    **{"includes[]": ["cover_art", "author"], "hasAvailableChapters": "true", **filters}))
        total = data.get("total", 0)
        out = []
        for item in data.get("data", []):
            attrs = item.get("attributes", {})
            tags, topics = _tag_metadata(attrs)
            out.append(Comic(
                id=item["id"], title=_title_of(attrs),
                author=", ".join(_authors_of(item))[:40],
                cover=_cover_of(item),
                tags=tags, content_topics=topics,
                url=f"https://mangadex.org/title/{item['id']}",
                source_key=self.key, total=total))
        return BrowsePage(out, total)

    # ── 排行/分类浏览（Legado 的 exploreUrl 在漫画侧没有对应物，
    # 因此由适配器自己声明可用的分类；顺序即界面展示顺序）──
    BROWSE = (
        ("popular", "按热度", "order[followedCount]"),
        ("latest", "最近更新", "order[latestUploadedChapter]"),
        ("new", "新上架", "order[createdAt]"),
        ("rating", "按评分", "order[rating]"),
    )

    def categories(self):
        """返回可浏览的分类（key, 显示名, 分组）。四个入口都是排序口径，
        因此统一归到「排行」组——分组会原样出现在探索页，不能乱标。"""
        return [{"key": k, "name": n, "group": "排行"} for k, n, _ in self.BROWSE]

    def browse(self, category="popular", page=1):
        """按分类浏览。参数写法实测很关键：contentRating[]=safe 才对，
        contentRating[safe] 会直接 400（本项目探测时踩过）。"""
        order = next((o for k, _, o in self.BROWSE if k == category),
                     self.BROWSE[0][2])
        return self._list(page, **{order: "desc", "contentRating[]": ["safe", "suggestive"]})

    def comic_info(self, comic_id):
        d = _get(_endpoint(f"/manga/{comic_id}", **{"includes[]": ["cover_art", "artist", "author"]}))
        data = d.get("data", {})
        attrs = data.get("attributes", {})
        if data.get("id", comic_id) != comic_id:
            raise MangaError("MangaDex 返回的作品标识不匹配")
        tags, topics = _tag_metadata(attrs)
        return ComicDetails(
            id=comic_id, title=_title_of(attrs), cover=_cover_of(data),
            sub_title=self.name, description=attrs.get("description", {}).get("en", ""),
            author=", ".join(_authors_of(data))[:60], tags=tags,
            content_topics=topics,
            update_time=attrs.get("updatedAt", ""), upload_time=attrs.get("createdAt", ""),
            url=f"https://mangadex.org/title/{comic_id}", chapters=self.chapters(comic_id))

    def chapters(self, comic_id):
        chapters, seen = [], set()
        offset = 0
        while True:
            feed = _get(_endpoint(f"/manga/{comic_id}/feed", limit=500, offset=offset,
                                  **{"translatedLanguage[]": ["zh", "zh-hk", "en"], "order[chapter]": "asc",
                                     "includes[]": "scanlation_group"}))
            rows = feed["data"]
            if feed["offset"] != offset or not rows and offset < feed["total"]:
                raise MangaError("MangaDex 目录分页不完整，请重新检查")
            for row in rows:
                identifier = row["id"]
                attrs = row["attributes"]
                if identifier in seen or attrs.get("externalUrl"):
                    continue
                seen.add(identifier)
                number = attrs.get("chapter") or "Oneshot"
                title = f"{number}: {attrs['title']}" if attrs.get("title") else number
                volume = f"Vol.{attrs['volume']}" if attrs.get("volume") else "No Volume"
                groups = []
                for rel in row.get("relationships") or []:
                    if rel.get("type") == "scanlation_group" and rel.get("id"):
                        groups.append({"id": rel["id"], "name": (rel.get("attributes") or {}).get("name") or ""})
                release = {"chapter": str(attrs.get("chapter") or ""), "volume": str(attrs.get("volume") or ""),
                           "language": attrs.get("translatedLanguage") or "", "groups": groups,
                           "published_at": attrs.get("publishAt") or ""}
                chapters.append(Chapter(id=identifier, name=title, group=volume, release=release))
            offset += len(rows)
            if offset >= feed["total"]:
                return chapters

    def images(self, comic_id, chapter_id):
        d = _get(f"{API}/at-home/server/{chapter_id}")
        ch = d.get("chapter", {})
        h = ch.get("hash", "")
        files = ch.get("dataSaver") or ch.get("data") or []
        base = "data-saver" if ch.get("dataSaver") else "data"
        host = _image_base(d.get("baseUrl"))
        if not isinstance(h, str) or not re.fullmatch(r"[a-fA-F0-9]+", h) or not isinstance(files, list) or not files or not all(
                isinstance(name, str) and re.fullmatch(r"[a-zA-Z0-9_.-]+\.(?:jpg|jpeg|png|webp|gif)", name, re.I)
                for name in files):
            raise MangaError("MangaDex 未提供完整的图片清单")
        return [f"{host}/{base}/{h}/{filename}" for filename in files]

    def image_headers(self, image_url):
        return {"User-Agent": UA["User-Agent"], "Referer": "https://mangadex.org/"}
