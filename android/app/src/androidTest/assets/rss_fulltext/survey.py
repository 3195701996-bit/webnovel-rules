"""Authored service-bulletin fixture. Only its reserved host maps to the test HTTP server."""
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from unittest.mock import patch
from urllib.parse import urlsplit

from requests.adapters import HTTPAdapter

from engine import opds

BASE = "https://bulletins.example"
TITLES = ("水尺复核", "基准校准", "封存记录")
SUMMARY = "码头水尺已复核。"
FULL = "现场三组测量结果一致，工程师签认了复测记录。"
SUPPLIED = "检定证书和基准偏差均已归档。"
FALLBACK = "封存记录仅公布摘要。"


class Publisher:
    def __init__(self):
        self.hits = []
        self.offline = False
        self.feed_body = f"""<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">
          <channel><title>河口检定通报</title>
          <item><title>{TITLES[0]}</title><guid isPermaLink="false">gauge</guid>
          <link>{BASE}/gauge</link><description>{SUMMARY}</description></item>
          <item><title>{TITLES[1]}</title><guid isPermaLink="false">bench</guid>
          <link>{BASE}/bench</link><description>校准简讯。</description><content:encoded>{SUPPLIED}</content:encoded></item>
          <item><title>{TITLES[2]}</title><guid isPermaLink="false">seal</guid>
          <link>{BASE}/seal</link><description>{FALLBACK}</description></item>
          </channel></rss>"""
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                fixture.hits.append(self.path)
                if fixture.offline:
                    self.send_error(503)
                    return
                if self.path.endswith(".rss"):
                    text = fixture.feed_body
                    if self.path.startswith("/other"):
                        text = text.replace("河口检定通报", "另一订阅")
                    mime = "application/rss+xml"
                elif self.path == "/gauge":
                    text = f"<html><nav>返回站点</nav><article><p>{FULL}</p></article></html>"
                    mime = "text/html"
                else:
                    self.send_error(403)
                    return
                body = text.encode()
                self.send_response(200)
                self.send_header("Content-Type", mime + "; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.cleanup = ExitStack()
        self.cleanup.callback(thread.join)
        self.cleanup.callback(server.server_close)
        self.cleanup.callback(server.shutdown)

        class LocalPlate(HTTPAdapter):
            def send(self, request, **options):
                assert request.url.startswith(BASE + "/")
                request.url = f"http://127.0.0.1:{server.server_port}" + urlsplit(request.url).path
                options["proxies"] = {}
                return super().send(request, **options)

        def pin(session, url):
            assert url.startswith(BASE + "/")
            session.mount(BASE + "/", LocalPlate())

        self.cleanup.enter_context(patch.object(opds, "pin_curl_session", pin))
        self.cleanup.enter_context(patch.object(opds, "url_is_public_resolved",
                                                lambda u: (u.startswith(BASE + "/"), "test publisher")))

    def close(self):
        self.cleanup.close()
