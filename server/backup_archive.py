"""Configuration ZIP v1 shared with Android Backup.kt. No chapter/media traversal."""
import hashlib
import io
import json
import zipfile
from collections import Counter
from contextlib import ExitStack, contextmanager
import errno
from pathlib import Path

from engine import annotation_archive, source_mgr
from engine.app_utils import _json_lock
from engine.manga.history import commit_offline_reads
from engine.backup_scope import EXCLUDED, FIXED, FOLDERS, MIB, TOTAL, category, limit, names_on_disk, target
from server import manga_metadata, manga_releases, source_groups


def validate(name, raw):
    if len(raw) > limit(name):
        raise ValueError("备份条目超过容量上限")
    obj = json.loads(raw.decode("utf-8"))
    if name.startswith("novel_annotations/"):
        annotation_archive.validate(obj, edition=Path(name).stem)
    elif name.startswith("manga/_personal_metadata/"):
        if not isinstance(obj, dict):
            raise ValueError("漫画个人资料格式异常")
        source, comic = obj.get("source"), obj.get("comic_id")
        manga_metadata.validate_record(obj, source, comic)
        if manga_metadata.record_path(source, comic).name != Path(name).name:
            raise ValueError("漫画个人资料版本不匹配")
    elif name == f"manga/{manga_releases.FILE}":
        manga_releases.validate_store(obj)
    elif name == "source_groups.json":
        if not isinstance(obj, dict):
            raise ValueError("来源分组格式异常")
        source_groups._store(obj)
    elif name == "manga/_library.json":
        if not isinstance(obj, list) or any(not isinstance(row, dict) for row in obj):
            raise ValueError("漫画书库格式异常")
    elif name in FIXED and not isinstance(obj, dict):
        raise ValueError("备份记录格式异常")
    elif not isinstance(obj, (list, dict)):
        raise ValueError("备份 JSON 格式异常")


def check_counts(names):
    counts = Counter()
    for name in names:
        category(name)
        folder = name.rpartition("/")[0]
        counts[folder if folder in FOLDERS and folder != "sources" else "config"] += 1
    if counts["config"] + 1 > 128 or any(n > 2048 for n in counts.values()):
        raise ValueError("备份条目数超过 Android v1 上限")


@contextmanager
def record_locks(library=True):
    # Favorites and subscription snapshots share the JSON lock. Completed comic
    # downloads publish their library under the manager lock instead.
    from server import manga_api
    locks = [manga_api.manga_auto_download.lock, source_mgr._WRITE_LOCK]
    if library:
        locks.append(manga_api._manga_dl._lock)
    locks.append(_json_lock)
    with ExitStack() as stack:
        for lock in locks:
            if not lock.acquire(timeout=3):
                raise BlockingIOError(errno.EBUSY, "配置正在更新，请稍后重试")
            stack.callback(lock.release)
        yield


def capture(data, sources, created):
    payload = {}
    total = 0

    def add(name, raw):
        nonlocal total
        total += len(raw)
        if total > TOTAL:
            raise ValueError("备份超过 64 MiB 上限")
        validate(name, raw)
        payload[name] = raw

    commit_offline_reads(Path(data, "manga"))
    # Catalog locks used by annotation_archive precede the common JSON lock.
    for name, raw in annotation_archive.backup_records(data):
        add(name, raw)
    with record_locks():
        for name in names_on_disk(data, sources):
            path = target(data, sources, name)
            if path.exists():
                if not path.is_file() or path.stat().st_size > limit(name):
                    raise ValueError("备份条目无法读取或超过容量上限")
                with path.open("rb") as stream:
                    add(name, stream.read(limit(name) + 1))
    if not payload:
        raise ValueError("当前没有可备份的配置或进度")
    check_counts(payload)
    manifest = {"format": 1, "app": "com.webnovel.mobile", "version": "4.0.0",
                "created_at": created, "scope": {"includes": list(FIXED.values()) + list(FOLDERS.values()),
                                                "excludes": [EXCLUDED]},
                "entries": [{"path": k, "size": len(v), "sha256": hashlib.sha256(v).hexdigest()}
                            for k, v in payload.items()]}
    raw = json.dumps(manifest, ensure_ascii=False).encode()
    if len(raw) > limit("manifest.json") or total + len(raw) > TOTAL:
        raise ValueError("含清单的备份超过容量上限")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", raw)
        for name, content in payload.items():
            archive.writestr(name, content)
    return stream.getvalue()


def unpack(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as archive:
        names = archive.namelist()
        if (len(names) != len(set(names)) or "manifest.json" not in names or
                sum(row.file_size for row in archive.infolist()) > TOTAL):
            raise ValueError("备份清单缺失、重复或超出上限")
        check_counts(n for n in names if n != "manifest.json")
        if any(row.file_size > limit(row.filename) for row in archive.infolist()):
            raise ValueError("备份条目超过容量上限")
        manifest = json.loads(archive.read("manifest.json"))
        if not isinstance(manifest, dict) or manifest.get("format") != 1 or not isinstance(manifest.get("entries"), list):
            raise ValueError("无法识别备份格式")
        payload = {}
        for row in manifest["entries"]:
            if not isinstance(row, dict) or not isinstance(row.get("path"), str) or type(row.get("size")) is not int:
                raise ValueError("备份清单条目格式错误")
            name = row["path"]
            category(name)
            raw = archive.read(name)
            if (name in payload or row["size"] != len(raw) or
                    row["sha256"] != hashlib.sha256(raw).hexdigest()):
                raise ValueError("备份条目校验失败")
            validate(name, raw)
            payload[name] = raw
        if not payload or set(payload) != set(names) - {"manifest.json"}:
            raise ValueError("备份清单与内容不一致")
        return payload
