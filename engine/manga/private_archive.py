"""Version-bound personal CBZ books through the existing manga reader pipeline."""
from contextlib import contextmanager, suppress
from pathlib import Path
import socket
from threading import Event, Thread

from .base import Chapter, ComicDetails, MangaAdapter
from ..private_dav import DavError


class PrivateArchive(MangaAdapter):
    key = "private_cbz"
    name = "私有画册"

    @property
    def data_dir(self):
        from ..config import MANGA_STATE_DIR
        # MANGA_STATE_DIR lives under DATA_DIR/manga, independently of a reader's
        # chosen cache volume. The private connection database stays on device.
        return Path(self.state_dir or MANGA_STATE_DIR).parent.parent

    def _book(self, comic_id):
        from .. import private_file_store as store
        return store.comic(self.data_dir, comic_id)

    def comic_info(self, comic_id):
        catalog = self._book(comic_id)["catalog"]
        return ComicDetails(id=comic_id, title=catalog["title"], author=catalog.get("author", ""),
                            chapters=self.chapters(comic_id))

    def chapters(self, comic_id):
        return [Chapter(id=row["id"], name=row["name"], group="")
                for row in self._book(comic_id)["catalog"]["chapters"]]

    def images(self, comic_id, chapter_id):
        chapter = next((r for r in self._book(comic_id)["catalog"]["chapters"] if r["id"] == chapter_id), None)
        if chapter is None:
            raise DavError("私有画册章节不存在", 404)
        base = f"/api/manga/{self.key}/{comic_id}/chapter/{chapter_id}/img"
        return [f"{base}/{i}" for i in range(chapter["count"])]

    @contextmanager
    def _watch(self, sock, cancelled):
        from .downloader import _check_image_cancelled
        _check_image_cancelled(cancelled)
        stop = Event()
        def watch():
            while not stop.wait(.05):
                if cancelled and cancelled():
                    with suppress(OSError):
                        sock.shutdown(socket.SHUT_RDWR)
                    return
        worker = Thread(target=watch, daemon=True, name="private-comic-cancel")
        worker.start()
        try:
            yield
        finally:
            stop.set()
            worker.join(timeout=1)
            _check_image_cancelled(cancelled)

    def fetch_page_cancellable(self, comic_id, chapter_id, index, *, cancel_check=None):
        from .downloader import _check_image_cancelled
        from .. import private_file_store as store, private_comic
        _check_image_cancelled(cancel_check)
        book = self._book(comic_id)
        with store.database(self.data_dir) as conn:
            client = store.location(conn, book["root"])
        data, mime, _, _ = private_comic.page(client, book["path"], book["etag"], book["size"],
                                             chapter_id, index, monitor=lambda sock: self._watch(sock, cancel_check))
        return data, mime

    def fetch_page(self, comic_id, chapter_id, index):
        return self.fetch_page_cancellable(comic_id, chapter_id, index)
