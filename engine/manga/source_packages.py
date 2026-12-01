"""Installed declarative manga catalogs. Definitions are data, never Python plug-ins."""

from contextlib import contextmanager
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import threading
from urllib.parse import quote, urlencode, urlsplit
from uuid import uuid4

from engine import config
from engine.manga.base import (
    BrowsePage,
    Chapter,
    Comic,
    ComicDetails,
    MangaAdapter,
    MangaError,
)

MAX_PACKAGE = 128 * 1024
LOCK = threading.RLock()
_inflight = {}


class PackageError(ValueError):
    def __init__(self, code, message, status=422):
        super().__init__(message)
        self.code = code
        self.status = status


def invalid(message):
    raise PackageError("invalid_package", message)


def parse(raw):
    def unique(pairs):
        out = {}
        for k, v in pairs:
            if k in out:
                invalid("JSON 字段重复：" + k)
            out[k] = v
        return out

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, RecursionError, UnicodeError) as exc:
        raise PackageError("invalid_json", "需要无重复字段的 UTF-8 JSON", 400) from exc


def shape(obj, required, optional=()):
    if (
        not isinstance(obj, dict)
        or not set(required) <= obj.keys()
        or obj.keys() - set(required) - set(optional)
    ):
        invalid("字段不完整或存在不支持的字段")


def safe_url(url, hosts):
    try:
        p = urlsplit(url)
        if (
            p.scheme == "https"
            and p.netloc == p.hostname
            and p.hostname in hosts
            and not p.fragment
            and not any(ord(c) < 33 or c == "\\" for c in url)
        ):
            return url
    except (ValueError, TypeError, AttributeError):
        pass
    invalid("地址不在本次声明的 HTTPS 主机范围内")


def selector(s):
    if (
        not isinstance(s, str)
        or len(s) > 180
        or (
            s
            and not re.fullmatch(
                r"[a-zA-Z_]\w*(?:\[\])?(?:\.[a-zA-Z_]\w*(?:\[\])?){0,7}", s, re.ASCII
            )
        )
    ):
        invalid("不支持的 JSON 字段路径")


