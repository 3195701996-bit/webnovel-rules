"""Owner-configured OPDS origins. Credentials never enter publication records."""
import base64
from contextlib import closing, contextmanager
import os
from pathlib import Path
import re
import sqlite3
from tempfile import SpooledTemporaryFile
import time
from urllib.parse import quote, urljoin, urlsplit, urlunsplit
from uuid import uuid4

from . import opds, private_dav
from .komga_client import KomgaError, server_url


class ConnectionError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _url(value):
    if (not isinstance(value, str) or not 0 < len(value) <= 4096 or value != value.strip()
            or any(c == "\\" or not c.isprintable() for c in value)):
        raise ConnectionError("请填写有效的私人书目地址")
    try:
        parts = urlsplit(value)
        if parts.username is not None or parts.password is not None or parts.fragment:
            raise ValueError()
        origin = server_url(urlunsplit((parts.scheme, parts.netloc, "", "", "")))
        if re.search(r"%(?![0-9a-fA-F]{2})", parts.path + parts.query):
            raise ValueError()
    except (ValueError, KomgaError):
        raise ConnectionError("书目地址无效；请使用 HTTPS，局域网可用 HTTP 加内网 IP，凭据请填在独立栏中") from None
    return origin + (quote(parts.path, safe="/%:@-._~!$&'()*+,;={}[]") or "/") + (
        "?" + quote(parts.query, safe="%/?@-._~!$&'()*+,;=:{}[]") if parts.query else "")


def _origin(url):
    p = urlsplit(url)
    return p.scheme, p.hostname, p.port or (443 if p.scheme == "https" else 80)


