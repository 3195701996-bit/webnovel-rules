"""Account-bound access to an explicitly configured Komga server."""
import hashlib
import http.client
import ipaddress
import json
import os
import re
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from engine.manga.base import MangaError


class KomgaError(MangaError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def item_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", value):
        raise KomgaError("家庭书库项目标识无效。")
    return value


def split_work(comic_id):
    if not isinstance(comic_id, str) or comic_id.count("~") != 1:
        raise KomgaError("家庭书库作品标识无效。")
    connection, series = comic_id.split("~")
    if not re.fullmatch(r"[a-f0-9]{32}", connection):
        raise KomgaError("家庭书库连接标识无效。")
    return connection, item_id(series)


_HOME_NETWORKS = tuple(map(ipaddress.ip_network,
                           ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))


def server_url(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 2048:
        raise KomgaError("请输入 Komga 服务器地址。")
    value = value.strip()
    if any(ord(c) < 32 or ord(c) == 127 for c in value) or "\\" in value or "#" in value or "?" in value:
        raise KomgaError("地址应只包含协议、主机和可选的部署路径。")
    try:
        parts = urlsplit(value)
        host = (parts.hostname or "").encode("idna").decode("ascii").lower()
        port = parts.port
    except (ValueError, UnicodeError):
        raise KomgaError("服务器主机或端口无效。") from None
    if parts.scheme not in ("http", "https") or not host or parts.username is not None or parts.password is not None:
        raise KomgaError("请输入 HTTP 或 HTTPS 地址，并在密钥栏填写凭据。")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
        if not re.fullmatch(r"[a-z0-9.-]+", host):
            raise KomgaError("服务器主机名无效。")
    if "%" in host:
        raise KomgaError("请使用无区域标识的服务器地址。")
    if parts.scheme == "http" and not (host == "localhost" or address and
                                        (address.is_loopback or any(address in net for net in _HOME_NETWORKS))):
        raise KomgaError("请使用 HTTPS，家庭局域网也可以填写 HTTP 加内网 IP。")
    segments = [unquote(part) for part in parts.path.strip("/").split("/")] if parts.path.strip("/") else []
    if any(p in ("", ".", "..") or "/" in p or "\\" in p or any(ord(c) < 32 for c in p) for p in segments):
        raise KomgaError("服务器部署路径无效。")
    authority = f"[{address.compressed}]" if address and address.version == 6 else host
    if port == 0:
        raise KomgaError("服务器端口无效。")
    if port and port != (443 if parts.scheme == "https" else 80):
        authority += f":{port}"
    return urlunsplit((parts.scheme, authority, "/".join(quote(p, safe="") for p in segments), "", ""))


@contextmanager
def _database(state_dir):
    directory = Path(state_dir) / "home-libraries"
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    path = directory / "komga.sqlite3"
    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(path, timeout=8)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete=ON")
        db.execute("""CREATE TABLE IF NOT EXISTS connections (
            id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL,
            user_id TEXT NOT NULL, account TEXT NOT NULL, api_key TEXT NOT NULL)""")
        yield db


def connections(state_dir):
    with _database(state_dir) as db:
        return [dict(row) for row in db.execute(
            "SELECT id,name,url,account FROM connections ORDER BY name COLLATE NOCASE,id")]


def forget(state_dir, connection):
    with _database(state_dir) as db:
        db.execute("DELETE FROM connections WHERE id=?", (item_id(connection),))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class KomgaClient:
    def __init__(self, url, api_key):
        self.url = server_url(url)
        if not isinstance(api_key, str) or not re.fullmatch(r"[!-~]{1,1024}", api_key):
            raise KomgaError("请输入有效的 Komga API 密钥。")
        self._key = api_key
        # Credentials stay on the saved origin. Home libraries use a direct connection.
        self._opener = build_opener(ProxyHandler({}), _NoRedirect())

    @classmethod
    def from_store(cls, state_dir, connection_id):
        with _database(state_dir) as db:
            row = db.execute("SELECT url,api_key FROM connections WHERE id=?", (item_id(connection_id),)).fetchone()
        if not row:
            raise KomgaError("请先重新连接这部作品所属的家庭书库账号。", 404)
        return cls(row["url"], row["api_key"])

    def _request(self, path, params=None, *, version=1, image=False, method="GET", payload=None):
        if any(not re.fullmatch(r"[a-zA-Z0-9_-]+", segment) for segment in path.split("/")):
            raise KomgaError("家庭书库资源路径无效。")
        url = f"{self.url}/api/v{version}/{path}"
        if params:
            url += "?" + urlencode(params, doseq=True)
        headers = {"X-API-Key": self._key, "Accept": "image/*" if image else "application/json"}
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode()
        req = Request(url, data=data, headers=headers, method=method)
        limit = (64 if image else 12) * 1024 * 1024
        try:
            with self._opener.open(req, timeout=18) as reply:
                body = reply.read(limit + 1)
                mime = reply.headers.get_content_type()
        except HTTPError as e:
            with closing(e):
                code = e.code
            if code in (401, 403):
                raise KomgaError("家庭书库拒绝访问，请检查账号权限或更新 API 密钥。", code) from None
            if code == 404:
                raise KomgaError("家庭书库中找不到该资源，请核对地址或刷新目录。", 404) from None
            raise KomgaError(f"家庭书库返回 HTTP {code}，请核对服务器地址。", 502) from None
        except (URLError, OSError, http.client.HTTPException):
            raise KomgaError("无法连接家庭书库，请检查服务器地址、网络和证书。", 502) from None
        if len(body) > limit:
            raise KomgaError("家庭书库响应过大。", 502)
        return body, mime

    def _json(self, path, params=None, *, version=1):
        body, _ = self._request(path, params, version=version)
        try:
            return json.loads(body)
        except (ValueError, RecursionError):
            raise KomgaError("服务器未返回有效的 Komga 目录。", 502) from None

    def get_json(self, path, params=None):
        return self._json(path, params)

    def get_image(self, path, params=None):
        body, _ = self._request(path, params, image=True)
        from engine.manga.verify import sniff_image
        detected = sniff_image(body)
        if not detected:
            raise KomgaError("家庭书库返回的文件不是可读图片。", 502)
        return body, "image/" + detected

    def account(self):
        user = self._json("users/me", version=2)
        if not isinstance(user, dict) or not isinstance(user.get("email"), str) or not user["email"]:
            raise KomgaError("服务器未返回可确认的账号。", 502)
        user_id = item_id(user.get("id"))
        connection = hashlib.sha256((self.url + "\x00" + user_id).encode()).hexdigest()[:32]
        return connection, user_id, user["email"]

    def set_page(self, book, page, completed):
        self._request(f"books/{item_id(book)}/read-progress", method="PATCH",
                      payload={"completed": True} if completed else {"page": page})

    def connect(self, state_dir, name):
        if not isinstance(name, str) or not name.strip() or len(name) > 100:
            raise KomgaError("请给这个连接起一个 1 至 100 字的名称。")
        connection, user_id, email = self.account()
        public = dict(id=connection, name=name.strip(), url=self.url, account=email)
        with _database(state_dir) as db:
            db.execute("""INSERT INTO connections(id,name,url,user_id,account,api_key) VALUES(?,?,?,?,?,?)
                       ON CONFLICT(id) DO UPDATE SET name=excluded.name, account=excluded.account,
                       api_key=excluded.api_key""",
                       (connection, public["name"], self.url, user_id, public["account"], self._key))
        return public
