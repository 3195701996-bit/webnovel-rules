"""Owned, loopback WsgiDAV and SeaweedFS services; test-only external tools."""
from contextlib import suppress
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
from threading import Thread
import time
from urllib.parse import urlsplit


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def port_pair():
    # Current SeaweedFS advertises its paired gRPC endpoint as HTTP port + 1.
    while True:
        first = port()
        if first >= 65535:
            continue
        with socket.socket() as a, socket.socket() as b:
            try:
                a.bind(("127.0.0.1", first)); b.bind(("127.0.0.1", first + 1))
                return first
            except OSError:
                pass


class Services:
    def __init__(self, root, python, weed):
        self.root, self.python, self.weed = Path(root), python, weed
        self.processes, self.logs = [], []
        self.dav_root = self.root / "dav"; self.dav_root.mkdir(parents=True)
        self.s3_root = self.root / "s3"; self.s3_root.mkdir()

    def spawn(self, argv, folder, name):
        log = (self.root / (name + ".log")).open("w")
        self.logs.append(log)
        process = subprocess.Popen(argv, cwd=folder, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self.processes.append(process)
        return process

    def start(self):
        dav_port = port()
        config = self.root / "dav.json"
        config.write_text(json.dumps(dict(host="127.0.0.1", port=dav_port, provider_mapping={"/": str(self.dav_root)},
            verbose=1, http_authenticator=dict(accept_basic=True, accept_digest=False),
            simple_dc=dict(user_mapping={"*": {"fixture": dict(password="local-only", roles=[])}}))))
        self.dav = f"http://127.0.0.1:{dav_port}"
        dav_process = self.spawn([str(Path(self.python).with_name("wsgidav")), "--config", str(config)], self.root, "dav")
        auth = self.root / "s3.json"
        auth.write_text(json.dumps(dict(identities=[
            dict(name="seed", credentials=[dict(accessKey="QA065SEED", secretKey="sample-only-seed-065")],
                 actions=["Admin", "Read", "List", "Write"]),
            dict(name="reader", credentials=[dict(accessKey="QA065READER", secretKey="sample-only-read-065")],
                 actions=["Read:reader-books", "List:reader-books"])])))
        auth.chmod(0o600)
        pairs, allocated = {}, {dav_port}
        for name in ("master", "volume", "filer", "s3"):
            first = port_pair()
            while allocated.intersection((first, first + 1)):
                first = port_pair()
            allocated.update((first, first + 1))
            pairs.update({name + ".port": first, name + ".port.grpc": first + 1})
        self.s3 = f"http://127.0.0.1:{pairs['s3.port']}"
        args = [self.weed, "server", "-ip=127.0.0.1", "-ip.bind=127.0.0.1", f"-dir={self.s3_root}",
                "-master=true", "-volume=true", "-filer=true", "-s3=true", f"-s3.config={auth}",
                "-volume.max=4", "-master.volumeSizeLimitMB=16", "-volume.minFreeSpacePercent=0",
                "-master.telemetry=false", f"-grpc.localSocketDir={self.s3_root}"]
        args.extend(f"-{key}={value}" for key, value in pairs.items())
        s3_process = self.spawn(args, self.s3_root, "s3")
        for process, address in ((dav_process, self.dav), (s3_process, self.s3)):
            endpoint = urlsplit(address)
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError(f"Owned service exited: {self.root}")
                try:
                    with socket.create_connection((endpoint.hostname, endpoint.port), timeout=.25):
                        break
                except OSError:
                    time.sleep(.1)
            else:
                raise RuntimeError(f"Owned service did not listen: {self.root}")
        self.sdk("init")
        return self

    def sdk(self, action, *args):
        output = subprocess.check_output([self.python, str(Path(__file__).resolve()), action, self.s3, *map(str,args)],
                                         text=True, timeout=45)
        return json.loads(output)

    def close(self):
        for process in reversed(self.processes):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                    process.wait(3)
        for log in self.logs:
            log.close()


class Recorder(ThreadingHTTPServer):
    """Observe, without implementing either storage protocol or its ETag logic."""
    daemon_threads = True

    def __init__(self, origin):
        self.calls = []
        remote = urlsplit(origin)

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def handle_request(self):
                conn = HTTPConnection(remote.hostname, remote.port, timeout=10)
                try:
                    body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                    conn.request(self.command, self.path, body, dict(self.headers))
                    response = conn.getresponse()
                    raw = response.read()
                    self.server.calls.append(dict(method=self.command, path=self.path,
                        range=self.headers.get("Range"), etag=self.headers.get("If-Match"),
                        status=response.status, bytes=len(raw), content_range=response.getheader("Content-Range"),
                        signed_range="range;" in self.headers.get("Authorization", "") or
                                     ";range," in self.headers.get("Authorization", "")))
                    self.send_response(response.status)
                    for key in ("ETag", "Content-Type", "Content-Range", "Content-Encoding"):
                        if response.getheader(key) is not None:
                            self.send_header(key, response.getheader(key))
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers(); self.wfile.write(raw)
                finally:
                    conn.close()

            do_GET = do_PROPFIND = handle_request

        super().__init__(("127.0.0.1", 0), Handler)
        self.thread = Thread(target=self.serve_forever, daemon=True); self.thread.start()

    def close(self):
        self.shutdown(); self.server_close(); self.thread.join()


if __name__ == "__main__":
    import boto3
    from botocore.config import Config
    action, address, *args = sys.argv[1:]
    endpoint = urlsplit(address)
    assert endpoint.scheme == "http" and endpoint.hostname == "127.0.0.1"
    client = boto3.client("s3", endpoint_url=address, region_name="us-east-1",
        aws_access_key_id="QA065SEED", aws_secret_access_key="sample-only-seed-065",
        config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 3}))
    if action == "init":
        from s3_books_fixture import seed
        seed(address)
        # The permission test targets an existing, unauthorized bucket. A
        # nonexistent bucket can correctly return NoSuchBucket before authz.
        client.create_bucket(Bucket="other-library")
        print('{}')
    elif action == "put":
        raw = Path(args[1]).read_bytes()
        result = client.put_object(Bucket="reader-books", Key=args[0], Body=raw)
        print(json.dumps(dict(etag=result["ETag"], size=len(raw))))
    else:
        raise ValueError("Unknown QA action")
