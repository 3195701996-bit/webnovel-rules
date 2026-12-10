"""IIIF Presentation 2/3 still-image books. Canvas IDs, never labels, identify pages."""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from urllib.parse import urljoin, urlsplit

from engine import opds
from engine.app_utils import atomic_write, text_write_lock
from engine.manga.image_validation import MAX_PAGE, page_info

FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
KEY = re.compile(r"[a-f0-9]{64}")
_save_locks = tuple(threading.Lock() for _ in range(64))


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def items(value):
    return value if isinstance(value, list) else [value] if value else []


def label(value):
    if isinstance(value, str):
        return value.strip()[:500]
    if isinstance(value, list):
        return next((v for item in value if (v := label(item))), "")
    if isinstance(value, dict):
        for key in ("@value", "zh-Hans", "zh", "none", "en", *value):
            if key in value and (v := label(value[key])):
                return v
    return ""


def identifier(obj):
    if isinstance(obj, dict):
        return obj.get("id") or obj.get("@id")
    return obj


def image_link(obj, base, thumbnail=False):
    for image in items(obj):
        url = opds.address(base, identifier(image))
        if url:
            return url
        if not isinstance(image, dict):
            continue
        for service in items(image.get("service")):
            origin = opds.address(base, identifier(service))
            if origin and isinstance(service, dict):
                version = str(service.get("type") or service.get("@type") or service.get("@context") or service.get("profile") or "")
                if "ImageService" not in version and "/api/image/" not in version:
                    continue
                size = "max" if "ImageService3" in version or "/image/3/" in version else "full"
                size = "200," if thumbnail else size
                return origin.rstrip("/") + "/full/" + size + "/0/default.jpg"
    return ""


def painting(canvas, v3, base, cid):
    if v3:
        annotations = [a for page in items(canvas.get("items")) if isinstance(page, dict)
                       for a in items(page.get("items"))]
    else:
        annotations = items(canvas.get("images"))
    paints = [a for a in annotations if isinstance(a, dict)
              and a.get("motivation", "painting") in ("painting", "sc:painting")]
    # A layer or cropped painting is not a complete offline page.
    if len(paints) != 1:
        return "", {}
    annotation = paints[0]
    target = annotation.get("target" if v3 else "on")
    if isinstance(target, dict) and ("selector" in target or not identifier(target)):
        return "", {}
    tid = identifier(target)
    if tid and (not isinstance(tid, str) or urljoin(base, tid) != cid):
        return "", {}
    bodies = items(annotation.get("body" if v3 else "resource"))
    if len(bodies) != 1:
        return "", {}
    body = bodies[0]
    if isinstance(body, dict) and body.get("type") == "Choice":
        bodies = items(body.get("items"))
    for body in bodies:
        if isinstance(body, dict) and body.get("type", body.get("@type", "Image")) in ("Image", "dctypes:Image"):
            url = image_link(body, base)
            if url:
                return url, body
    return "", {}


def parse(data, base):
    try:
        obj = json.loads(data)
    except (ValueError, RecursionError) as exc:
        raise ValueError("地址没有返回有效的 IIIF JSON 清单") from exc
    if not isinstance(obj, dict) or obj.get("type", obj.get("@type")) not in ("Manifest", "sc:Manifest"):
        raise ValueError("需要 IIIF Presentation 2 或 3 的扫描册清单")
    v3 = obj.get("type") == "Manifest"
    sequences = items(obj.get("sequences"))
    rows = obj.get("items") if v3 else sequences[0].get("canvases") if sequences and isinstance(sequences[0], dict) else None
    if not isinstance(rows, list) or not 1 <= len(rows) <= 10000:
        raise ValueError("清单需要包含 1 至 10000 个有序画布")
    pages, seen = [], set()
    for row in rows:
        raw = identifier(row)
        if not isinstance(row, dict) or row.get("type", row.get("@type")) not in ("Canvas", "sc:Canvas") or not isinstance(raw, str) or not raw.strip():
            raise ValueError("清单中的画布缺少稳定标识")
        cid = urljoin(base, raw.strip())
        if cid in seen:
            raise ValueError("清单含重复画布标识，无法可靠定位")
        seen.add(cid)
        image, body = painting(row, v3, base, cid)
        thumb = image_link(row.get("thumbnail") or body.get("thumbnail"), base, True)
        dims = [body.get(k) if type(body.get(k)) is int and body[k] > 0 else 0 for k in ("width", "height")]
        canvas_size = [row.get(k) if type(row.get(k)) is int and row[k] > 0 else 0 for k in ("width", "height")]
        minimum = [0 if declared else canvas for declared, canvas in zip(dims, canvas_size)]
        if image == thumb and (not all(dims) or any(d < c for d, c in zip(dims, canvas_size))):
            image = ""
        revision = [image, dims, minimum] if any(minimum) else [image, dims]
        pages.append(dict(id=cid, key=digest(cid), label=label(row.get("label")), image=image, thumb=thumb,
                          size=dims, minimum=minimum, revision=digest(json.dumps(revision))))
    mid = identifier(obj)
    if not isinstance(mid, str) or not mid.strip():
        raise ValueError("清单缺少作品标识")
    return dict(id=urljoin(base, mid), title=label(obj.get("label")) or "无题扫描册", pages=pages)


def stream_page(book, index):
    # Keep large streams compact on disk; a jump to the last page expands only its URL.
    key = f"{index:08x}"
    url = book["url"].replace("{pageNumber}", str(index)).replace("{maxWidth}", "4096")
    return dict(id=key, key=key, label=f"第 {index + 1} 页", image=url, thumb="",
                size=[0, 0], mime=book["mime"], revision=digest(url + "\n" + book["mime"]))


