"""Static strips from CQD's Traditional Chinese xkcd translation feed."""
import json
import re
import threading
import time

from lxml import html

from engine.app_utils import _norm
from engine.config import MANGA_PAGE_SIZE
from engine.fetcher import Fetcher
from .base import BrowsePage, Chapter, Comic, ComicDetails, MangaAdapter, MangaError


class XkcdTraditional(MangaAdapter):
    key = "xkcd_tw"
    name = "xkcd（繁中译本）"
    check_keyword = "Python"
    site = "https://xkcd.tw"
    author = "Randall Munroe · CQD 译"
    _lock = threading.Lock()
    _catalog = {}
    _expires = 0

    def __init__(self, state_dir=None):
        super().__init__(state_dir)
        self.fetcher = Fetcher()

    def _strips(self):
        cls = type(self)
        with cls._lock:
            if time.monotonic() < cls._expires:
                return cls._catalog
            feed = json.loads(self.fetcher.get(self.site + "/api/strips.json", timeout=12, retries=1))
            if not isinstance(feed, dict):
                raise MangaError("xkcd 繁中译本的目录格式异常")
            catalog = {}
            for key, row in feed.items():
                if not isinstance(row, dict) or not re.fullmatch(r"[1-9][0-9]{0,8}", key) or str(row.get("id")) != key:
                    continue
                # The reader displays static pages. A poster or first frame is not a complete interactive strip.
                path = row.get("img_url")
                title = row.get("title")
                if (row.get("template") or not isinstance(title, str) or not title.strip() or not isinstance(path, str)
                        or not re.fullmatch(r"/strip/" + key + r"\.(?:png|jpg|jpeg|webp)", path)):
                    continue
                catalog[key] = row
            if not catalog:
                raise MangaError("译站未返回可阅读的静态漫画")
            cls._catalog = catalog
            cls._expires = time.monotonic() + 900
            return catalog

    def _page(self, rows, page):
        start = (max(1, page) - 1) * MANGA_PAGE_SIZE
        return [Comic(str(row["id"]), row["title"], author=self.author, cover=self.site + row["img_url"],
                      url=f"{self.site}/{row['id']}", source_key=self.key, total=len(rows))
                for row in rows[start:start + MANGA_PAGE_SIZE]]

    def search(self, keyword, page=1):
        term = _norm(keyword.strip()).casefold()
        if not term:
            return []
        rows = [row for key, row in self._strips().items() if term == key or term in _norm(row["title"]).casefold()]
        return self._page(sorted(rows, key=lambda row: int(row["id"]), reverse=True), page)

    def categories(self):
        return [{"key": "translated", "name": "最近翻译", "group": "繁中译本"},
                {"key": "oldest", "name": "从原作第一篇起", "group": "繁中译本"}]

    def browse(self, category="translated", page=1):
        rows = self._strips().values()
        if category == "translated":
            ordered = sorted(rows, key=lambda row: (str(row.get("translate_time") or ""), int(row["id"])), reverse=True)
        elif category == "oldest":
            ordered = sorted(rows, key=lambda row: int(row["id"]))
        else:
            raise MangaError("未知的译本分类")
        return BrowsePage(self._page(ordered, page), total=len(ordered))

    def _row(self, key):
        row = self._strips().get(key)
        if not row:
            raise MangaError("该编号未收录可完整阅读的静态译本")
        return row

    def comic_info(self, comic_id):
        key = str(comic_id)
        row = self._row(key)
        url = self.site + "/" + key
        caption = str(row.get("caption") or "")
        comment = str(row.get("comment") or "")
        # Site comments contain attribution links. Keep their visible text, not the markup.
        parts = [html.fragment_fromstring(text, create_parent="div").text_content().strip()
                 for text in (caption, comment) if text.strip()]
        parts.extend([f"原作 https://xkcd.com/{key}/", f"CQD 繁中译本 {url} · CC BY-NC 2.5"])
        return ComicDetails(key, row["title"], cover=self.site + row["img_url"], author=self.author,
                            description="\n".join(parts), sub_title="繁体中文 · CC BY-NC 2.5", uploader="CQD",
                            upload_time=row.get("date", ""), update_time=str(row.get("translate_time") or "")[:10],
                            url=url, chapters=[Chapter(key, row["title"], url=url)])

    def chapters(self, comic_id):
        return self.comic_info(comic_id).chapters

    def images(self, comic_id, chapter_id):
        if str(chapter_id) != str(comic_id):
            raise MangaError("所选章节与译本编号不符")
        key = str(comic_id)
        row = self._row(key)
        # Some strips explicitly link the same numbered image at its original resolution.
        if row.get("link") == f"/strip/{key}_large.png":
            return [self.site + row["link"]]
        return [self.site + row["img_url"]]