def validate(p):
    shape(
        p,
        (
            "schema",
            "packageId",
            "version",
            "name",
            "pageSize",
            "hosts",
            "search",
            "detail",
            "chapters",
        ),
    )
    if (
        type(p["schema"]) is not int
        or p["schema"] != 1
        or type(p["version"]) is not int
        or not 1 <= p["version"] <= 2**31 - 1
        or type(p["pageSize"]) is not int
        or not 1 <= p["pageSize"] <= 50
        or not isinstance(p["packageId"], str)
        or not re.fullmatch(r"[a-z][a-z0-9-]*(\.[a-z][a-z0-9-]*){1,8}", p["packageId"])
        or len(p["packageId"]) > 128
        or not isinstance(p["name"], str)
        or not 1 <= len(p["name"].strip()) <= 100
    ):
        invalid("包标识、版本、名称或分页大小不合法")
    hosts = p["hosts"]
    shape(hosts, ("catalog", "image", "manifest"))
    for role, group in hosts.items():
        if (
            not isinstance(group, list)
            or len(group) > 8
            or (role != "manifest" and not group)
            or not all(
                isinstance(h, str)
                and len(h) <= 253
                and re.fullmatch(
                    r"(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z]{2,63}", h
                )
                for h in group
            )
        ):
            invalid("主机须逐个列出")
    c = p["chapters"]
    shape(c, ("profile", "rows", "href", "where"))
    if c["profile"] != "single-image" or c["rows"] != "" or hosts["manifest"]:
        raise PackageError("unsupported_profile", "此版本支持单幅公开画册 single-image")
    if not isinstance(c["where"], dict) or not c["where"]:
        invalid("需要作品授权条件")
    for key, value in c["where"].items():
        selector(key)
        if not isinstance(value, str) or not value:
            invalid("授权条件需要明确的值")
    selector(c["href"])
    for name in ("search", "detail"):
        b = p[name]
        rows = "rows" if name == "search" else "root"
        shape(
            b,
            ("url", "query", rows, "id", "title"),
            ("totalRows", "totalPages") if name == "search" else ("attribution",),
        )
        for key in (rows, "id", "title", "totalRows", "totalPages"):
            if key in b:
                selector(b[key])
        u = b["url"]
        if (
            not isinstance(u, str)
            or ("?" in u)
            or ("{" in u.replace("{id}", "") or "}" in u.replace("{id}", ""))
        ):
            invalid("目录 URL 模板无效")
        if (
            name == "detail"
            and (u.count("{id}") != 1 or "{id}" not in urlsplit(u).path.split("/"))
        ) or (name == "search" and "{id}" in u):
            invalid("详情地址需要独立的作品 ID 路径段")
        safe_url(u.replace("{id}", "sample"), hosts["catalog"])
        if not isinstance(b["query"], dict) or len(b["query"]) > 30:
            invalid("查询参数无效")
        for key in b["query"]:
            if not re.fullmatch(r"[A-Za-z0-9_.\[\]-]{1,96}", key):
                invalid("查询参数名无效")
        for v in b["query"].values():
            if not isinstance(v, str) or (
                ("{" in v or "}" in v)
                and (
                    name != "search"
                    or v not in ("{q}", "{offset}", "{page}", "{limit}")
                )
            ):
                invalid("查询占位无效")
        if "attribution" in b:
            shape(b["attribution"], (), ("creator", "credit", "link", "rights"))
            for s in b["attribution"].values():
                selector(s)
    canonical = json.dumps(
        p, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False
    ).encode()
    if len(canonical) > MAX_PACKAGE:
        raise PackageError("too_large", "声明包超过大小限制", 413)
    return hashlib.sha256(canonical).hexdigest()


def source_key(package_id):
    return "ext_" + hashlib.sha256(package_id.encode()).hexdigest()[:32]


@lru_cache(maxsize=2)
def _load_registry(path, identity):
    if identity[-1] > 8 << 20:
        raise ValueError("来源配置过大")
    rows = parse(path.read_bytes())
    if not isinstance(rows, dict) or len(rows) > 128:
        raise ValueError("无效的来源清单")
    for key, row in rows.items():
        shape(row, ("source", "enabled", "revision", "package", "digest"))
        if (
            validate(row["package"]) != row["digest"]
            or source_key(row["package"]["packageId"]) != key
            or row["source"] != key
            or type(row["enabled"]) is not bool
            or not isinstance(row["revision"], str)
            or not re.fullmatch("[0-9a-f]{32}", row["revision"])
        ):
            raise ValueError("无效的来源记录")
    return rows


def _records():
    path = Path(config.MANGA_DIR) / "_source_packages.json"
    try:
        stat = path.stat()
        return _load_registry(path, (stat.st_ino, stat.st_mtime_ns, stat.st_size))
    except FileNotFoundError:
        return {}
    except (ValueError, OSError, TypeError) as exc:
        raise PackageError(
            "store_error", "漫画源配置不可读，原文件已保留", 503
        ) from exc


def listing():
    with LOCK:
        return list(_records().values())


def enabled_rows():
    try:
        return [row for row in listing() if row["enabled"]]
    except PackageError:
        # The management endpoint reports corruption. Built-in sources and disk-only books still work.
        return []


def active(key):
    return next((row for row in enabled_rows() if row["source"] == key), None)


def stamp():
    return tuple(sorted((row["source"], row["revision"]) for row in enabled_rows()))


def describe(row):
    result = {k: v for k, v in row.items() if k != "package"}
    result.update(
        name=row["package"]["name"],
        version=row["package"]["version"],
        packageId=row["package"]["packageId"],
        hosts=row["package"]["hosts"],
    )
    return result


