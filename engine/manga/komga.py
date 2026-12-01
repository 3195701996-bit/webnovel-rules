"""Read one explicitly connected Komga account through the normal manga pipeline."""
from dataclasses import dataclass

from .base import Chapter, ComicDetails, MangaAdapter, MangaError


@dataclass
class KomgaBook(Chapter):
    number: str = ""
    page_count: int = 0
    order: int = 0

    def row(self):
        return dict(id=self.id, name=self.name, group=self.group, number=self.number,
                    page_count=self.page_count, komga_order=self.order)


def _page_count(book):
    count = (book.get("media") or {}).get("pagesCount")
    if type(count) is not int or count < 0:
        raise MangaError("家庭书库返回了无效的册页数")
    return count


class Komga(MangaAdapter):
    key = "komga"
    name = "Komga 家庭书库"

    def _work(self, comic_id):
        from engine.komga_client import KomgaClient, split_work
        from engine.config import MANGA_STATE_DIR
        connection, series = split_work(comic_id)
        return KomgaClient.from_store(self.state_dir or MANGA_STATE_DIR, connection), series

    def _books(self, client, series):
        from engine.komga_client import item_id
        books = []
        seen = set()
        page = 0
        while True:
            result = client.get_json(f"series/{series}/books", {
                "page": page, "size": 100, "sort": "metadata.numberSort,asc", "deleted": "false",
            })
            rows = result.get("content")
            if not isinstance(rows, list) or result.get("number") != page:
                raise MangaError("家庭书库返回了无效的册目录")
            for row in rows:
                book_id = item_id(row.get("id"))
                if row.get("seriesId") != series or book_id in seen:
                    raise MangaError("家庭书库册目录发生变化，请刷新")
                seen.add(book_id)
                meta = row.get("metadata") or {}
                number = str(meta.get("number") or row.get("number") or "")
                group = f"第 {number} 册" if number else ""
                title = meta.get("title") or row.get("name") or group or book_id
                books.append(KomgaBook(book_id, title, group, number=number,
                                       page_count=_page_count(row), order=len(books)))
            if result.get("last") is True:
                return books
            if not rows or result.get("last") is not False:
                raise MangaError("家庭书库册目录分页不完整")
            page += 1

    def chapters(self, comic_id):
        return self._books(*self._work(comic_id))

    def comic_info(self, comic_id):
        client, series = self._work(comic_id)
        row = client.get_json(f"series/{series}")
        if row.get("id") != series:
            raise MangaError("家庭书库返回了不同的系列")
        meta = row.get("metadata") or {}
        aggregate = row.get("booksMetadata") or {}
        authors = dict.fromkeys(a["name"] for a in aggregate.get("authors", [])
                               if isinstance(a, dict) and a.get("name"))
        return ComicDetails(id=comic_id, title=meta.get("title") or row.get("name") or series,
                            author="、".join(authors), description=meta.get("summary") or "",
                            tags=list(dict.fromkeys([*meta.get("genres", []), *meta.get("tags", [])])),
                            update_time=row.get("lastModified") or "",
                            cover=f"/api/manga/komga/{comic_id}/cover", chapters=self._books(client, series))

    def _book(self, comic_id, chapter_id):
        from engine.komga_client import KomgaError, item_id
        book_id = item_id(chapter_id)
        client, series = self._work(comic_id)
        book = client.get_json(f"books/{book_id}")
        if book.get("id") != book_id or book.get("seriesId") != series:
            raise KomgaError("该册不属于当前家庭书库系列", 404)
        return client, _page_count(book)

    def images(self, comic_id, chapter_id):
        client, count = self._book(comic_id, chapter_id)
        pages = client.get_json(f"books/{chapter_id}/pages")
        if (not isinstance(pages, list) or len(pages) != count or
                any(not isinstance(page, dict) or page.get("number") != i
                    for i, page in enumerate(pages, 1))):
            raise MangaError("家庭书库页目录不完整，请刷新该册")
        base = f"/api/manga/komga/{comic_id}/chapter/{chapter_id}/img"
        return [f"{base}/{i}" for i in range(count)]

    def fetch_page(self, comic_id, chapter_id, index):
        client, count = self._book(comic_id, chapter_id)
        if not 0 <= index < count:
            raise MangaError("家庭书库页号越界")
        return client.get_image(f"books/{chapter_id}/pages/{index + 1}")

    def cover_image(self, comic_id):
        client, series = self._work(comic_id)
        return client.get_image(f"series/{series}/thumbnail")
