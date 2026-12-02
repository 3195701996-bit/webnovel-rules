"""Replay-only loopback DAV library for Chrome and Android (no upstream or remote writes)."""
import argparse
import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Event, Thread
from urllib.parse import quote, unquote
from xml.etree import ElementTree as ET

ROOT = "/cabinet/"
SUB = "港湾 图册"
TITLE = "流标观测"
BOOK = ("第1章 潮起\n岸边升起第一面信号旗。\n第2章 归航\n灯船回到第二座浮标。\n").encode()
AUTH = "Basic " + base64.b64encode(b"fixture:local-only").decode()
NS = "{DAV:}"


class Library(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, stop_after_get=False):
        super().__init__(("127.0.0.1", 0), Handler)
        self.files = {TITLE + ".txt": BOOK, "慢速.txt": BOOK, "未选择.txt": b"unused"}
        self.calls = []
        self.mode = ""
        self.started, self.release = Event(), Event()
        self.stop_after_get = stop_after_get
        self.redirect = "/unused"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, code, data=b"", **headers):
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        ok = self.headers.get("Authorization") == AUTH
        self.server.calls.append((self.command, self.path, ok, self.headers.get("Depth"), self.headers.get("If-Match")))
        if not ok:
            self.reply(401)
        elif self.server.mode == self.command + "-redirect":
            self.reply(302, Location=self.server.redirect)
        else:
            return True
        return False

    def do_PROPFIND(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if not self.authorized(): return
        folder = unquote(self.path)
        if self.headers.get("Depth") != "1" or folder not in (ROOT, ROOT + SUB + "/"):
            return self.reply(404)
        doc = ET.Element(NS + "multistatus")
        def item(href, directory, size=None):
            response = ET.SubElement(doc, NS + "response")
            ET.SubElement(response, NS + "href").text = quote(href, safe="/")
            s = ET.SubElement(response, NS + "propstat")
            props = ET.SubElement(s, NS + "prop")
            kind = ET.SubElement(props, NS + "resourcetype")
            if directory:
                ET.SubElement(kind, NS + "collection")
            else:
                ET.SubElement(props, NS + "getetag").text = '"fixture-v1"'
                ET.SubElement(props, NS + "getcontentlength").text = str(size)
            ET.SubElement(s, NS + "status").text = "HTTP/1.1 200 OK"
        item(folder, True)
        if folder == ROOT:
            item(folder + SUB + "/", True)
        else:
            for name, content in self.server.files.items(): item(folder + name, False, len(content))
        self.reply(207, ET.tostring(doc, encoding="utf-8"), **{"Content-Type":"application/xml"})

    def do_GET(self):
        if not self.authorized(): return
        prefix = ROOT + SUB + "/"
        path = unquote(self.path)
        name = path.removeprefix(prefix)
        if not path.startswith(prefix) or name not in self.server.files: return self.reply(404)
        if self.headers.get("If-Match") != '"fixture-v1"' or self.server.mode == "changed":
            return self.reply(412)
        data = self.server.files[name]
        if name == "慢速.txt":
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("ETag", '"fixture-v1"')
            self.end_headers()
            self.wfile.write(data[:5]); self.wfile.flush()
            self.server.started.set()
            self.server.release.wait(12)
            self.wfile.write(data[5:])
        elif self.server.mode == "short":
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("ETag", '"fixture-v1"')
            self.end_headers()
            self.wfile.write(data[:5])
        else:
            self.reply(200, data, ETag='"fixture-v1"')
        if self.server.stop_after_get and name == TITLE + ".txt":
            Thread(target=self.server.shutdown, daemon=True).start()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port-file", type=Path, required=True)
    parser.add_argument("--stop-after-get", action="store_true")
    args = parser.parse_args()
    with Library(args.stop_after_get) as server:
        args.port_file.write_text(str(server.server_port))
        try:
            server.serve_forever()
        finally:
            print(server.calls, flush=True)
