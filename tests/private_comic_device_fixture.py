"""Actual HTTP storage services + stop controller for isolated Android QA."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import signal
import tempfile
from zipfile import ZipFile

from PIL import Image
from private_range_services import Services, Recorder


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("webdav", "s3"), required=True)
    parser.add_argument("--python", required=True)
    parser.add_argument("--weed", required=True)
    parser.add_argument("--settings-file", type=Path, required=True)
    parser.add_argument("--ports-file", type=Path, required=True)
    parser.add_argument("--evidence-file", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="prange-") as temporary:
        service = Services(Path(temporary), args.python, args.weed)
        proxy = None
        try:
            service.start()
            book = service.dav_root / "海岸画册.cbz"
            title = "海岸画册 · " + ("WebDAV" if args.provider == "webdav" else "S3")
            with ZipFile(book, "w") as cbz:
                cbz.writestr("ComicInfo.xml", f"<ComicInfo><Title>{title}</Title></ComicInfo>")
                for name, color in (("第2卷/01.jpg", "red"), ("第2卷/02.jpg", "blue"), ("第01话/01.jpg", "green")):
                    image = Image.new("RGB", (600, 900), color)
                    output = BytesIO(); image.save(output, "JPEG", quality=95)
                    cbz.writestr(name, output.getvalue())
            if args.provider == "s3":
                service.sdk("put", "本人书库/" + book.name, book)
            proxy = Recorder(service.dav if args.provider == "webdav" else service.s3)
            class Handler(BaseHTTPRequestHandler):
                def do_GET(self):
                    if self.path != "/stop":
                        self.send_error(404); return
                    proxy.close(); service.close()
                    self.send_response(200); self.end_headers(); self.wfile.write(b"stopped")
                def log_message(self, *args):
                    pass
            with HTTPServer(("127.0.0.1", 0), Handler) as controller:
                connection = dict(kind=args.provider, name=title, url="http://127.0.0.1:48668",
                                  username="fixture", password="local-only")
                if args.provider == "s3":
                    connection.update(bucket="reader-books", prefix="本人书库/", region="us-east-1",
                                      username="QA065READER", password="sample-only-read-065")
                descriptor = os.open(args.settings_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "w") as output:
                    json.dump(dict(connection=connection, stop="http://127.0.0.1:48669/stop"), output)
                args.ports_file.write_text(json.dumps(dict(smb=proxy.server_port, control=controller.server_port)))
                print("Owned private-comic fixture ready", flush=True)
                def stop(*unused):
                    raise KeyboardInterrupt()
                signal.signal(signal.SIGTERM, stop)
                try:
                    controller.serve_forever()
                except KeyboardInterrupt:
                    pass
        finally:
            args.settings_file.unlink(missing_ok=True)
            if proxy is not None:
                args.evidence_file.write_text(json.dumps(proxy.calls, indent=2))
                proxy.close()
            service.close()


if __name__ == "__main__":
    main()
