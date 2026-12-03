"""Three authored calibration cards served solely by the instrumentation process."""
import hashlib
import json
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
from threading import Event, Thread
from unittest.mock import patch

import requests
from PIL import Image

from engine.manga.downloader import ImageDownloader, mark_processed_for_dir
from engine.manga.jm import Jm
from server import state

CID = "12175"
COLORS = [(31, 123, 113), (168, 98, 56), (63, 92, 169)]


def card(color, n):
    image = Image.new("RGB", (192, 240), color)
    for y in range(image.height):
        for x in range(12):
            image.putpixel((x, y), ((x * y + n) % 256, y, (x + n * y) % 256))
    with BytesIO() as stream:
        image.save(stream, "PNG")
        return stream.getvalue()


class Sample:
    def __init__(self, mode):
        self.mode = mode
        self.hits = []
        self.holding = Event()
        self.release = Event()
        self.chapter = Path(state.MANGA_DOWNLOADS_DIR) / "jm" / CID / CID
        self.cards = [card(color, i) for i, color in enumerate(COLORS)]
        self.old = [card((90, 90, 90), i + 12) for i in range(3)]
        self.marker = b'{"jm":{"version":1}}'
        sample = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                sample.hits.append(self.path)
                if sample.mode == "offline":
                    self.send_error(503)
                    return
                if self.path == "/manifest":
                    data = json.dumps([f"https://cards.example/{i}.png" for i in range(3)]).encode()
                    media = "application/json"
                else:
                    i = int(self.path[1])
                    if i == 1 and sample.mode == "fail":
                        self.send_error(503)
                        return
                    if i == 1 and sample.mode == "hold":
                        sample.holding.set()
                        sample.release.wait(60)
                    data, media = sample.cards[i], "image/png"
                self.send_response(200)
                self.send_header("Content-Type", media)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.local = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.stack = ExitStack()
        self.stack.callback(thread.join)
        self.stack.callback(server.server_close)
        self.stack.callback(server.shutdown)

        class Source(Jm):
            def images(self, comic_id, chapter_id):
                assert comic_id == chapter_id == CID
                r = requests.get(sample.local + "/manifest", timeout=3)
                r.raise_for_status()
                return r.json()

            def image_url(self, url):
                return url

            def note_image_result(self, *args, **kwargs):
                pass

        adapter = Source(state_dir=str(self.chapter.parent.parent.parent.parent))
        self.adapter = adapter
        self.stack.enter_context(patch.object(state, "_manga_adapter", lambda source: adapter if source == "jm" else None))

        def get_page(downloader, url, headers, timeout, cancel_check):
            assert url.startswith("https://cards.example/")
            return requests.get(sample.local + "/" + url.rsplit("/", 1)[1], timeout=55)

        self.stack.enter_context(patch.object(ImageDownloader, "_fetch_page", get_page))

    def seed(self):
        self.chapter.mkdir(parents=True, exist_ok=True)
        (self.chapter.parent / "_info.json").write_text(json.dumps({
            "source": "jm", "comic_id": CID, "title": "光学校准卡",
            "chapters": [{"id": CID, "name": "三张色卡", "download_page_count": 3}]}))
        (self.chapter / "_processed.json").write_bytes(self.marker)
        for i, data in enumerate(self.old):
            (self.chapter / f"{i:04}.png").write_bytes(data)

    def seed_truncated(self, page=0):
        self.seed()
        with BytesIO() as stream:
            Image.effect_noise((256, 256), 30).convert("RGB").save(stream, "JPEG")
            jpeg = stream.getvalue()
        broken = jpeg[:len(jpeg) // 2]
        assert len(broken) > 4096
        (self.chapter / f"{page:04}.png").write_bytes(broken)
        mark_processed_for_dir(str(self.chapter), self.adapter, CID, CID, strict=True)

    def original(self):
        return ((self.chapter / "_processed.json").read_bytes() == self.marker
                and self.hashes() == [hashlib.sha256(data).hexdigest() for data in self.old])

    def incomplete(self):
        from server import manga_api
        staging = Path(manga_api._repair_staging_base(str(self.chapter))) / "jm" / CID / CID
        return sorted(p.name for p in staging.glob("*.png")) == ["0000.png"]

    def hashes(self):
        return [hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(self.chapter.glob("*.png"))]

    def close(self):
        self.release.set()
        self.stack.close()
