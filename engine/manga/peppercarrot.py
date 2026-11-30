"""Pepper&Carrot's official episode index and localized comic pages."""
import json
import re
import threading
import time
from urllib.parse import urljoin

from lxml import html

from engine.fetcher import Fetcher
from .base import BrowsePage, Chapter, Comic, ComicDetails, MangaAdapter, MangaError


class PepperCarrot(MangaAdapter):
    key = "peppercarrot"
    name = "Pepper&Carrot（小辣椒与萝卜头）"
    check_keyword = "小辣椒"
    base = "https://www.peppercarrot.com"
    author = "David Revoy"
    editions = {
        "cn": ("小辣椒与萝卜头", "中文"),
        "en": ("Pepper&Carrot（英语版）", "English"),
        "fr": ("Pepper&Carrot（法语版）", "Français"),
    }
    _catalog = {}
    _expires = 0
    _lock = threading.Lock()

    def __init__(self, state_dir=None):
        super().__init__(state_dir)
        self.fetcher = Fetcher()

    def _get(self, path):
        return self.fetcher.get(self.base + path, timeout=15, retries=1)

    def _index(self):
        cls = type(self)
        with cls._lock:
            if time.monotonic() < cls._expires:
                return cls._catalog
            catalog = {}
            for row in json.loads(self._get("/0_sources/episodes.json")):
                slug = row.get("name", "")
                match = re.fullmatch(r"ep([0-9]+)_[A-Za-z0-9-]+", slug)
                if not match or not isinstance(row.get("total_pages"), int):
                    continue
                langs = row.get("translated_languages") or []
                if not 0 < row["total_pages"] < 1000 or not isinstance(langs, list):
                    continue
                number = int(match[1])
                if number in catalog:
                    raise MangaError("官方目录出现重复集数")
                catalog[number] = (slug, row["total_pages"], frozenset(langs))
            if not catalog:
                raise MangaError("官方索引没有返回可读章节")
            cls._catalog = dict(sorted(catalog.items()))
            cls._expires = time.monotonic() + 600
            return cls._catalog

    def _comic(self, lang):
        if lang not in self.editions:
            raise MangaError("未知译本")
        title, language = self.editions[lang]
        for number, (slug, _, languages) in self._index().items():
            if lang in languages:
                cover = (f"{self.base}/0_sources/{slug}/low-res/"
                         f"{lang}_Pepper-and-Carrot_by-David-Revoy_E{number:02}.jpg")
                return Comic(lang, title, author=self.author, cover=cover, tags=[language],
                             url=f"{self.base}/{lang}/webcomics/index.html", source_key=self.key)
        raise MangaError("官方索引暂无该译本的章节")

    def categories(self):
        return [{"key": lang, "name": edition[1], "group": "译本"}
                for lang, edition in self.editions.items()]

    def browse(self, category="cn", page=1):
        comic = self._comic(category)
        return BrowsePage([comic] if page == 1 else [], total=1)

    def search(self, keyword, page=1):
        term = keyword.casefold().strip()
        if page != 1 or not term:
            return []
        return [self._comic(lang) for lang, (title, language) in self.editions.items()
                if any(term in label.casefold() for label in (title, language, self.author))
                or term in ("peppercarrot", "pepper & carrot")]

    def chapters(self, comic_id):
        if comic_id not in self.editions:
            raise MangaError("未知译本")
        path = f"/{comic_id}/webcomics/index.html"
        root = html.fromstring(self._get(path))
        titles = {}
        for link in root.xpath("//a[@href]"):
            title = link.text_content().strip()
            if title:
                titles[urljoin(self.base + path, link.get("href"))] = title
        chapters = []
        for number, (slug, _, languages) in self._index().items():
            if comic_id in languages:
                url = f"{self.base}/{comic_id}/webcomic/{slug}.html"
                label = titles.get(url) or f"{number} · " + slug.split("_", 1)[1].replace("-", " ")
                chapters.append(Chapter(str(number), label, url=url))
        return chapters

    def comic_info(self, comic_id):
        comic = self._comic(comic_id)
        return ComicDetails(comic.id, comic.title, author=self.author, cover=comic.cover,
                            tags=comic.tags, url=comic.url, sub_title="David Revoy · CC BY 4.0",
                            chapters=self.chapters(comic_id))

    def images(self, comic_id, chapter_id):
        if comic_id not in self.editions or not re.fullmatch(r"[1-9][0-9]{0,5}", str(chapter_id)):
            raise MangaError("无效的译本或集数")
        number = int(chapter_id)
        episode = self._index().get(number)
        if not episode or comic_id not in episode[2]:
            raise MangaError("该集没有所选译本")
        slug, last_page, _ = episode
        path = f"/{comic_id}/webcomic/{slug}.html"
        root = html.fromstring(self._get(path))
        prefix = (f"{self.base}/0_sources/{slug}/low-res/"
                  f"{comic_id}_Pepper-and-Carrot_by-David-Revoy_E{number:02}P")
        pages = {}
        for src in root.xpath("//img/@src"):
            url = urljoin(self.base + path, src)
            if url.startswith(prefix):
                match = re.fullmatch(r"([0-9]+)\.(jpg|gif|png|webp)", url[len(prefix):], re.I)
                if match:
                    pages[int(match[1])] = url
        if set(pages) != set(range(last_page + 1)):
            raise MangaError("章节页与官方索引的页数不符，请稍后重试")
        return [pages[i] for i in range(last_page + 1)]
