"""Selected complete editions of Chinese classics on Chinese Wikisource."""
import json
from urllib.parse import quote, unquote, urlencode, urlsplit

from lxml import html

from . import BaseSourceAdapter

SITE = "https://zh.wikisource.org"
# Different editions can have different chapter numbering. Keep edition titles stable.
EDITIONS = {
    "三國演義": ("三国演义", "羅貫中", "罗贯中"),
    "紅樓夢": ("红楼梦", "曹雪芹", "曹雪芹"),
    "儒林外史": ("儒林外史", "吳敬梓", "吴敬梓"),
    "隋唐演義": ("隋唐演义", "褚人獲", "褚人获"),
    "醒世恆言": ("醒世恒言", "馮夢龍", "冯梦龙"),
    "初刻拍案驚奇": ("初刻拍案惊奇", "凌濛初", "凌蒙初"),
    "老殘遊記": ("老残游记", "劉鶚", "刘鹗"),
    "孽海花": ("孽海花", "曾樸", "曾朴"),
}
USER_AGENT = "WebnovelRules/4.0 (https://github.com/3195701996-bit/webnovel-rules)"


def _url(title):
    return SITE + "/wiki/" + quote(title, safe="/")


def _title(url):
    parts = urlsplit(url)
    if parts.netloc != "zh.wikisource.org" or parts.scheme != "https" or not parts.path.startswith("/wiki/"):
        raise ValueError("需要中文维基文库的作品地址")
    title = unquote(parts.path[6:])
    if title.split("/", 1)[0] not in EDITIONS:
        raise ValueError("此版本尚未纳入古典小说书目")
    return title


class Adapter(BaseSourceAdapter):
    def search(self, keyword, page=1):
        term = keyword.strip()
        if not term or page != 1:
            return []
        return [dict(name=title, author=author, kind="古典小说", book_url=_url(title),
                     intro="", cover="", source_uid=self.source["uid"],
                     source_name=self.source["bookSourceName"])
                for title, (alias, author, author_alias) in EDITIONS.items()
                if term in {"古典小说", "古典小說"} or any(term in word for word in (title, alias, author, author_alias))]

    def _article(self, title):
        query = urlencode(dict(action="parse", page=title, prop="text", format="json", formatversion=2))
        raw = self._get(SITE + "/w/api.php?" + query, timeout=12, retries=1,
                        extra_headers={"User-Agent": USER_AGENT})
        article = json.loads(raw).get("parse", {})
        if article.get("title") != title or not article.get("text"):
            raise ValueError("维基文库未返回所选版本的页面")
        return html.fromstring(article["text"])

    def get_book(self, book_url, fast=False):
        title = _title(book_url)
        if title not in EDITIONS:
            raise ValueError("作品详情需要整本书的地址")
        return dict(name=title, author=EDITIONS[title][1], kind="古典小说", toc_url=_url(title))

    def get_toc(self, book):
        title = _title(book.book_url)
        root = self._article(title)
        chapters = {}
        for node in root.xpath('.//a[starts-with(@title, $prefix)]', prefix=title + "/"):
            child = node.get("title")
            if "new" in node.get("class", "").split() or child.count("/") != 1:
                continue
            if node.get("href", "").startswith("/wiki/"):
                chapters.setdefault(child, {"name": node.text_content().strip() or child.split("/")[1],
                                            "url": _url(child)})
        if not chapters:
            raise ValueError("维基文库目录为空")
        return list(chapters.values())

    def get_content(self, chapter_url):
        title = _title(chapter_url)
        if "/" not in title:
            raise ValueError("需要章节地址")
        root = self._article(title)
        for node in root.xpath('.//style | .//script | .//table | .//*[@id="headerContainer"] | '
                               './/*[contains(concat(" ", normalize-space(@class), " "), " ws-noexport ")] | '
                               './/*[contains(concat(" ", normalize-space(@class), " "), " mw-editsection ")]'):
            node.drop_tree()
        blocks = root.xpath('.//p[not(ancestor::dl)] | .//dl[not(ancestor::p or ancestor::dl)]')
        text = "\n\n".join(t for node in blocks if (t := node.text_content().strip()))
        if not text:
            raise ValueError("这篇维基文库章节未提供可读段落")
        return text
