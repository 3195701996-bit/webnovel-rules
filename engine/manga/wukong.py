"""Read the creator's Chinese Wukong & Friends bookshelf and published picture-book pages."""
import json
import re
import threading
import time
from dataclasses import dataclass, replace
from urllib.parse import urljoin

from lxml import html

from engine.fetcher import Fetcher
from .base import BrowsePage, Chapter, Comic, ComicDetails, MangaAdapter, MangaError


@dataclass(frozen=True)
class PictureBook:
    comic: Comic
    categories: frozenset
    page_count: int
    description: str
    keywords: str


class WukongFriends(MangaAdapter):
    key = "wukong_friends"
    name = "悟空和朋友们（中文绘本）"
    check_keyword = "十个装一袋"
    home = "https://phg1024.github.io/wukong-and-friends/zh/"
    author = "Peihong Guo"
    _groups = {
        "theme": ("题材", {"sports": "体育运动", "outings": "郊游／短途旅行", "math": "学数学",
                         "everyday": "生活日常", "arts": "艺术与创造", "nature": "自然与发现",
                         "science": "科学探索", "computing": "计算机与编程"}),
        "age": ("适读年龄", {"48": "4岁", "54": "4岁半", "60": "5岁", "66": "5岁半"}),
        "friend": ("人物", {"wukong": "孙悟空", "pigsy": "猪八戒", "sandy": "沙僧", "rabbit-doodle": "玉兔",
                          "ao-bing": "敖丙", "iron-fan": "铁扇公主", "nezha": "哪吒", "chang-e": "嫦娥",
                          "tang-monk": "唐僧", "bull-king": "牛魔王"}),
    }
    _lock = threading.Lock()
    _catalog = {}
    _expires = 0

    def __init__(self, state_dir=None):
        super().__init__(state_dir)
        self.fetcher = Fetcher()

    def _get(self, url):
        return html.fromstring(self.fetcher.get(url, timeout=12, retries=1))

    def categories(self):
        # Used to draw the source picker, including when other sites are offline.
        return [{"key": "all", "name": "全部绘本", "group": "书架"}] + [
            {"key": group + "-" + key, "name": label, "group": title}
            for group, (title, labels) in self._groups.items() for key, label in labels.items()]

    def _books(self):
        cls = type(self)
        with cls._lock:
            if time.monotonic() < cls._expires:
                return cls._catalog
            books = {}
            for card in self._get(self.home).xpath("//article[@data-book]"):
                href = card.xpath("string(./h3/a/@href)")
                slug = re.fullmatch(r"books/([a-z0-9-]+)/index\.html", href)
                count = re.match(r"\s*([1-9]\d*)\s*页", card.xpath('string(./p[@class="tag"])'))
                title = card.xpath("string(./h3/a)").strip()
                if not slug or not title or not count:
                    continue
                categories = {group + "-" + key: labels[key] for group, (_, labels) in self._groups.items()
                              for key in card.get("data-" + group, "").split() if key in labels}
                cover = urljoin(self.home, card.xpath('string(./a[@class="cover"]/img/@src)'))
                if not cover.startswith("https://phg1024.github.io/wukong-and-friends/covers/"):
                    cover = ""
                identifier = slug[1]
                comic = Comic(identifier, title, author=self.author, cover=cover, tags=list(categories.values()),
                              url=urljoin(self.home, href), source_key=self.key)
                books[identifier] = PictureBook(comic, frozenset(categories), int(count[1]),
                    card.xpath("string(./p[not(@class)])").strip(),
                    (title + " " + card.get("data-search", "")).casefold())
            if not books:
                raise MangaError("作者书架未返回中文绘本")
            cls._catalog = books
            cls._expires = time.monotonic() + 600
            return books

    @staticmethod
    def _page(books, page):
        start = (max(1, page) - 1) * 30
        return BrowsePage(books[start:start + 30], total=len(books))

    def browse(self, category="all", page=1):
        if category not in {item["key"] for item in self.categories()}:
            raise MangaError("未知的绘本分类")
        return self._page([book.comic for book in self._books().values()
                           if category == "all" or category in book.categories], page)

    def search(self, keyword, page=1):
        term = keyword.strip().casefold()
        if not term:
            return []
        hits = [book.comic for book in self._books().values()
                if term in book.keywords or any(term in tag for tag in book.comic.tags)]
        results = self._page(hits, page)
        # Search callers get the total on each Comic. Leave cached books immutable.
        return [replace(comic, total=results.total) for comic in results]

    def _book(self, identifier):
        book = self._books().get(identifier)
        if book is None:
            raise MangaError("作者书架中没有这本绘本")
        return book

    def comic_info(self, comic_id):
        book = self._book(comic_id)
        comic = book.comic
        return ComicDetails(comic.id, comic.title, author=self.author, cover=comic.cover, tags=comic.tags,
                            description=book.description, url=comic.url, sub_title="Peihong Guo · CC BY-NC-ND 4.0",
                            chapters=[Chapter(comic.id, comic.title, url=comic.url)])

    def chapters(self, comic_id):
        return self.comic_info(comic_id).chapters

    def images(self, comic_id, chapter_id):
        if chapter_id != comic_id:
            raise MangaError("所选章节与绘本不符")
        book = self._book(comic_id)
        document = self._get(book.comic.url)
        canonical = document.xpath('string(//link[@rel="canonical"]/@href)')
        if not canonical or urljoin(book.comic.url, canonical) not in (book.comic.url, book.comic.url.removesuffix("index.html")):
            raise MangaError("阅读页指向另一本绘本，请重新检查书目")
        raw = document.xpath('string(//script[@id="reader-data"])')
        try:
            pages = json.loads(raw)["pages"]
        except (ValueError, KeyError, TypeError) as exc:
            raise MangaError("作者阅读页没有可用的页序") from exc
        if not isinstance(pages, list) or len(pages) != book.page_count or not pages:
            raise MangaError("阅读页与作者公布的页数不符")
        urls = []
        for page in pages:
            src = page.get("src") if isinstance(page, dict) else None
            if not isinstance(src, str) or not re.fullmatch(
                r"https://phg1024\.github\.io/wukong-and-friends-releases/reader/[\w-]+\.(?:webp|png|jpe?g)", src
            ):
                raise MangaError("绘本页缺少作者发布的图片")
            urls.append(src)
        return urls
