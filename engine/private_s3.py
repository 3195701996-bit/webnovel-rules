"""Read a single owner-configured S3 bucket and directory prefix using SigV4."""

from datetime import datetime, timezone
import hashlib
import hmac
import re
from urllib.parse import quote, unquote
from xml.etree import ElementTree as ET

from . import private_dav as dav

PAGE_SIZE = 100
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()


def parts(value):
    if not isinstance(value, list) or len(value) > 1024:
        raise dav.DavError("对象目录无效")
    for name in value:
        if (
            not isinstance(name, str)
            or not name
            or name in (".", "..")
            or any(c in "/\\" or not c.isprintable() for c in name)
        ):
            raise dav.DavError("对象名无法作为本地书目路径")
    if len("/".join(value).encode()) > 1024:
        raise dav.DavError("对象键超过 1024 字节")
    return value


def encoded(value):
    return quote(value, safe="-._~")


class Directory:
    formats = {".txt", ".epub", ".cbz"}

    def __init__(self, address, access, secret, bucket, prefix, region, session=""):
        endpoint = dav.split(address)
        self.origin = dav.origin(endpoint)
        if endpoint.path not in ("", "/"):
            raise dav.DavError("服务端点请只填写协议、主机和可选端口")
        if (
            not isinstance(bucket, str)
            or not re.fullmatch(r"[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]", bucket)
            or ".." in bucket
        ):
            raise dav.DavError("请输入有效的桶名称")
        if not isinstance(prefix, str) or prefix.startswith("/") or "//" in prefix:
            raise dav.DavError("前缀应填写桶内目录")
        parts(prefix.rstrip("/").split("/") if prefix else [])
        self.prefix = prefix
        self.parent = prefix.rpartition("/")[0].split("/") if "/" in prefix else []
        if not isinstance(region, str) or not re.fullmatch("[a-z0-9-]{1,64}", region):
            raise dav.DavError("请输入签名区域，例如 us-east-1")
        if not all(
            isinstance(v, str) and 0 < len(v) <= 1024 and re.fullmatch("[!-~]+", v) for v in (access, secret)
        ):
            raise dav.DavError("请填写有效的访问密钥 ID 和访问密钥")
        if (
            not isinstance(session, str)
            or len(session) > 8192
            or session
            and not re.fullmatch("[!-~]+", session)
        ):
            raise dav.DavError("临时会话令牌无效")
        self.bucket, self.region = bucket, region
        self.access, self.secret, self.session = access, secret, session

    def _get(self, uri, query="", etag="", monitor=None, *, byte_range=None):
        scheme, host, port = self.origin
        host = "[" + host + "]" if ":" in host else host
        if port != (443 if scheme == "https" else 80):
            host += ":" + str(port)
        now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers = {"host": host, "x-amz-date": now, "x-amz-content-sha256": EMPTY_SHA256}
        if self.session:
            headers["x-amz-security-token"] = self.session
        if etag:
            headers["if-match"] = etag
        if byte_range is not None:
            from .remote_file import range_header
            headers["range"] = range_header(byte_range)
        fields = sorted(headers)
        signed = ";".join(fields)
        canonical = "\n".join(
            ["GET", uri, query, "".join(k + ":" + headers[k] + "\n" for k in fields), signed, EMPTY_SHA256]
        )
        scope = [now[:8], self.region, "s3", "aws4_request"]
        string = "\n".join(
            ["AWS4-HMAC-SHA256", now, "/".join(scope), hashlib.sha256(canonical.encode()).hexdigest()]
        )
        key = ("AWS4" + self.secret).encode()
        for value in scope:
            key = hmac.digest(key, value.encode(), "sha256")
        signature = hmac.new(key, string.encode(), hashlib.sha256).hexdigest()
        headers["Authorization"] = (
            f"AWS4-HMAC-SHA256 Credential={self.access}/{'/'.join(scope)}, "
            f"SignedHeaders={signed}, Signature={signature}"
        )
        return dav.exchange(
            self.origin, "GET", uri + ("?" + query if query else ""), headers, monitor=monitor, service="S3",
            expected=(200, 206, 416) if byte_range is not None else (200,)
        )

    def path_parts(self, path):
        path = parts(path)
        if path and not "/".join(parts(self.parent + path)).startswith(self.prefix):
            raise dav.DavError("对象超出所选前缀")
        return path

    def request(self, method, path, etag="", monitor=None, *, byte_range=None):
        if method != "GET" or not path:
            raise dav.DavError("请选择一个对象")
        key = self.parent + self.path_parts(path)
        if byte_range is not None and not dav.strong_tag(etag):
            raise dav.DavError("按范围读取需要文件版本")
        return self._get("/" + "/".join(encoded(p) for p in [self.bucket, *key]), etag=etag, monitor=monitor,
                         byte_range=byte_range)

    def open_random(self, path, etag, size, monitor=None):
        from .remote_file import http_random
        return http_random(self, self.path_parts(path), etag, size, monitor)

    def page(self, path, cursor):
        directory = self.parent + self.path_parts(path)
        directory_prefix = "/".join(directory) + ("/" if directory else "")
        prefix = directory_prefix if path else self.prefix
        params = {"prefix": prefix, "delimiter": "/", "list-type": "2", "max-keys": str(PAGE_SIZE)}
        if cursor:
            if not isinstance(cursor, str) or len(cursor) > 8192 or not cursor.isprintable():
                raise dav.DavError("目录分页标记无效")
            params["continuation-token"] = cursor

        # Some compatible services use form encoding (+) for listing keys with
        # spaces. Plain XML preserves both spaces and literal plus signs. Ask for
        # encoded keys only when the page contains characters XML cannot carry.
        def read_page():
            query = "&".join(encoded(k) + "=" + encoded(v) for k, v in sorted(params.items()))
            with self._get("/" + self.bucket, query) as res:
                raw = b"".join(dav.blocks(res, 2 << 20, 20))
            if b"<!DOCTYPE" in raw.upper():
                raise dav.DavError("S3 目录格式无效", 502)
            return ET.fromstring(raw)

        try:
            root = read_page()
        except ET.ParseError:
            params["encoding-type"] = "url"
            try:
                root = read_page()
            except ET.ParseError:
                raise dav.DavError("无法解析对象目录", 502) from None
        if root.tag.split("}")[-1] != "ListBucketResult" or root.findtext("{*}Name") != self.bucket:
            raise dav.DavError("返回的目录与指定桶不一致", 502)
        decode = unquote if root.findtext("{*}EncodingType") == "url" else str
        if decode(root.findtext("{*}Prefix") or "") != prefix:
            raise dav.DavError("返回的目录与指定前缀不一致", 502)
        rows = []
        for node in root:
            kind = node.tag.split("}")[-1]
            if kind not in ("CommonPrefixes", "Contents"):
                continue
            folder = kind == "CommonPrefixes"
            key = decode(node.findtext("{*}Prefix" if folder else "{*}Key") or "")
            if not key.startswith(prefix):
                raise dav.DavError("对象超出所选前缀", 502)
            name = key[len(directory_prefix) :]
            if folder:
                name = name.removesuffix("/")
            if not name or "/" in name or (not folder and dav.extension(name) not in self.formats):
                continue
            try:
                parts([name])
            except dav.DavError:
                continue
            size = node.findtext("{*}Size") or ""
            rows.append(
                dict(
                    name=name,
                    folder=folder,
                    size=int(size) if re.fullmatch(r"[0-9]{1,16}", size) else None,
                    etag=dav.strong_tag(node.findtext("{*}ETag")),
                )
            )
        more = root.findtext("{*}IsTruncated")
        token = root.findtext("{*}NextContinuationToken") if more == "true" else ""
        if (
            more not in ("true", "false")
            or more == "true"
            and (not token or token == cursor or len(token) > 8192)
        ):
            raise dav.DavError("服务未返回有效的下一页，请刷新目录", 502)
        return dict(items=sorted(rows, key=lambda x: (not x["folder"], x["name"])), next_cursor=token)
