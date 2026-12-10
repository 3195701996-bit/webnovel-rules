"""Owned loopback SMB + stop controller for PrivateSmbDeviceTest.

Writes random synthetic credentials to a new private file; never prints them.
Use adb reverse for device ports 48668 (SMB) and 48669 (stop controller).
"""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import signal
import tempfile
from io import BytesIO
from zipfile import ZipFile, ZIP_STORED

from smb_books_fixture import SmbBooksServer

TEXT = "第1章 出航\n" + "记录港口的潮位。\n" * 25 + "第2章 归航\n" + "灯船回到第二座浮标。\n" * 25
TITLE = "流标观测.txt"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--settings-file", type=Path, required=True)
    parser.add_argument("--ports-file", type=Path, required=True)
    parser.add_argument("--comic", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="wn4-smb-device-") as root, SmbBooksServer(Path(root)) as origin:
        folder = origin.share / "观测 & 海岸"
        folder.mkdir()
        (folder / TITLE).write_text(TEXT)
        (folder / "不导入.txt").write_text("leave on server")
        if args.comic:
            from PIL import Image
            with ZipFile(origin.share / "海岸画册.cbz", "w", compression=ZIP_STORED) as book:
                book.writestr("ComicInfo.xml", "<ComicInfo><Title>海岸画册</Title></ComicInfo>")
                for name, color in (("第2卷/01.jpg", "red"), ("第2卷/02.jpg", "blue"), ("第01话/01.jpg", "green")):
                    image = Image.new("RGB", (600, 900), color)
                    output = BytesIO(); image.save(output, "JPEG", quality=95)
                    book.writestr(name, output.getvalue())
        class Control(BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path != "/stop":
                    self.send_error(404)
                    return
                origin.close()
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"stopped")
            def log_message(self, *unused):
                pass
        with HTTPServer(("127.0.0.1", 0), Control) as control:
            settings = origin.connection()
            settings["url"] = "smb://127.0.0.1:48668/books/"
            digest = hashlib.sha256(TEXT.encode()).hexdigest()
            # Exclusive creation prevents overwriting an unrelated file.
            fd = os.open(args.settings_file, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            try:
                with os.fdopen(fd, "w") as output:
                    json.dump(dict(connection=settings, stop="http://127.0.0.1:48669/stop",
                                   key="local_" + digest, sha256=digest), output)
                args.ports_file.write_text(json.dumps(dict(smb=origin.port, control=control.server_port)))
                print("Owned SMB device fixture ready", flush=True)
                def stop(*unused):
                    raise KeyboardInterrupt()
                signal.signal(signal.SIGTERM, stop)
                try:
                    control.serve_forever()
                except KeyboardInterrupt:
                    pass
            finally:
                args.settings_file.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