def _key(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{32}", value):
        raise ConnectionError("私人书目标识无效")
    return value


@contextmanager
def database(data_dir):
    folder = Path(data_dir) / "private-opds"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "connections.sqlite3"
    os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
    with closing(sqlite3.connect(path, timeout=8)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete=ON")
        db.execute("CREATE TABLE IF NOT EXISTS connections (id TEXT PRIMARY KEY, name TEXT NOT NULL,"
                   "url TEXT NOT NULL, auth TEXT NOT NULL, username TEXT NOT NULL, secret TEXT NOT NULL,"
                   "revision INTEGER NOT NULL)")
        yield db


def _row(db, key, revision=None):
    row = db.execute("SELECT * FROM connections WHERE id=?", (_key(key),)).fetchone()
    if row is None:
        raise ConnectionError("私人书目连接已移除；已取回的书仍可阅读", 404)
    if revision is not None and (type(revision) is not int or revision != row["revision"]):
        raise ConnectionError("私人书目连接已修改，请回到在线书目重新打开", 409)
    return dict(row)


def _public(row):
    return {key: row[key] for key in ("id", "name", "url", "auth", "username", "revision")}


def connections(data_dir):
    with database(data_dir) as db:
        return [_public(dict(row)) for row in db.execute("SELECT * FROM connections ORDER BY name COLLATE NOCASE,id")]


def get(data_dir, key, revision):
    if type(revision) is not int or revision < 1:
        raise ConnectionError("请从在线书目选择当前私人连接")
    with database(data_dir) as db:
        row = _row(db, key, revision)
    return Client(row, data_dir)


class Client:
    def __init__(self, row, data_dir=None):
        self.row = row
        self.root = _url(row["url"])
        self.origin = _origin(self.root)
        self.data_dir = data_dir

    def address(self, base, href):
        try:
            url = _url(urljoin(base or self.root, href)) if isinstance(href, str) and href.strip() else ""
            return url if url and _origin(url) == self.origin else ""
        except ConnectionError:
            return ""

    def require(self, url):
        value = self.address(self.root, url)
        if not value:
            raise ConnectionError("私人书目仅访问所选服务器；其他地址请另建连接")
        return value

    def current(self):
        if self.data_dir is not None:
            with database(self.data_dir) as db:
                _row(db, self.row["id"], self.row["revision"])

    @contextmanager
    def resource(self, url, limit, seconds):
        self.current()
        url = self.require(url)
        headers = {"Accept-Encoding": "identity", "Accept": "application/atom+xml, application/opds+json, */*"}
        if self.row["auth"] == "basic":
            encoded = base64.b64encode((self.row["username"] + ":" + self.row["secret"]).encode()).decode()
            headers["Authorization"] = "Basic " + encoded
        elif self.row["auth"] == "bearer":
            headers["Authorization"] = "Bearer " + self.row["secret"]
        elif self.row["auth"] == "api_key":
            headers["X-API-Key"] = self.row["secret"]
        deadline = time.monotonic() + seconds
        try:
            with SpooledTemporaryFile(max_size=2 << 20) as body:
                for _ in range(6):
                    self.current()
                    if time.monotonic() >= deadline:
                        raise ConnectionError("私人书目读取超时，请重试", 504)
                    p = urlsplit(url)
                    target = p.path + ("?" + p.query if p.query else "")
                    with private_dav.exchange(self.origin, "GET", target, headers,
                            expected=(200, 301, 302, 303, 307, 308), service="OPDS", allow_redirect=True) as response:
                        if response.status != 200:
                            url = self.require(urljoin(url, response.getheader("Location", "")))
                            continue
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise ConnectionError("私人书目读取超时，请重试", 504)
                        for block in private_dav.blocks(response, limit, remaining):
                            body.write(block)
                        body.seek(0)
                        self.current()
                        yield url, response.getheader("Content-Type", "").split(";")[0].lower(), body
                        return
                raise ConnectionError("私人书目跳转过多，请使用最终书目地址", 502)
        except private_dav.DavError as error:
            raise ConnectionError(str(error), error.status) from None

    def browse(self, url=None, query=""):
        url = self.require(url or self.root)
        if query:
            url = opds.search_catalog(url, query, fetch=self.resource, resolve=self.address)
        with self.resource(url, 5 << 20, 30) as (final, _, body):
            # Private PSE/IIIF need separately bound remote-page credentials;
            # this connection imports complete EPUB, TXT and CBZ files.
            return opds.read_feed(body.read(), final, resolve=self.address, streams=False)


def save(data_dir, raw):
    if not isinstance(raw, dict):
        raise ConnectionError("请填写私人书目连接")
    key = raw.get("id")
    old = None
    if key is not None:
        if type(raw.get("revision")) is not int:
            raise ConnectionError("请刷新后再修改连接", 409)
        with database(data_dir) as db:
            old = _row(db, key, raw["revision"])
    name = raw.get("name")
    if not isinstance(name, str) or not 0 < len(name.strip()) <= 100:
        raise ConnectionError("请给私人书目起一个 1 至 100 字的名称")
    auth = raw.get("auth", "basic")
    if auth not in ("none", "basic", "bearer", "api_key"):
        raise ConnectionError("请选择不认证、账号密码、Bearer 令牌或 API 密钥")
    username = raw.get("username", "") if auth == "basic" else ""
    secret = raw.get("secret", "") if auth != "none" else ""
    url = _url(raw.get("url"))
    if (not secret and old and old["auth"] == auth and old["username"] == username
            and _origin(old["url"]) == _origin(url)):
        secret = old["secret"]
    if auth == "basic" and (not isinstance(username, str) or not 0 < len(username) <= 1024
            or not username.isprintable() or ":" in username):
        raise ConnectionError("请填写有效的服务器用户名")
    if auth != "none" and (not isinstance(secret, str) or not 0 < len(secret) <= 4096
            or not secret.isprintable() or auth in ("bearer", "api_key") and not secret.isascii()):
        raise ConnectionError("请填写有效的服务器密码或令牌")
    row = dict(id=key or uuid4().hex, name=name.strip(), url=url, auth=auth,
               username=username, secret=secret, revision=(old["revision"] + 1) if old else 1)
    Client(row).browse()  # Verify a real catalog before publishing its connection.
    with database(data_dir) as db:
        db.execute("BEGIN IMMEDIATE")
        if old:
            _row(db, key, old["revision"])
        db.execute("INSERT INTO connections VALUES(:id,:name,:url,:auth,:username,:secret,:revision) "
                   "ON CONFLICT(id) DO UPDATE SET name=excluded.name,url=excluded.url,auth=excluded.auth,"
                   "username=excluded.username,secret=excluded.secret,revision=excluded.revision", row)
    return _public(row)


def forget(data_dir, key, revision):
    if type(revision) is not int:
        raise ConnectionError("请刷新后再移除连接", 409)
    with database(data_dir) as db:
        db.execute("BEGIN IMMEDIATE")
        _row(db, key, revision)
        db.execute("DELETE FROM connections WHERE id=?", (key,))
