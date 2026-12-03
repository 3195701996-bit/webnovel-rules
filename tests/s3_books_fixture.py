"""Seed a dedicated loopback object service and observe the application's actual S3 requests."""

import argparse
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from io import BytesIO
from zipfile import ZipFile
import json
from threading import Thread
from urllib.parse import parse_qs, unquote, urlsplit

BUCKET = "reader-books"
PREFIX = "本人书库/"
SUB = "海港 % 号"
TITLE = "潮汐 #1%?.txt"
TEXT = "第1章 出港\n水手检查了潮尺。\n\n第2章 归航\n灯船回到第二座浮标。\n"
ACCESS = "QA065READER"
SECRET = "sample-only-read-065"


def endpoint(address):
    url = urlsplit(address)
    if url.scheme != "http" or url.hostname != "127.0.0.1" or url.path not in ("", "/"):
        raise ValueError("验收仅使用独立回环服务")
    return url


def seed(address):
    import boto3
    from botocore.config import Config
    from botocore.exceptions import ClientError

    endpoint(address)
    s3 = boto3.client(
        "s3",
        endpoint_url=address,
        region_name="us-east-1",
        aws_access_key_id="QA065SEED",
        aws_secret_access_key="sample-only-seed-065",
        config=Config(s3={"addressing_style": "path"}),
    )
    try:
        s3.create_bucket(Bucket=BUCKET)
    except ClientError as exc:
        if exc.response["Error"]["Code"] != "BucketAlreadyOwnedByYou":
            raise
    base = PREFIX + SUB + "/"
    for index in range(100):
        s3.put_object(Bucket=BUCKET, Key=base + f"{index:03}.bin", Body=b"x")
    # Reuse the authored EPUB and one of its real, decodable JPEG plates for CBZ.
    epub = (
        Path(__file__).resolve().parents[1] / "android/app/src/androidTest/assets/anthology/b.epub"
    ).read_bytes()
    comic = BytesIO()
    with ZipFile(BytesIO(epub)) as source, ZipFile(comic, "w") as cbz:
        cbz.writestr("01.jpg", source.read("EPUB/cover.jpg"))
    for suffix, contents in [("章图.epub", epub), ("单页.cbz", comic.getvalue())]:
        s3.put_object(Bucket=BUCKET, Key=PREFIX + "附录/" + suffix, Body=contents)
    for key, body in [
        (base + TITLE, TEXT.encode()),
        (base + "留在桶中.epub", b"unselected"),
        (PREFIX + "转移包.wnbook", b"unsupported"),
        ("其它书库/另一册.txt", b"outside"),
    ]:
        s3.put_object(Bucket=BUCKET, Key=key, Body=body)


class Recorder(ThreadingHTTPServer):
    def __init__(self, address, origin, *, stop_after_get=False):
        remote = endpoint(origin)
        self.seen = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                target = urlsplit(self.path)
                listing = parse_qs(target.query)
                record = dict(
                    method="LIST" if listing else "GET",
                    path=unquote(target.path),
                    prefix=listing.get("prefix", [""])[0],
                    continued="continuation-token" in listing,
                    conditional=bool(self.headers.get("If-Match")),
                )
                self.server.seen.append(record)
                conn = HTTPConnection(remote.hostname, remote.port, timeout=10)
                try:
                    conn.request("GET", self.path, headers=dict(self.headers.items()))
                    response = conn.getresponse()
                    body = response.read()
                    self.send_response(response.status)
                    for field in ("ETag", "Content-Type"):
                        if response.getheader(field):
                            self.send_header(field, response.getheader(field))
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    if stop_after_get and response.status == 200 and record["method"] == "GET":
                        Thread(target=self.server.shutdown, daemon=True).start()
                finally:
                    conn.close()

        super().__init__(address, Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("origin")
    parser.add_argument("--seed", action="store_true")
    parser.add_argument("--android-log", type=Path)
    args = parser.parse_args()
    if args.seed:
        seed(args.origin)
    if args.android_log:
        with Recorder(("127.0.0.1", 48666), args.origin, stop_after_get=True) as service:
            service.serve_forever()
            args.android_log.write_text(json.dumps(service.seen, ensure_ascii=False))