def manage(action, body, key=None, busy=lambda _: False):
    spec = None
    if action != "state":
        required = (
            ("package",)
            if action == "preview"
            else ("package", "expectedRevision", "digest", "enabled")
        )
        shape(body, required)
        spec = body["package"]
        digest = validate(spec)
        key = source_key(spec["packageId"])
    else:
        shape(body, ("enabled", "expectedRevision"))
    with LOCK:
        rows = dict(_records())
        old = rows.get(key)
        revision = old["revision"] if old else None
        if old and spec and old["package"]["packageId"] != spec["packageId"]:
            raise PackageError("identity_conflict", "包标识冲突", 409)
        if old and spec and old["digest"] != digest:
            previous = old["package"]
            if spec["version"] <= previous["version"]:
                raise PackageError("version_conflict", "新内容须使用更高版本号", 409)
            if (
                any(
                    previous["detail"][field] != spec["detail"][field]
                    for field in ("url", "query", "root", "id")
                )
                or previous["search"]["id"] != spec["search"]["id"]
            ):
                raise PackageError(
                    "identity_conflict", "目录或作品身份已改变，请另存为新来源", 409
                )
        if action == "preview":
            oldhosts = old["package"]["hosts"] if old else {}
            added = {
                role: sorted(set(group) - set(oldhosts.get(role, [])))
                for role, group in spec["hosts"].items()
            }
            return dict(
                ok=True,
                source=key,
                digest=digest,
                currentRevision=revision,
                addedHosts=added,
                action="install"
                if not old
                else "unchanged"
                if digest == old["digest"]
                else "upgrade",
            ), 200
        if type(body["enabled"]) is not bool:
            invalid("enabled 必须是布尔值")
        if action == "state" and not old:
            raise PackageError("missing", "未安装此源", 404)
        if spec and digest != body["digest"]:
            raise PackageError("conflict", "包内容已变化", 409)
        if (
            old
            and old["enabled"] == body["enabled"]
            and (not spec or digest == old["digest"])
        ):
            return dict(ok=True, item=describe(old)), 200
        if revision != body["expectedRevision"]:
            raise PackageError("conflict", "来源版本已变化，请刷新", 409)
        if _inflight.get(key) or busy(key):
            raise PackageError(
                "source_busy", "此源仍在使用，请结束阅读请求或取消下载后重试", 409
            )
        if not old and len(rows) >= 128:
            raise PackageError("too_many", "已达安装数量上限", 409)
        row = dict(
            source=key,
            package=spec or old["package"],
            digest=digest if spec else old["digest"],
            enabled=body["enabled"],
            revision=uuid4().hex,
        )
        rows[key] = row
        if len(json.dumps(rows, ensure_ascii=False, indent=1).encode()) > 8 << 20:
            raise PackageError("too_large", "来源配置总大小超过上限", 413)
        from engine.app_utils import atomic_write

        atomic_write(str(Path(config.MANGA_DIR) / "_source_packages.json"), rows)
        return dict(ok=True, item=describe(row)), 200 if old else 201


@contextmanager
def using(key, revision=None):
    with LOCK:
        row = active(key)
        if not row or (revision and row["revision"] != revision):
            raise MangaError("漫画源已停用或升级，请刷新")
        _inflight[key] = _inflight.get(key, 0) + 1
    try:
        yield
    finally:
        with LOCK:
            _inflight[key] -= 1
            if not _inflight[key]:
                del _inflight[key]


def fields(obj, path):
    values = [obj]
    for segment in path.split(".") if path else ():
        group = segment.endswith("[]")
        key = segment.removesuffix("[]")
        found = [v[key] for v in values if isinstance(v, dict) and key in v]
        values = (
            [val for a in found if isinstance(a, list) for val in a] if group else found
        )
    return values


def read_bytes(url, hosts, limit):
    # Registry and offline metadata callers run without the optional network stack.
    from engine.opds import resource

    with resource(
        url, limit, 18, validate_url=lambda target: safe_url(target, hosts)
    ) as (_, mime, stream):
        return mime, stream.read()


