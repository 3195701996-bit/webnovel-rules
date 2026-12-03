"""Authored fixtures. Requests to the one reserved publisher are served by loopback HTTP."""
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread
from unittest.mock import patch
from urllib.parse import urlsplit

from requests.adapters import HTTPAdapter

from engine import opds

BASE = "https://acoustics.example"
FEED = BASE + "/field.rss"


class Publisher:
    def __init__(self, mp3, m4b):
        self.mp3, self.m4b = bytes(mp3), bytes(m4b)
        self.replaced = self.offline = self.hold = False
        self.waiting, self.release = Event(), Event()
        self.hits = []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                owner.hits.append(self.path)
                if owner.offline:
                    self.send_error(503)
                    return
                if self.path.endswith(".rss"):
                    link = ('url="take2.m4b" type="audio/mp4"' if owner.replaced else
                            f'url="take1.mp3" type="audio/mpeg" length="{len(owner.mp3)}"')
                    media = "application/rss+xml"
                    data = f"""<rss version="2.0"><channel><title>声学校准简报</title>
                        <item><guid isPermaLink="false">note</guid><title>仪器记录</title><description>校准笔记。</description></item>
                        <item><guid isPermaLink="false">tone</guid><title>港口声样</title><description>本期采样记录。</description>
                        <enclosure {link}/></item>
                        <item><guid isPermaLink="false">missing</guid><title>失效录音</title><description>原始测量摘要。</description>
                        <enclosure type="audio/mpeg" url="gone.mp3"/></item></channel></rss>""".encode()
                elif self.path == "/take1.mp3":
                    data, media = owner.mp3, "audio/mpeg"
                elif self.path == "/take2.m4b":
                    data, media = owner.m4b, "audio/mp4"
                else:
                    self.send_error(404)
                    return
                if owner.hold and self.path == "/take1.mp3":
                    owner.waiting.set()
                    owner.release.wait(10)
                self.send_response(200)
                self.send_header("Content-Type", media)
                if self.path != "/take2.m4b":
                    self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()

        class Transport(HTTPAdapter):
            def send(self, request, **options):
                assert request.url.startswith(BASE + "/")
                request.url = f"http://127.0.0.1:{server.server_port}" + urlsplit(request.url).path
                options["proxies"] = {}
                return super().send(request, **options)

        def pin(session, url):
            assert url.startswith(BASE + "/")
            session.mount(BASE + "/", Transport())

        self.stack = ExitStack()
        self.stack.callback(thread.join)
        self.stack.callback(server.server_close)
        self.stack.callback(server.shutdown)
        self.stack.enter_context(patch.object(opds, "pin_curl_session", pin))
        self.stack.enter_context(patch.object(opds, "url_is_public_resolved", lambda u: (u.startswith(BASE + "/"), "")))

    def close(self):
        self.release.set()
        self.stack.close()
