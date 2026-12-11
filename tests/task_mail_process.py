"""Real self-hosted runtime, with an offline source whose response the test controls."""
import os
import sys
import time
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace


def local_only(event, args):
    if event == "socket.connect" and isinstance(args[1], tuple) and args[1][0] not in {"127.0.0.1", "::1"}:
        raise AssertionError("Non-loopback connection in mail acceptance test")


def main():
    # If the CI host stalls before HTTP readiness, retain its actual stack in
    # the owned server log instead of reporting only a health-poll timeout.
    import faulthandler
    import signal
    if hasattr(signal, 'SIGUSR1'):
        faulthandler.register(signal.SIGUSR1, all_threads=True)
    sys.addaudithook(local_only)
    from PIL import Image

    import app
    from engine.crawler import Book, SourceCrawler
    from engine.manga import downloader
    from engine.manga.base import Chapter, ComicDetails
    from server import state

    data = Path(os.environ["WR_DATA_DIR"])
    source = {"uid": "mail-test", "bookSourceUrl": "https://library.example", "bookSourceName": "验收书源"}
    state.get_by_uid = lambda uid: source if uid == "mail-test" else None

    def gate(name):
        (data / (name + ".started")).touch()
        until = time.monotonic() + 60
        while not (data / (name + ".release")).exists():
            if time.monotonic() >= until:
                raise TimeoutError("Fixture gate timed out")
            time.sleep(.03)

    class Comic:
        key, name, concurrent = "baozi", "隔离漫画源", 1

        def comic_info(self, cid):
            return ComicDetails(id=cid, title="灯塔图录", chapters=[Chapter("c1", "灯室"), Chapter("c2", "礁岸")])

        def images(self, cid, chapter):
            gate(chapter)
            return ["https://library.example/" + chapter + ".jpg"]

        def image_headers(self, url):
            return {}

        def image_url(self, url):
            return url

    image = BytesIO()
    Image.new("RGB", (600, 900), (64, 79, 102)).save(image, format="JPEG")
    state._manga_dl._adapter_pool = {"baozi": Comic()}
    downloader.fetch_image_checked = lambda *args, **kwargs: SimpleNamespace(
        status_code=200, headers={"Content-Type": "image/jpeg"}, content=image.getvalue())

    def get_book(self, url):
        b = Book(source, url)
        b.name = "港口手记 " + url.rsplit("/", 1)[1]
        return b

    def get_toc(self, book):
        name = book.book_url.rsplit("/", 1)[1]
        gate(name)
        if name != "empty":
            book.chapters = [{"name": "潮汐", "url": book.book_url + "/1"},
                             {"name": "航标", "url": book.book_url + "/2"}]
            book.chapter_count = len(book.chapters)

    SourceCrawler.get_book = get_book
    SourceCrawler.get_toc = get_toc
    SourceCrawler.get_content = lambda self, url: "合成书库的本地章节正文。" * 20
    app.main()


if __name__ == "__main__":
    main()
