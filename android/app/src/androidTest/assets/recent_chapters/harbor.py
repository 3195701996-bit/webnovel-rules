"""A loopback publisher shared by the Chrome and Android acceptance tests."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import shutil
from threading import Thread
from uuid import uuid4

from engine import source_mgr
from engine.app_utils import cache_key_of
from engine.fetcher import Fetcher


class Harbor:
    title = "白塔水位手记"
    quote = "白塔下的第三道刻线"

    def __init__(self, books):
        uid = "harbor141-" + uuid4().hex[:10]
        self.url = f"https://{uid}.example/harbor/"
        self.key = uid + "_edition"
        self.directory = Path(books, self.key)
        self.directory.mkdir(parents=True)
        self.recovered = False
        self.requests = []
        self.rule_file = Path(source_mgr.SOURCES_DIR, uid + ".json")
        self.rule_file.parent.mkdir(parents=True, exist_ok=True)
        rule = dict(uid=uid, bookSourceName=uid, bookSourceUrl=self.url,
                    ruleBookInfo={"name": "h1@text"},
                    ruleToc={"chapterList": "li", "chapterName": "a@text", "chapterUrl": "a@href"},
                    ruleContent={"content": "article p@text"})
        with self.rule_file.open("x", encoding="utf8") as out:
            json.dump(rule, out)
        chapters = []
        for n in range(1, 42):
            url = self.url + f"{n}.html"
            chapters.append(dict(name=self.name(n), url=url))
            self.cache(n).write_text(self.name(n) + "\n\n" + "\n".join(self.lines(n)), encoding="utf8")
        state = dict(book=dict(name=self.title, source_uid=uid, book_url=self.url),
                     chapters=chapters, completed=[c["url"] for c in chapters], failed={})
        (self.directory / "_state.json").write_text(json.dumps(state), encoding="utf8")
        publisher = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                publisher.requests.append(self.path)
                code, body = publisher.page(self.path)
                data = body.encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.worker = Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()
        self.previous = Fetcher.get

        def fetch(fetcher, url, **kwargs):
            if not url.startswith(self.url):
                return self.previous(fetcher, url, **kwargs)
            connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
            try:
                connection.request("GET", "/" + url[len(self.url):])
                response = connection.getresponse()
                raw = response.read()
                if response.status != 200:
                    raise OSError(f"publisher HTTP {response.status}")
                return raw.decode()
            finally:
                connection.close()
        Fetcher.get = fetch

    def cache(self, n):
        return self.directory / (cache_key_of(self.url + f"{n}.html") + ".cache")

    @staticmethod
    def name(n):
        return f"第{n}章 港口记录"

    def lines(self, n):
        if n == 40:
            return ["港口水尺为四十格。", self.quote + "在退潮时露出。"]
        return [f"第{n}次复测。", f"记录员将水位写入本地旧册第{n}页。"]

    def page(self, path):
        if path == "/":
            links = "".join(f'<li><a href="{n}.html">{self.name(n)}</a></li>' for n in range(1, 43))
            return 200, f"<h1>{self.title}</h1><ul>{links}</ul>"
        n = int(path[1:-5])
        if n == 41 and not self.recovered:
            return 503, "请稍后重试"
        lines = self.lines(n)
        if n == 40:
            lines[:1] = ["港口水尺为四十六格。", "校订说明已补录。"]
        return 200, "<article>" + "".join(f"<p>{line}</p>" for line in lines) + "</article>"

    def recover(self):
        self.recovered = True

    def visits(self):
        return ",".join(self.requests)

    def close(self):
        Fetcher.get = self.previous
        self.server.shutdown()
        self.worker.join()
        self.server.server_close()
        self.rule_file.unlink()
        shutil.rmtree(self.directory)


class RevisingHarbor(Harbor):
    """Three publisher editions; going offline closes the actual listening socket."""
    def __init__(self, books):
        super().__init__(books)
        self.release = "A"
        self.cache(40).write_text(self.name(40) + "\n\n" + self.body(), encoding="utf8")

    def body(self):
        return {"A": "甲版：潮位三格。", "B": "乙版：校准蓝色标尺。", "C": "丙版：换用红色浮标。"}[self.release]

    def publish(self, release):
        self.release = release

    def page(self, path):
        if path == "/40.html":
            return 200, "<article><p>" + self.body() + "</p></article>"
        return super().page(path)

    def disconnect(self):
        self.server.shutdown()
        self.server.server_close()
