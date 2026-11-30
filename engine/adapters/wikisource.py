"""Selected complete editions of Chinese classics on Chinese Wikisource."""
import json
from urllib.parse import quote, unquote, urlencode, urlsplit

from lxml import html
from requests.exceptions import SSLError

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
    "西遊記": ("西游记", "吳承恩", "吴承恩"),
    "水滸傳 (70回本)": ("水浒传 (70回本)", "施耐庵 著，金聖歎 評", "施耐庵 著，金圣叹 评", "金聖嘆"),
    "水滸傳 (100回本)": ("水浒传 (100回本)", "施耐庵、羅貫中 著，李卓吾 評", "施耐庵、罗贯中 著，李卓吾 评"),
    "水滸傳 (120回本)": ("水浒传 (120回本)", "施耐庵", "施耐庵"),
    "鏡花緣": ("镜花缘", "李汝珍", "李汝珍"),
    "封神演義": ("封神演义", "陳仲琳（或作許仲琳）", "陈仲琳（或作许仲琳）"),
    "兒女英雄傳": ("儿女英雄传", "文康", "文康"),
    "警世通言": ("警世通言", "馮夢龍", "冯梦龙"),
    "喻世明言": ("喻世明言", "馮夢龍", "冯梦龙"),
    "二刻拍案驚奇": ("二刻拍案惊奇", "凌濛初", "凌蒙初"),
    "官場現形記": ("官场现形记", "李寶嘉、歐陽巨源", "李宝嘉、欧阳巨源", "李伯元"),
    "說岳全傳": ("说岳全传", "錢彩、金豐", "钱彩、金丰"),
    "二十年目睹之怪現狀": ("二十年目睹之怪现状", "吳趼人", "吴趼人"),
    "三俠五義": ("三侠五义", "石玉昆"),
    "綠野仙蹤": ("绿野仙踪", "李百川"),
    "好逑傳": ("好逑传", "名教中人"),
}
USER_AGENT = "WebnovelRules/4.0 (https://github.com/3195701996-bit/webnovel-rules)"


def _url(title):
    return SITE + "/wiki/" + quote(title.replace(" ", "_"), safe="/")


def _title(url):
    parts = urlsplit(url)
    if parts.netloc != "zh.wikisource.org" or parts.scheme != "https" or not parts.path.startswith("/wiki/"):
        raise ValueError("需要中文维基文库的作品地址")
    title = unquote(parts.path[6:]).replace("_", " ")
    if title.split("/", 1)[0] not in EDITIONS:
        raise ValueError("此版本尚未纳入古典小说书目")
    return title


class Adapter(BaseSourceAdapter):
    catalog_categories = {"catalog:all": "古典小说选本", "catalog:water-margin": "水浒传各版本",
                          "catalog:sanyan-erpa": "三言二拍"}

    def browse_catalog(self, key, page):
        if page != 1:
            return []
        rows = self.search("古典小说")
        if key == "catalog:water-margin":
            return [row for row in rows if row["name"].startswith("水滸傳 (")]
        if key == "catalog:sanyan-erpa":
            return [row for row in rows if row["author"] in ("馮夢龍", "凌濛初")]
        return rows

    def search(self, keyword, page=1):
        term = "".join(keyword.split())
        if not term or page != 1:
            return []
        hits = []
        for title, (alias, author, *aliases) in EDITIONS.items():
            titles = (title, alias, "封神榜") if title == "封神演義" else (title, alias)
            if any(term in "".join(word.split()) for word in titles):
                field = "name"
            elif any(term in "".join(word.split()) for word in (author, *aliases)):
                field = "author"
            elif term in {"古典小说", "古典小說"}:
                field = "category"
            else:
                continue
            hits.append(dict(name=title, author=author, kind="古典小说", book_url=_url(title),
                             intro="", cover="", source_uid=self.source["uid"],
                             source_name=self.source["bookSourceName"], catalog_match=field))
        return hits

    def _article(self, title):
        query = urlencode(dict(action="parse", page=title, prop="text", format="json", formatversion=2))
        url = SITE + "/w/api.php?" + query
        options = dict(timeout=12, retries=1, extra_headers={"User-Agent": USER_AGENT})
        try:
            raw = self._get(url, **options)
        except SSLError as exc:
            if "UNEXPECTED_EOF_WHILE_READING" not in str(exc):
                raise
            # An interrupted TLS stream contains no page. Repeat this idempotent
            # read once at the same official URL, retaining certificate validation.
            raw = self._get(url, **options)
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
        # Edition headers may mention a later chapter before its place in the contents.
        links = root.xpath('.//a[starts-with(@title, $prefix) and starts-with(@href, "/wiki/") '
                           'and not(contains(concat(" ", normalize-space(@class), " "), " new "))]',
                           prefix=title + "/")
        header = set(root.xpath('.//*[@id="headerContainer"]//a'))
        in_contents = {node.get("title") for node in links if node not in header}
        for node in links:
            child = node.get("title")
            if node in header and child in in_contents:
                continue
            if child.count("/") != 1:
                continue
            label = node.text_content().strip() or child.split("/")[1]
            if title == "三俠五義":
                # The number and caption link to the same page from adjacent cells.
                caption = node.xpath('string(../following-sibling::td[1]/a[@href=$href])',
                                     href=node.get("href")).strip()
                if caption:
                    label += "　" + caption
            elif title == "好逑傳" and node.getparent().tag == "li":
                # The unlinked caption follows the number in the same list item.
                label += (node.tail or "").rstrip()
            # This edition's index links both 57 and 58 to /57. The chapter
            # heading and navigation from both adjacent pages confirm /58.
            if child == "官場現形記/57" and label == "第五十八回":
                child = "官場現形記/58"
            chapters.setdefault(child, {"name": label, "url": _url(child)})
        if not chapters:
            raise ValueError("维基文库目录为空")
        return list(chapters.values())

    def get_content(self, chapter_url):
        title = _title(chapter_url)
        if "/" not in title:
            raise ValueError("需要章节地址")
        root = self._article(title)
        for node in root.xpath('.//style | .//script | .//table | .//*[@id="headerContainer"] | '
                               './/*[contains(concat(" ", normalize-space(@class), " "), " licenseContainer ")] | '
                               './/*[contains(concat(" ", normalize-space(@class), " "), " ws-noexport ")] | '
                               './/*[contains(concat(" ", normalize-space(@class), " "), " mw-editsection ")]'):
            node.drop_tree()
        blocks = root.xpath('.//p[not(ancestor::dl)] | .//dl[not(ancestor::p or ancestor::dl)]')
        text = "\n\n".join(t for node in blocks if (t := node.text_content().strip()))
        if not text:
            raise ValueError("这篇维基文库章节未提供可读段落")
        return text
