"""Read one owner-authorized DAV tree. Requests are assembled from decoded segments."""
import base64
from contextlib import contextmanager, nullcontext, suppress
import http.client
import ipaddress
import re
import ssl
import time
from urllib.parse import quote, unquote, urlsplit
from uuid import uuid4
from xml.etree import ElementTree as ET

N = "{DAV:}"
FORMATS = {".epub", ".txt", ".cbz", ".wnbook"}
MAX_FILE = 128 << 20
PROPERTIES = b'<d:propfind xmlns:d="DAV:"><d:prop><d:resourcetype/><d:getetag/><d:getcontentlength/></d:prop></d:propfind>'


class DavError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def segments(value):
    if not isinstance(value, list) or len(value) > 64:
        raise DavError("目录路径无效")
    for part in value:
        if (not isinstance(part, str) or not 1 <= len(part) <= 255 or part in (".", "..")
                or any(c in "/\\%?#" or not c.isprintable() for c in part)):
            raise DavError("目录名或文件名含不支持的路径字符")
    return value


def decoded(path):
    if not path or path == "/":
        return []
    if "//" in path or re.search("%(?![0-9a-fA-F]{2})", path):
        raise DavError("DAV 路径编码无效")
    try:
        return segments([unquote(p, errors="strict") for p in path.strip("/").split("/")])
    except UnicodeError:
        raise DavError("DAV 路径必须使用 UTF-8") from None


def split(value):
    if (not isinstance(value, str) or not 0 < len(value) <= 4096 or value.startswith("//")
            or any(c in "\\?#" or not c.isprintable() for c in value) or value != value.strip()):
        raise DavError("DAV 地址无效")
    try:
        url = urlsplit(value)
        if url.username is not None or url.password is not None:
            raise DavError("请在独立的凭据栏填写账号和密码")
        if url.netloc:
            _ = url.port
        return url
    except ValueError:
        raise DavError("DAV 地址或端口无效") from None


def origin(url):
    host = (url.hostname or "").lower()
    if url.scheme not in ("http", "https") or not host or url.port == 0:
        raise DavError("请输入完整的 HTTPS 目录地址")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if "%" in host or (ip is None and not re.fullmatch(r"[a-z0-9.-]+", host)):
        raise DavError("DAV 主机名无效")
    if url.scheme == "http" and not (ip and ip.is_loopback):
        raise DavError("使用账号访问网络目录需要 HTTPS；仅回环 IP 可用 HTTP")
    return url.scheme, host, url.port or (443 if url.scheme == "https" else 80)


@contextmanager
def exchange(remote_origin, method, target, headers, *, payload=None, expected=(200,), monitor=None, service="DAV",
             allow_redirect=False):
    scheme, host, port = remote_origin
    if scheme == "https":
        context = ssl.create_default_context()
        if not context.get_ca_certs():
            import certifi
            context.load_verify_locations(cafile=certifi.where())
        conn = http.client.HTTPSConnection(host, port, timeout=8, context=context)
    else:
        conn = http.client.HTTPConnection(host, port, timeout=8)
    try:
        conn.connect()
        with monitor(conn.sock) if monitor else nullcontext():
            conn.request(method, target, payload, headers)
            res = conn.getresponse()
            if 300 <= res.status < 400 and not allow_redirect:
                raise DavError(f"{service} 返回重定向，请直接配置最终目录地址", 409)
            if res.status in (401, 403):
                raise DavError(f"{service} 拒绝访问，请检查凭据和读取权限", 403)
            if res.status == 412:
                if method == "MOVE":
                    raise DavError("远端已有同名转移包，原包已保留", 409)
                raise DavError("文件版本已变化，请刷新目录后重新选择", 409)
            if res.status not in expected:
                raise DavError(f"{service} 请求未完成（HTTP {res.status}）", 502)
            if res.getheader("Content-Encoding", "identity").lower() != "identity":
                raise DavError("不支持压缩传输编码", 502)
            yield res
    except (OSError, http.client.HTTPException):
        raise DavError(f"{service} 连接中断或证书验证失败，请检查地址并重试", 502) from None
    finally:
        conn.close()


