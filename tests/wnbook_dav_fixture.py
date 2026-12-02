"""Writable loopback-only WebDAV for personal package transfer acceptance."""
import argparse
from pathlib import Path
from urllib.parse import unquote, urlsplit

from dav_fixture import Handler, Library, ROOT, SUB


class WritableHandler(Handler):
    def name(self, path):
        prefix = ROOT + SUB + "/"
        path = unquote(urlsplit(path).path)
        if not path.startswith(prefix) or "/" in path[len(prefix):]:
            raise ValueError("unexpected test path")
        return path[len(prefix):]

    def do_PUT(self):
        if not self.authorized():
            return
        name = self.name(self.path)
        if self.headers.get("If-None-Match") != "*" or name in self.server.files:
            return self.reply(412)
        data = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.files[name] = data
        return self.reply(201)

    def do_MOVE(self):
        if not self.authorized():
            return
        source = self.name(self.path)
        dest = self.name(self.headers["Destination"])
        if self.headers.get("Overwrite") != "F" or dest in self.server.files:
            return self.reply(412)
        if self.server.mode == "move-failed":
            return self.reply(503)
        self.server.files[dest] = self.server.files.pop(source)
        if self.server.output:
            (self.server.output / dest).write_bytes(self.server.files[dest])
        self.reply(201)

    def do_DELETE(self):
        if not self.authorized():
            return
        self.server.files.pop(self.name(self.path), None)
        self.reply(204)


class PackageDav(Library):
    def __init__(self, output=None):
        super().__init__()
        self.RequestHandlerClass = WritableHandler
        self.output = output
        self.files = {p.name: p.read_bytes() for p in output.glob("*.wnbook")} if output else {}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path)
    parser.add_argument("port_file", type=Path)
    args = parser.parse_args()
    with PackageDav(args.directory) as server:
        args.port_file.write_text(str(server.server_port))
        try:
            server.serve_forever()
        finally:
            print(server.calls, flush=True)