class PackageAdapter(MangaAdapter):
    def __init__(self, row, state_dir=None):
        super().__init__(state_dir)
        self.package = row["package"]
        self.key = row["source"]
        self.revision = row["revision"]
        self.name = self.package["name"]

    def _catalog(self, step, slots):
        p = self.package[step]
        url = p["url"].replace("{id}", quote(str(slots.get("id", "")), safe=""))
        query = {
            k: slots.get(v[1:-1], v) if v.startswith("{") else v
            for k, v in p["query"].items()
        }
        if query:
            url += "?" + urlencode(query)
        with using(self.key, self.revision):
            _, raw = read_bytes(url, self.package["hosts"]["catalog"], 4 << 20)
            return json.loads(raw)

    def _record(self, row, step):
        section = self.package[step]
        profile = self.package["chapters"]
        if any(
            want not in fields(row, path) for path, want in profile["where"].items()
        ):
            return None
        ids = fields(row, section["id"])
        titles = fields(row, section["title"])
        links = fields(row, profile["href"])
        if (
            len(ids) != 1
            or type(ids[0]) not in (int, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", str(ids[0]))
        ):
            return None
        if (
            len(titles) != 1
            or not isinstance(titles[0], str)
            or not titles[0]
            or len(links) != 1
        ):
            return None
        return (
            str(ids[0]),
            titles[0],
            safe_url(links[0], self.package["hosts"]["image"]),
        )

    def search(self, keyword, page=1):
        size = self.package["pageSize"]
        body = self._catalog(
            "search", dict(q=keyword, page=page, offset=(page - 1) * size, limit=size)
        )
        spec = self.package["search"]
        rows = fields(body, spec["rows"])
        total_rows = fields(body, spec["totalRows"]) if "totalRows" in spec else []
        total_pages = fields(body, spec["totalPages"]) if "totalPages" in spec else []
        total = total_rows[0] if total_rows and type(total_rows[0]) is int else None
        if total is not None:
            has_more = page * size < total
        elif total_pages and type(total_pages[0]) is int:
            has_more = page < total_pages[0]
        else:
            has_more = len(rows) >= size
        out = BrowsePage([], total or 0)
        out.has_more = has_more
        for row in rows:
            entry = self._record(row, "search")
            if entry:
                out.append(
                    Comic(
                        id=entry[0],
                        title=entry[1],
                        source_key=self.key,
                        total=out.total,
                    )
                )
        return out

    def _detail(self, cid):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", cid):
            raise MangaError("作品 ID 无效")
        spec = self.package["detail"]
        roots = fields(self._catalog("detail", dict(id=cid)), spec["root"])
        row = roots[0] if len(roots) == 1 else None
        entry = self._record(row, "detail")
        if not entry or entry[0] != cid:
            raise MangaError("作品身份或图像授权不匹配")
        return row, entry

    def comic_info(self, cid):
        row, (_, title, _) = self._detail(cid)
        attribution = self.package["detail"].get("attribution", {})
        credit = [
            "、".join(str(v) for v in fields(row, attribution[k]) if isinstance(v, str))
            for k in ("creator", "credit", "rights", "link")
            if k in attribution
        ]
        return ComicDetails(
            id=cid,
            title=title,
            description="\n".join(credit),
            chapters=[Chapter("main", title)],
        )

    def chapters(self, cid):
        return self.comic_info(cid).chapters

    def images(self, cid, chapter_id):
        if chapter_id != "main":
            raise MangaError("作品没有此章")
        return [self._detail(cid)[1][2]]

    def image_url(self, url):
        return safe_url(url, self.package["hosts"]["image"])

    def page_bytes(self, url):
        with using(self.key, self.revision):
            mime, raw = read_bytes(url, self.package["hosts"]["image"], 16 << 20)
            if mime not in ("image/jpeg", "image/png", "image/webp"):
                raise MangaError("不支持的图片类型")
            return raw