class Directory:
    formats = FORMATS

    def __init__(self, address, username, password):
        url = split(address)
        self.origin = origin(url)
        self.root = decoded(url.path)
        if (not all(isinstance(s, str) and 0 < len(s) <= 1024 and s.isprintable() for s in (username, password))
                or ":" in username):
            raise DavError("请填写有效的 DAV 账号和密码")
        self.auth = "Basic " + base64.b64encode((username + ":" + password).encode()).decode()

    def target(self, path):
        return "/" + "/".join(quote(part, safe="") for part in self.root + segments(path))

    @staticmethod
    def path_parts(path):
        return segments(path)

    def page(self, path, cursor):
        if cursor:
            raise DavError("WebDAV 目录没有后续分页")
        return {"items": self.browse(path)}

    def request(self, method, path, etag="", monitor=None, *, payload=None, extra_headers=None, byte_range=None):
        listing = method == "PROPFIND"
        target = self.target(path)
        if listing and not target.endswith("/"):
            target += "/"
        headers = {"Authorization": self.auth, "Accept-Encoding": "identity"}
        if listing:
            headers.update(Depth="1", **{"Content-Type": "application/xml; charset=utf-8"})
        elif etag:
            headers["If-Match"] = strong_tag(etag)
        headers.update(extra_headers or {})
        accepted = {"PROPFIND": (207,), "GET": (200,), "PUT": (201,), "MOVE": (201,), "DELETE": (200, 204, 404)}
        if byte_range is not None:
            from .remote_file import range_header
            if method != "GET" or not strong_tag(etag):
                raise DavError("按范围读取需要文件版本与 GET 请求")
            headers["Range"] = range_header(byte_range)
            accepted["GET"] = (200, 206, 416)
        return exchange(self.origin, method, target, headers, payload=PROPERTIES if listing else payload,
                        expected=accepted[method], monitor=monitor)

    def open_random(self, path, etag, size, monitor=None):
        from .remote_file import http_random
        return http_random(self, self.path_parts(path), etag, size, monitor)

    def save_package(self, name, stream, length):
        # The book becomes visible only after its complete upload, by a DAV MOVE.
        destination = self.target([name])
        scheme, host, port = self.origin
        authority = f"[{host}]" if ":" in host else host
        address = f"{scheme}://{authority}:{port}{destination}"
        pending = [".wnbook-" + uuid4().hex + ".part"]
        try:
            with self.request("PUT", pending, payload=stream, extra_headers={
                "If-None-Match": "*", "Content-Length": str(length), "Content-Type": "application/octet-stream"
            }):
                pass
        except DavError as exc:
            # A precondition refusal means that name was never ours.
            if exc.status not in (403, 409):
                with suppress(DavError), self.request("DELETE", pending):
                    pass
            raise
        try:
            with self.request("MOVE", pending, extra_headers={"Destination": address, "Overwrite": "F"}):
                pass
        except DavError:
            with suppress(DavError), self.request("DELETE", pending):
                pass
            raise

    def member(self, href, current):
        loc = split(href)
        if loc.scheme or loc.netloc:
            if origin(loc) != self.origin:
                raise DavError("目录响应包含其他服务器的项目", 502)
        parts = decoded(loc.path)
        if not loc.scheme and not loc.path.startswith("/"):
            parts = current + parts
        if parts == current:
            return None
        if parts[:-1] != current:
            raise DavError("目录响应包含当前目录之外的项目", 502)
        return parts[-1]

    def browse(self, path):
        current = self.root + segments(path)
        with self.request("PROPFIND", path) as res:
            raw = b"".join(blocks(res, 2 << 20, 25))
        try:
            xml = raw.decode("utf-8-sig")
            if "<!DOCTYPE" in xml or "<!ENTITY" in xml or "\x00" in xml:
                raise DavError("DAV 目录 XML 格式不受支持", 502)
            doc = ET.fromstring(xml)
        except (UnicodeError, ET.ParseError):
            raise DavError("无法解析 DAV 目录清单", 502) from None
        if doc.tag != N + "multistatus" or len(doc) > 2001:
            raise DavError("DAV 目录格式无效或项目过多", 502)
        rows = {}
        collection = False
        for entry in doc.findall(N + "response"):
            name = self.member(entry.findtext(N + "href"), current)
            props = {}
            for stat in entry.findall(N + "propstat"):
                if re.fullmatch(r"HTTP/\d(?:\.\d)? 200(?: .*)?", stat.findtext(N + "status", "")):
                    props.update((el.tag, el) for el in stat.findall(N + "prop/*"))
            kind = props.get(N + "resourcetype")
            if kind is None:
                continue
            if any(child.tag != N + "collection" for child in kind):
                continue
            folder = kind.find(N + "collection") is not None
            if name is None:
                collection = folder
                continue
            if name in rows:
                raise DavError("DAV 清单存在重复文件名", 502)
            if folder or extension(name) in FORMATS:
                tag = props.get(N + "getetag")
                size = props.get(N + "getcontentlength")
                size = size.text if size is not None else ""
                rows[name] = dict(name=name, folder=folder, etag=property_tag(tag.text if tag is not None else ""),
                                  size=int(size) if re.fullmatch(r"[0-9]{1,16}", size or "") else None)
        if not collection:
            raise DavError("所选位置没有可验证的 DAV 目录", 502)
        return sorted(rows.values(), key=lambda r: (not r["folder"], r["name"].casefold()))


def strong_tag(tag):
    return tag if isinstance(tag, str) and re.fullmatch(r'"[!#-~]{0,200}"', tag) else ""


def property_tag(value):
    # WsgiDAV supplies the opaque value without HTTP quotes in DAV:getetag.
    # Normalize only this XML property. GET still uses quoted If-Match and its
    # response must carry that exact strong ETag; never promote a weak tag.
    if strong_tag(value):
        return value
    if isinstance(value, str) and not value.startswith("W/") and re.fullmatch(r'[!#-~]{1,200}', value):
        return '"' + value + '"'
    return ""


def extension(name):
    return "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""


def blocks(res, limit, seconds):
    raw = res.getheader("Content-Length")
    if raw is not None and not re.fullmatch(r"[0-9]{1,16}", raw):
        raise DavError("DAV 返回无效的文件长度", 502)
    expected = int(raw) if raw is not None else None
    if expected is not None and expected > limit:
        raise DavError("目录或文件超过大小限制", 413)
    total = 0
    deadline = time.monotonic() + seconds
    while True:
        if time.monotonic() > deadline:
            raise DavError("DAV 读取超时", 504)
        chunk = res.read1(64 << 10)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise DavError("目录或文件超过大小限制", 413)
        yield chunk
    if expected is not None and total != expected:
        raise DavError("DAV 数据未取完整，请重新取回", 502)
