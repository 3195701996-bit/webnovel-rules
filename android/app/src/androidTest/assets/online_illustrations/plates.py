"""Self-authored HTML and PNG plates, served only by a temporary loopback publisher."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from threading import Thread
from uuid import uuid4
import shutil

import requests
from PIL import Image
from engine import source_mgr
from engine.app_utils import book_key_of
from engine.fetcher import Fetcher


class Plates:
    def __init__(self, books):
        self.uid = 'plates-' + uuid4().hex[:8]
        self.title = '双灯图志' + self.uid[-4:]
        # Only this exact fixture URL prefix is routed to the loopback HTTP server.
        self.base = 'https://93.184.216.34/' + self.uid + '/'
        self.url = self.base + 'book.html'
        self.key = book_key_of(self.uid, self.url)
        self.directory = Path(books, self.key)
        self.requests = []
        self.attempts = []
        self.off = False
        self.blue_available = False
        self.rule = dict(uid=self.uid, bookSourceName=self.uid, bookSourceUrl=self.base,
                         searchUrl=self.base + 'search?q={{key}}',
                         ruleSearch=dict(bookList='li a', name='text', bookUrl='href'),
                         ruleBookInfo=dict(name='h1@text'),
                         ruleToc=dict(chapterList='li a', chapterName='text', chapterUrl='href'),
                         ruleContent=dict(content='article@text'), concurrentRate='1')
        self.rule_file = Path(source_mgr.SOURCES_DIR, self.uid + '.json')
        self.rule_file.parent.mkdir(parents=True, exist_ok=True)
        with self.rule_file.open('x') as out:
            json.dump(self.rule, out)
        self.pixels = {}
        for folder, color in [('red', (211, 51, 61)), ('blue', (29, 114, 189))]:
            output = BytesIO()
            Image.new('RGB', (120, 80), color).save(output, 'PNG')
            self.pixels['art/' + folder + '/plate.png'] = output.getvalue()
        publisher = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                code, data = publisher.page(self.path[1:])
                if isinstance(data, str):
                    data = data.encode()
                self.send_response(code)
                self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                self.wfile.write(data)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.worker = Thread(target=self.server.serve_forever, daemon=True)
        self.worker.start()

        self.previous = Fetcher.get
        self.previous_send = requests.Session.send
        def read(url):
            self.attempts.append(url[len(self.base):])
            connection = HTTPConnection('127.0.0.1', self.server.server_port, timeout=4)
            try:
                connection.request('GET', '/' + url[len(self.base):])
                reply = connection.getresponse()
                return reply.status, reply.read()
            finally:
                connection.close()

        def fetch(fetcher, url, **kw):
            if not url.startswith(self.base):
                return self.previous(fetcher, url, **kw)
            code, body = read(url)
            if code != 200:
                raise OSError('test publisher offline')
            return body.decode()

        def send(session, request, **kw):
            if not request.url.startswith(self.base):
                return self.previous_send(session, request, **kw)
            result = requests.Response()
            result.status_code, body = read(request.url)
            result.raw = BytesIO(body)
            result.url = request.url
            return result
        Fetcher.get = fetch
        requests.Session.send = send

    def page(self, path):
        self.requests.append(path)
        if self.off:
            return 503, 'offline'
        if path.startswith('search?'):
            return 200, f'<ul><li><a href="{self.url}">{self.title}</a></li></ul>'
        if path == 'book.html':
            return 200, f'<h1>{self.title}</h1><ul><li><a href="chap/1.html">第一章 双灯</a></li><li><a href="chap/2.html">第二章 航线</a></li></ul>'
        if path == 'chap/1.html':
            return 200, ('<aside><figure><img src="../outside.png"></figure></aside><article>'
                         '<p>先看西岸。</p><figure><img src="../art/red/plate.png" alt="西岸红灯"></figure>'
                         '<p>再看东岸。</p><figure><img data-src="../art/blue/plate.png" alt="东岸蓝灯"></figure>'
                         '<p>记录完毕。</p><figure class="ad"><img src="../promo.png"></figure>'
                         '<img src="../unknown.png"><img class="icon" src="../icon.png"></article>')
        if path == 'chap/2.html':
            return 200, '<article><p>这段航线仅有文字。</p></article>'
        if path in self.pixels:
            if 'blue/' in path and not self.blue_available:
                return 503, '暂时缺图'
            return 200, self.pixels[path]
        return 404, 'not found'

    def recover(self):
        self.blue_available = True

    def offline(self):
        if not self.off:
            self.off = True
            self.server.shutdown()
            self.worker.join()
            self.server.server_close()

    def visits(self):
        return ','.join(self.attempts)

    def close(self):
        requests.Session.send = self.previous_send
        Fetcher.get = self.previous
        self.offline()
        self.rule_file.unlink()
        if self.directory.is_dir():
            shutil.rmtree(self.directory)
