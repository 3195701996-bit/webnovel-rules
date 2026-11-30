"""Read the official xkcd archive and per-strip JSON feed."""
import json
import re
import threading
import time
from urllib.parse import urlsplit

from lxml import html

from engine.fetcher import Fetcher
from .base import BrowsePage, Chapter, Comic, ComicDetails, MangaAdapter, MangaError


class Xkcd(MangaAdapter):
    key = "xkcd"
    name = "xkcd（英文短篇）"
    check_keyword = "Python"
    _base = "https://xkcd.com"
    _author = "Randall Munroe"
    _lock = threading.Lock()
    _archive = ()
    _expires = 0

    def __init__(self, state_dir=None):
        super().__init__(state_dir)
        self.fetcher = Fetcher()

    def _get(self, path):
        return self.fetcher.get(self._base + path, timeout=12, retries=1)

    def _index(self):
        cls = type(self)
        with cls._lock:
            if time.monotonic() < cls._expires:
                return cls._archive
            root = html.fromstring(self._get("/archive/"))
            entries = []
            for link in root.xpath('//*[@id="middleContainer"]/a[@href]'):
                match = re.fullmatch(r"/([1-9][0-9]*)/", link.get("href"))
                title = link.text_content().strip()
                if match and title:
                    entries.append((match[1], title))
            if not entries:
                raise MangaError("xkcd 归档未返回漫画目录")
            cls._archive = tuple(entries)
            cls._expires = time.monotonic() + 900
            return cls._archive

    def _page(self, entries, page):
        start = (max(1, page) - 1) * 30
        return [Comic(identifier, title, author=self._author, source_key=self.key,
                      url=f"{self._base}/{identifier}/", total=len(entries))
                for identifier, title in entries[start:start + 30]]

    def search(self, keyword, page=1):
        term = keyword.strip().casefold()
        if not term:
            return []
        matches = [(i, title) for i, title in self._index()
                   if term == i or term in title.casefold()]
        return self._page(matches, page)

    def categories(self):
        return [{"key": "recent", "name": "最近发布", "group": "归档"},
                {"key": "oldest", "name": "最早发布", "group": "归档"}]

    def browse(self, category="recent", page=1):
        entries = self._index()
        if category == "oldest":
            entries = entries[::-1]
        elif category != "recent":
            raise MangaError("未知的 xkcd 归档排序")
        return BrowsePage(self._page(entries, page), total=len(entries))

    def comic_info(self, comic_id):
        identifier = str(comic_id)
        if not re.fullmatch(r"[1-9][0-9]{0,8}", identifier):
            raise MangaError("xkcd 漫画编号无效")
        item = json.loads(self._get(f"/{identifier}/info.0.json"))
        if str(item.get("num")) != identifier or not item.get("title"):
            raise MangaError("xkcd 返回了错误的漫画编号或标题")
        image = item.get("img", "")
        parsed = urlsplit(image)
        if parsed.scheme != "https" or parsed.netloc != "imgs.xkcd.com" or not parsed.path.startswith("/comics/"):
            raise MangaError("本篇未提供可阅读的官方静态图片")
        date = "-".join(str(item.get(k, "")).zfill(2) for k in ("year", "month", "day"))
        url = f"{self._base}/{identifier}/"
        return ComicDetails(identifier, item["title"], cover=image, author=self._author,
                            description=item.get("alt", ""), sub_title="xkcd · CC BY-NC 2.5",
                            upload_time=date, url=url,
                            chapters=[Chapter(identifier, item["title"], url=url)])

    def chapters(self, comic_id):
        return self.comic_info(comic_id).chapters

    def images(self, comic_id, chapter_id):
        if str(chapter_id) != str(comic_id):
            raise MangaError("所选章节与 xkcd 漫画编号不符")
        return [self.comic_info(comic_id).cover]
