"""Plan a consecutive range of permanent manga pages and fill it under a byte ceiling."""

import json
import os
import shutil
import sys
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from tempfile import mkstemp
from threading import Lock
from urllib.parse import urlsplit

from engine import netproxy
from engine.app_utils import atomic_write

from . import downloader
from .image_validation import MAX_PAGE, PAGE_FORMATS as FORMATS, _readable, page_info

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
# Two budget jobs on the same volume must not both consume the same free space.
publication_lock = Lock()


class BudgetStop(downloader.ImageRequestCancelled):
    pass


def local_pages(folder):
    """Keep every existing slot, including unusable or duplicate originals."""
    pages = {}
    if folder.is_symlink():
        raise ValueError("章节目录是链接，已保留原文件")
    if folder.is_dir():
        for path in folder.iterdir():
            if not path.stem.isascii() or not path.stem.isdigit() or path.suffix.lower() not in EXTENSIONS:
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError("页图不是普通文件，已保留原文件")
            pages.setdefault(int(path.stem), []).append(path)
    return pages


def sizes_file(folder):
    return folder / "_reserve_page_sizes.json"


def saved_sizes(folder):
    try:
        sizes = json.loads(sizes_file(folder).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return []
    return sizes if isinstance(sizes, list) else []


def remember_sizes(folder, count):
    """Ordinary downloads also supply size estimates for later missing-page repairs."""
    pages = local_pages(folder)
    sizes = [pages[i][0].stat().st_size if len(pages.get(i, ())) == 1 else None for i in range(count)]
    if folder.is_dir() and sizes != saved_sizes(folder):
        atomic_write(str(sizes_file(folder)), sizes)


def record_size_hints(folder, count):
    try:
        remember_sizes(folder, count)
    except (OSError, ValueError):
        pass  # A missing estimate does not invalidate a completed download.


@dataclass(frozen=True)
class Locations:
    folders: tuple
    readable: tuple
    writable: Path | None
    expected: int = 0


def locations(root, cid, lookup):
    standard = Path(root) / downloader._safe_chapter_dir(cid)
    return (lookup(cid) if lookup else None) or Locations((standard,), (standard,), standard)


def manifest_counts(folder):
    try:
        info = json.loads((folder.parent / "_info.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(info, dict) or not isinstance(info.get("chapters", []), list):
        raise TypeError("无法核对已有下载目录")
    return {
        str(row["id"]): row["download_page_count"]
        for row in info.get("chapters", [])
        if isinstance(row, dict)
        and "id" in row
        and type(row.get("download_page_count")) is int
        and row["download_page_count"] > 0
    }


def inspect(root, ids, adapter, lookup=None, *, comic_id=None):
    comic_id = comic_id or Path(root).name
    root = Path(root).resolve()
    manifests = {}
    used = needed = unknown_pages = unknown_chapters = 0
    complete = []
    for cid in ids:
        loc = locations(root, cid, lookup)
        valid = set()
        known_sizes = {}
        counts = {loc.expected} if loc.expected else set()
        indexes = set()
        canonical = Path(root) / cid
        for folder in dict.fromkeys((*loc.readable, *loc.folders, canonical)):
            if folder.parent not in manifests:
                manifests[folder.parent] = manifest_counts(folder)
            count = manifests[folder.parent].get(folder.name)
            if count and (folder == canonical or folder in loc.readable or folder == loc.writable):
                counts.add(count)
            current = folder in loc.readable and downloader.is_processed_dir_current(
                str(folder), adapter, cid, comic_id
            )
            used += downloader.preserved_page_bytes(folder)
            for index, copies in local_pages(folder).items():
                for path in copies:
                    stat = path.stat()
                    used += stat.st_size
                    if (
                        current
                        and index not in indexes
                        and len(copies) == 1
                        and _readable(path, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                    ):
                        valid.add(index)
                if current:
                    indexes.add(index)
            if current:
                for i, size in enumerate(saved_sizes(folder)):
                    if type(size) is int and size > 0:
                        known_sizes.setdefault(i, size)
        if not counts:
            unknown_chapters += 1
            continue
        count = max(counts)
        missing_count = count - sum(i < count for i in valid)
        if len(counts) == 1 and not missing_count and len(indexes) == count:
            complete.append(cid)
        unknown_pages += missing_count
        for i, size in known_sizes.items():
            if i < count and i not in valid:
                needed += size
                unknown_pages -= 1
    ready = set(complete)
    prefix = next((i for i, cid in enumerate(ids) if cid not in ready), len(ids))
    return {
        "occupied_bytes": used,
        "known_missing_bytes": needed,
        "unknown_pages": unknown_pages,
        "unknown_chapters": unknown_chapters,
        "complete": complete,
        "continuous": prefix,
    }


def free_bytes(root):
    path = Path(root)
    while not path.exists():
        path = path.parent
    return shutil.disk_usage(path).free


def publish_new(staging, path):
    if not hasattr(sys, "getandroidapilevel"):
        os.link(staging, path)
        return
    # Android app domains disallow hard links. RENAME_NOREPLACE provides
    # the same no-clobber guarantee without exposing a partial page to readers.
    import ctypes

    libc = ctypes.CDLL("libc.so", use_errno=True)
    args = (-100, os.fsencode(staging), -100, os.fsencode(path), 1)
    if hasattr(libc, "renameat2"):
        result = libc.renameat2(*args)
    else:
        # Older bionic on the supported arm64 ABI lacks the libc wrapper.
        if os.uname().machine != "aarch64":
            raise OSError("系统不支持保留原件的原子写入")
        result = libc.syscall(276, *args)
    if result != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err), path)


class MeteredPages(downloader.ImageDownloader):
    def __init__(self, adapter, root, limit, floor, occupied):
        super().__init__(adapter, str(root), min_interval=0)
        self.limit = limit
        self.floor = floor
        self.occupied = occupied
        self.allowance = max(0, limit - occupied)
        self.transferred = 0
        self.declared_size = None
        self.destination = Path(root)

    def capacity(self):
        return min(
            self.allowance - self.transferred,
            self.limit - self.occupied,
            free_bytes(self.destination) - self.floor,
        )

    def require_space(self, size):
        if free_bytes(self.destination) - self.floor < size:
            raise BudgetStop("已达磁盘保留量")
        if self.capacity() < size:
            raise BudgetStop("已达所选范围的字节预算")

    def _request(self, session, url, headers, timeout, cancel_check):
        self.require_space(1)
        with session.get(
            url,
            headers={**headers, "Accept-Encoding": "identity"},
            timeout=timeout,
            proxies=netproxy.proxy_dict(),
            allow_redirects=False,
            verify=True,
            stream=True,
        ) as response:
            if response.status_code != 200:
                return response
            response._content = self._read_body(response.raw, response.headers, cancel_check)
            response._content_consumed = True
            return response

    def _read_body(self, raw, headers, cancel_check):
        if headers.get("Content-Encoding", "identity").lower() != "identity":
            raise BudgetStop("来源使用了不能按原字节计量的传输编码")
        length = headers.get("Content-Length")
        self.declared_size = int(length) if length and length.isascii() and length.isdigit() else None
        if self.declared_size is not None:
            self.require_space(self.declared_size)
            if self.declared_size > MAX_PAGE:
                raise BudgetStop("页图超过单页上限")
        with BytesIO() as body:
            read = getattr(raw, "read1", raw.read)
            while self.declared_size != body.tell() and not raw.isclosed():
                downloader._check_image_cancelled(cancel_check)
                self.require_space(1)
                amount = min(65536, self.capacity(), MAX_PAGE - body.tell())
                if amount <= 0:
                    raise BudgetStop("页图超过单页上限")
                block = read(amount, decode_content=False)
                if not block:
                    break
                self.transferred += len(block)
                body.write(block)
            if self.declared_size is not None and body.tell() != self.declared_size:
                raise OSError("页图下载不完整")
            return body.getvalue()

    def _fetch_page(self, url, headers, timeout, cancel_check):
        try:
            return downloader._fetch_image_checked_requests(
                url, headers, timeout, cancel_check=cancel_check, request_image=self._request
            )
        except downloader.SSRFBlocked:
            from .copy_image_dns import fetch_if_synthetic
            check = lambda: downloader._check_image_cancelled(cancel_check)
            response = fetch_if_synthetic(url, headers, timeout, check, read_body=self._read_body)
            if response is None:
                raise
            return response

    def fetch_missing(self, url, chapter, folder, index, cancel, *, comic_id):
        # Budgeted filling only creates missing files, using the ordinary source gate and decoder.
        extension = Path(urlsplit(url).path).suffix.lower()
        self.destination = folder
        folder.mkdir(parents=True, exist_ok=True)
        path = str(folder / (f"{index:04d}" + (extension if extension in EXTENSIONS else ".webp")))
        if not self._source_gate.acquire("download", cancel):
            raise downloader.ImageRequestCancelled("备读已取消")
        try:
            self._throttle()
            self._download(url, path, 20, chapter, url, comic_id=comic_id, cancel_check=cancel)
        finally:
            self._source_gate.release()

    def _store_page(self, path, content, cancel_check, *, processed_chapter=None, comic_id=None):
        page_info(content, "备读页", FORMATS)
        folder = Path(path).parent
        from contextlib import nullcontext
        from ..txt_catalog import catalog_change
        with publication_lock, (catalog_change(folder) if processed_chapter is not None else nullcontext()):
            if processed_chapter is not None and not downloader.is_processed_dir_current(
                folder, self.adapter, processed_chapter, comic_id
            ) and local_pages(folder):
                raise BudgetStop("已有页图的处理版本不同，已保留原文件")
            self._publish(folder, path, content, cancel_check)
            if processed_chapter is not None:
                downloader.mark_processed_for_dir(folder, self.adapter, processed_chapter, comic_id, strict=True)
                downloader.discard_replaced_page(Path(path))
        self.occupied += len(content)

    def _publish(self, folder, path, content, cancel_check):
        block = os.statvfs(folder).f_frsize or 1
        allocation = (len(content) + block - 1) // block * block
        if len(content) > self.limit - self.occupied:
            raise BudgetStop("处理后的页图超出字节预算")
        if allocation > free_bytes(folder) - self.floor:
            raise BudgetStop("已达磁盘保留量")
        try:
            fd, staging = mkstemp(dir=folder, prefix=".reserve-", suffix=".part")
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                downloader._check_image_cancelled(cancel_check)
                if free_bytes(folder) < self.floor:
                    raise BudgetStop("已达磁盘保留量")
                # Never replace another writer's copy, even if it appeared during transfer.
                publish_new(staging, path)
            finally:
                Path(staging).unlink(missing_ok=True)
        except FileExistsError:
            raise BudgetStop("本地页图已变化，请重新核对预算") from None
        except OSError as exc:
            raise downloader.StorageWriteError("无法保存备读页图") from exc


def fill(manager, key, task, adapter, root, resolve_images, record_count, lookup=None):
    root = Path(root).resolve()
    ids = task["chapters"]
    comic_id = task["comic_id"]
    initial = inspect(root, ids, adapter, lookup, comic_id=comic_id)
    limits = task["byte_budget"]
    pages = MeteredPages(
        adapter, root, limits["limit_bytes"], limits["reserve_bytes"], initial["occupied_bytes"]
    )
    done = set(initial["complete"])
    reason = ""
    try:
        for cid in ids:
            if cid in done:
                continue
            if manager._checkpoint(key):
                raise downloader.ImageRequestCancelled()
            loc = locations(root, cid, lookup)
            folder = loc.writable
            if folder is None:
                raise BudgetStop("本话有待核对的多个副本，已保留原文件")
            pages.destination = folder
            existing = local_pages(folder)
            if existing and not downloader.is_processed_dir_current(str(folder), adapter, cid, comic_id):
                raise BudgetStop("已有页图的处理版本不同，已保留原文件")
            urls = resolve_images(adapter, task["source"], task["comic_id"], cid)
            counts = {loc.expected} if loc.expected else set()
            if existing:
                for old_folder in {folder, Path(root) / cid}:
                    count = manifest_counts(old_folder).get(old_folder.name)
                    if count:
                        counts.add(count)
            if urls and counts.difference({len(urls)}):
                raise BudgetStop("本地版次与来源页数不同，已保留原文件")
            if not urls or not record_count(str(Path(root) / "_info.json"), cid, len(urls)):
                raise BudgetStop("无法确认或保存来源页数")
            if any(i >= len(urls) for i in existing):
                raise BudgetStop("来源页数与本地版本不符，已保留原文件")
            sizes = saved_sizes(folder)
            if len(sizes) != len(urls):
                sizes = [None] * len(urls)
            missing = [i for i in range(len(urls)) if i not in existing]
            pages.require_space(sum(sizes[i] for i in missing if type(sizes[i]) is int and sizes[i] > 0))
            for i, url in enumerate(urls):
                if manager._checkpoint(key):
                    raise downloader.ImageRequestCancelled()
                if i in existing:
                    copies = existing[i]
                    stat = copies[0].stat()
                    if len(copies) != 1 or not _readable(
                        copies[0], stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns
                    ):
                        raise BudgetStop("已有页图需要人工核对，已保留原文件")
                    continue
                pages.require_space(1)
                pages.declared_size = None
                try:
                    pages.fetch_missing(url, cid, folder, i, lambda: bool(manager._checkpoint(key)), comic_id=comic_id)
                except BudgetStop:
                    if pages.declared_size is not None:
                        sizes[i] = pages.declared_size
                        try:
                            atomic_write(str(sizes_file(folder)), sizes)
                        except OSError:
                            pass  # Size hints are optional.
                    raise
                finally:
                    with manager._lock:
                        task["transferred_bytes"] = pages.transferred
            record_size_hints(folder, len(urls))
            done.add(cid)
            with manager._lock:
                task["done"] = len(done)
            manager.save()
    except BudgetStop as exc:
        reason = str(exc)
    except downloader.ImageRequestCancelled:
        checkpoint = manager._checkpoint(key)
        if checkpoint == "gone" or manager._apply_checkpoint(key, checkpoint):
            return
        raise
    if done:
        images = sum(
            len(set().union(*(local_pages(d) for d in locations(root, cid, lookup).readable))) for cid in done
        )
        manager._write_library(adapter, key, task["title"], task["cover"], len(done), images)
    manager._mark_done(
        key,
        "stopped" if reason else "done",
        budget_reason=reason,
        stop_reason=reason,
        done=len(done),
        transferred_bytes=pages.transferred,
    )
