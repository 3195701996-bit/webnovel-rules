"""Self-authored survey facsimile. Only the upstream HTTP transport is replaced."""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
import threading
from urllib.parse import urlsplit
from urllib.request import urlopen
from unittest.mock import patch

from PIL import Image, ImageDraw
from engine import opds

BASE = "https://survey-149.example/"
URL = BASE + "manifest"
TITLE = "河口测绘原簿"
ROWS = [("cover", "封面"), ("front", ""), ("east", "42"), ("west", "42"), ("fault", "43")]


def plate(name, small=False):
    w, h = (90, 120) if small else (450, 600)
    pic = Image.new("RGB", (w, h), "#f6f0dc")
    draw = ImageDraw.Draw(pic)
    ink = {"east": "#216a66", "west": "#a64c41"}.get(name, "#354c66")
    draw.rectangle((0, 0, w, h // 4), fill=ink)
    for i in range(1, 9):
        draw.line((w // 12, h // 4 + h * i // 14, w * 11 // 12, h // 4 + h * i // 14), fill="#a2afa8")
    draw.line([(0, h // 2), (w // 3, h * 2 // 3), (w // 2, h // 2), (w, h // 3)], fill=ink, width=4)
    draw.text((6, 8), "ESTUARY / " + name.upper(), fill="#ffffff")
    result = BytesIO()
    pic.save(result, "PNG")
    return result.getvalue()


def manifest(rows=ROWS):
    pages = []
    for name, label in rows:
        cid = BASE + "canvas/" + name
        pages.append({"id": cid, "type": "Canvas", "width": 450, "height": 600,
                      "label": {"zh": [label]} if label else {}, "thumbnail": [{"id": BASE + "thumb/" + name, "type": "Image"}],
                      "items": [{"type": "AnnotationPage", "items": [{"type": "Annotation", "motivation": "painting", "target": cid,
                                 "body": {"id": BASE + "image/" + name, "type": "Image", "width": 450, "height": 600}}]}]})
    return {"id": URL, "type": "Manifest", "label": {"zh": [TITLE]}, "items": pages}


class Survey:
    def __init__(self):
        self.calls = []
        self.online = True
        self.broken = True
        self.rows = list(ROWS)
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path
                owner.calls.append(path)
                if not owner.online:
                    self.send_error(503)
                    return
                if path in ("/pse-feed", "/long-feed"):
                    data = ('''<feed xmlns="http://www.w3.org/2005/Atom" xmlns:pages="http://vaemendis.net/opds-pse/ns">
                      <title>逐页测绘书目</title><entry><title>河流图册</title>
                      <link rel="http://vaemendis.net/opds-pse/stream" type="image/png"
                        href="plates/{pageNumber}/{maxWidth}" pages:count="4" pages:lastRead="2"/>
                      </entry></feed>''')
                    if path == "/long-feed":
                        data = data.replace('count="4"', 'count="1000"').replace('href="plates/', 'href="atlas/')
                    data = data.encode()
                elif path.startswith(("/plates/", "/atlas/")) and path.split("/")[-1] == "4096":
                    data = plate(("cover", "front", "east", "west")[int(path.split("/")[2]) % 4])
                elif path == "/manifest":
                    data = json.dumps(manifest(owner.rows)).encode()
                elif path == "/opds":
                    data = json.dumps({"metadata": {"title": "测绘书目"},
                        "publications": [{"metadata": {"title": TITLE}, "links": [{"rel": opds.ACQUIRE,
                            "type": 'application/ld+json;profile="http://iiif.io/api/presentation/3/context.json"', "href": URL}]}]}).encode()
                elif path == "/image/fault" and owner.broken:
                    self.send_error(503)
                    return
                elif path.startswith(("/image/", "/thumb/")):
                    data = plate(path.rsplit("/", 1)[1], path.startswith("/thumb"))
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.patch = patch.object(opds, "resource", self.transport)
        self.patch.start()

    @contextmanager
    def transport(self, url, limit, seconds, **kwargs):
        assert url.startswith(BASE), "unexpected upstream"
        try:
            with urlopen("http://127.0.0.1:%d" % self.server.server_port + urlsplit(url).path, timeout=3) as response:
                data = response.read(limit + 1)
        except OSError as e:
            raise opds.CatalogUnavailable("测绘馆暂停供图") from e
        assert len(data) <= limit
        yield url, "", BytesIO(data)

    def disconnect(self):
        self.online = False
        self.calls.clear()

    def close(self):
        self.patch.stop()
        self.server.shutdown()
        self.server.server_close()
        self.worker.join()