class Library:
    def __init__(self, data, downloads):
        self.books = Path(data) / "iiif"
        self.downloads = Path(downloads) / "iiif"

    def path(self, key):
        if not KEY.fullmatch(key):
            raise FileNotFoundError
        return self.books / key / "manifest.json"

    def open(self, url):
        url = opds.address("", url)
        if not url:
            raise ValueError("请输入公开的 HTTP 或 HTTPS 清单地址")
        opds.require_available_acquisition(url)
        with opds.resource(url, 8 << 20, 30) as (final, _, body):
            book = parse(body.read(), final)
        key = digest(book["id"])
        path = self.path(key)
        with text_write_lock(path):
            if path.exists():
                old = json.loads(path.read_bytes())
                if old["url"] != url and urlsplit(old["url"]).netloc != urlsplit(url).netloc:
                    raise ValueError("此画册标识已由另一来源使用")
            atomic_write(path, dict(book, url=url, key=key))
        return key

    def open_stream(self, body):
        stream = opds.page_stream(body.get("url"), body.get("mime"), body.get("count"), body.get("last_read"))
        if not stream:
            raise ValueError("逐页阅读链接、图片类型或页数无效")
        opds.require_available_acquisition(stream["url"])
        title = body.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 1024:
            raise ValueError("书目标题无效")
        key = digest("opds-pse:" + stream["url"])
        book = dict(stream, title=title.strip(), key=key)
        path = self.path(key)
        with text_write_lock(path):
            atomic_write(path, book)
        return key

    def read(self, key):
        return json.loads(self.path(key).read_bytes())

    def list_books(self):
        books = []
        for p in self.books.glob("*/manifest.json"):
            try:
                b = self.read(p.parent.name)
                books.append(dict(key=b["key"], title=b["title"]))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sorted(books, key=lambda b: (b["title"], b["key"]))

    def file(self, key, page):
        return self.downloads / key / page["key"] / (page["revision"] + ".img")

    def receipt(self, path):
        try:
            info = json.loads(path.with_suffix(".json").read_bytes())
            stat = path.stat()
            if (info["bytes"], info["mtime"], info["ctime"]) == (stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns):
                return info
        except (OSError, ValueError, KeyError, TypeError):
            pass
        return None

    def describe(self, key):
        book = self.read(key)
        cursor = self.path(key).with_name("position.json")
        position = json.loads(cursor.read_bytes()) if cursor.exists() else ""
        if book.get("format") == "pse":
            pages = (stream_page(book, i) for i in range(book["count"]))
            if not position and book.get("last_read"):
                position = stream_page(book, book["last_read"] - 1)["id"]
        else:
            pages = book["pages"]
        try:
            stored = {entry.name for entry in (self.downloads / key).iterdir()}
        except FileNotFoundError:
            stored = set()
        return dict(key=key, title=book["title"], url=book["url"], format=book.get("format", "iiif"), position=position,
                    pages=[dict(key=p["key"], id=p["id"], label=p["label"], image=bool(p["image"]),
                                thumbnail=bool(p["thumb"]), saved=p["key"] in stored and bool(self.receipt(self.file(key, p))))
                           for p in pages])

    def page(self, key, page_key):
        book = self.read(key)
        if book.get("format") == "pse":
            if isinstance(page_key, str) and re.fullmatch(r"[0-9a-f]{8}", page_key):
                index = int(page_key, 16)
                if index < book["count"]:
                    return stream_page(book, index)
            return None
        return next((p for p in book["pages"] if p["key"] == page_key), None)

    def position(self, key, cid):
        path = self.path(key)
        with text_write_lock(path):
            book = self.read(key)
            if book.get("format") == "pse":
                found = bool(self.page(key, cid))
            else:
                found = any(p["id"] == cid for p in book["pages"])
            if not found:
                raise ValueError("当前目录找不到这个画布")
            atomic_write(path.with_name("position.json"), cid)

    def image(self, page, thumb=False):
        url = page["thumb" if thumb else "image"]
        if not url:
            raise ValueError("此画布没有缩略图" if thumb else "此画布没有可读取的大图")
        if page.get("mime"):
            opds.require_available_acquisition(url)
        with opds.resource(url, MAX_PAGE if not thumb else 8 << 20, 45) as (_, _, body):
            data = body.read()
        formats = dict(FORMATS, GIF="image/gif") if page.get("mime") else FORMATS
        fmt, w, h = page_info(data, page["label"] or "扫描页", formats)
        if page.get("mime") and formats[fmt] != page["mime"]:
            raise ValueError("图片格式与逐页书目声明不符")
        if not thumb and any(expected and actual != expected for actual, expected in zip((w, h), page["size"])):
            raise ValueError("图像尺寸与清单声明的大图不符")
        if not thumb and any(actual < floor for actual, floor in zip((w, h), page.get("minimum", ()))):
            raise ValueError("图像小于清单画布，无法确认已取得大图")
        return data, formats[fmt]

    def save(self, key, page):
        path = self.file(key, page)
        with _save_locks[int(page["key"][:4], 16) % len(_save_locks)]:
            if self.receipt(path):
                return
            data, mime = self.image(page)
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = None
            try:
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
                    tmp = Path(out.name)
                    out.write(data)
                    out.flush()
                    os.fsync(out.fileno())
                with text_write_lock(self.path(key)):
                    current = self.page(key, page["key"])
                    if current is None or current["revision"] != page["revision"]:
                        raise ValueError("保存期间清单已变化，请重新打开后选页")
                    os.replace(tmp, path)
                    stat = path.stat()
                    atomic_write(path.with_suffix(".json"), dict(bytes=stat.st_size, mtime=stat.st_mtime_ns,
                                                                 ctime=stat.st_ctime_ns, mime=mime))
            finally:
                if tmp is not None:
                    tmp.unlink(missing_ok=True)
