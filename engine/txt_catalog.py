"""Publish a reviewed chapter map for one imported TXT with the catalog written last."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile

from .app_utils import atomic_write, cache_key_of, file_fingerprint, now_iso

class CatalogConflict(ValueError):
    """The saved edition or its local edits no longer match the preview."""


def _rule(value):
    if value == {"kind": "default"}:
        return value
    if (isinstance(value, dict) and set(value) == {"kind", "pattern"}
            and value["kind"] == "custom" and isinstance(value["pattern"], str)):
        return value
    raise ValueError("请选择默认规则或输入自定义标题表达式")


def _digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _cached_body_digest(path):
    # Old Windows imports wrote CRLF caches. Reader-visible text has the same
    # lines after transfer to Android, even though its file bytes differ.
    digest = hashlib.sha256()
    try:
        with path.open(encoding="utf-8", newline=None) as stream:
            while part := stream.read(65536):
                digest.update(part.encode())
    except UnicodeError:
        raise CatalogConflict("章节缓存编码异常，请先检查或恢复正文") from None
    return digest.hexdigest()


def _stamp(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise CatalogConflict("分章需要普通的本地书籍文件")
    return file_fingerprint(info)


def _snapshot(directory, rule):
    path = directory / "_state.json"
    if directory.is_symlink():
        raise CatalogConflict("分章需要本地书籍目录")
    _stamp(path)
    raw = path.read_bytes()
    try:
        state = json.loads(raw)
        imported = state["local_import"]
        if not isinstance(imported, dict) or imported.get("format") != "txt":
            raise KeyError
    except (ValueError, TypeError, KeyError):
        raise CatalogConflict("只有从本地 TXT 导入的书可以调整分章") from None
    heading_version = imported.get("heading_version", 1)
    if type(heading_version) is not int or heading_version not in (1, 2):
        raise CatalogConflict("这本书使用了无法识别的分章版本，已保留原目录")
    sha = imported.get("sha256")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise CatalogConflict("找不到可信的原文件摘要，请检查书籍备份")
    rows = state.get("chapters")
    if not isinstance(rows, list) or any(not isinstance(row, dict)
                                         or not isinstance(row.get("url"), str)
                                         or not row["url"] for row in rows):
        raise CatalogConflict("已有目录缺少章节标识，请检查书籍备份")
    retired = imported.get("previous_chapter_hashes", {})
    if not isinstance(retired, dict) or any(not isinstance(h, str) or not re.fullmatch(r"[0-9a-f]{64}", h)
                                            for h in retired.values()):
        raise CatalogConflict("历史分章记录不完整，请检查书籍备份")
    edition = directory.lstat()
    version = hashlib.sha256(raw)
    version.update(json.dumps([directory.name, edition.st_dev, edition.st_ino, rule],
                              sort_keys=True, ensure_ascii=False).encode())
    if rule["kind"] == "default":
        version.update(b"default-headings-v2")
    return state, version.hexdigest()


@contextmanager
def catalog_change(directory):
    if os.name == "nt":
        import msvcrt
        # A directory handle would prevent moving the book to the trash on
        # Windows. Keep a dedicated byte lock outside the mutable directory.
        locks = directory.parent / ".catalog-locks"
        locks.mkdir(exist_ok=True)
        key = hashlib.sha256(os.path.normcase(directory.name).encode()).hexdigest()
        with (locks / key).open("a+b") as stream:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield None
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        return
    import fcntl
    fd = os.open(directory, os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        if not os.path.samestat(os.fstat(fd), directory.lstat()):
            raise CatalogConflict("书籍目录已更换，请重新打开详情")
        yield fd
    finally:
        os.close(fd)


def _legacy_segments(original, identity, heading_version):
    from .txt_chapter_rules import default_signatures
    return {sig: f"urn:webnovel:local:{identity}:{i}"
            for i, sig in enumerate(default_signatures(original, heading_version=heading_version), 1)}


def _chapter_url(identity, sig):
    # cache_key_of keeps the last 60 characters, so end with the digest of the
    # complete identity, including the source line for repeated identical prose.
    digest = hashlib.sha256(json.dumps([identity, *sig], ensure_ascii=False).encode()).hexdigest()
    return f"urn:webnovel:txt:{identity}:{digest}"


def _previous(state, legacy):
    hashes = {url: sig[2] for sig, url in legacy.items()}
    expected = {}
    for row in state["chapters"]:
        url = row["url"]
        original_hash = row.get("txt_body_sha256") or hashes.get(url)
        if not original_hash or url in expected:
            raise CatalogConflict("当前目录与导入原文无法对应，已保留原目录")
        expected[url] = original_hash
    return expected


def _stage(directory, stage, original, rule, state):
    from .txt_chapter_rules import iter_txt_sections

    identity = state["local_import"]["sha256"]
    # Ordinal URLs from the first import remain bound to that importer's
    # actual chapter boundaries, including for a book first opened before v2.
    legacy = _legacy_segments(original, identity, state["local_import"].get("heading_version", 1))
    previous = _previous(state, legacy)
    chapters, pending = [], []
    with tempfile.SpooledTemporaryFile(max_size=1024 * 1024, dir=stage) as body:
        for section in iter_txt_sections(original, rule, output=body):
            sig = (section["start_line"], section["name"], section["sha256"])
            url = legacy.get(sig) or _chapter_url(identity, sig)
            name = cache_key_of(url) + ".cache"
            dest = directory / name
            if dest.is_symlink():
                raise CatalogConflict("章节缓存指向了其他文件，已保留原目录")
            if dest.exists():
                _stamp(dest)
                # Reuse local edits on unchanged boundaries. A dormant body must
                # match the source before it can become active again.
                if url not in previous and _cached_body_digest(dest) != sig[2]:
                    raise CatalogConflict("已有章节缓存有单独修改，请先导出保存")
            else:
                body.seek(0)
                with (stage / name).open("xb") as output:
                    shutil.copyfileobj(body, output, length=256 * 1024)
                    output.flush()
                    os.fsync(output.fileno())
                pending.append(name)
            previous.pop(url, None)
            chapters.append(dict(name=section["name"], url=url, txt_start_line=sig[0],
                                 txt_body_sha256=sig[2]))
    # A different split would hide a reader's cleaned text. Keep it accessible
    # in the active catalog until the user has restored the original chapter.
    for url, expected in previous.items():
        path = directory / (cache_key_of(url) + ".cache")
        if path.exists() or path.is_symlink():
            _stamp(path)
            if _cached_body_digest(path) != expected:
                raise CatalogConflict("此次分章会拆分或合并已修改的正文，请先保存修改并恢复原文")
    return chapters, pending, previous


def resegment(directory, rule, revision=None):
    from .txt_chapter_rules import iter_txt_sections

    rule = _rule(rule)
    state, current = _snapshot(directory, rule)
    imported = state["local_import"]
    original = directory / "original.txt"
    initial = _stamp(original)
    if _digest(original) != imported["sha256"]:
        raise CatalogConflict("原文件与导入时不一致，请检查备份")
    if revision is None:
        sample, count = [], 0
        for count, chapter in enumerate(iter_txt_sections(original, rule), 1):
            if count <= 100:
                sample.append(dict(name=chapter["name"], line=chapter["start_line"],
                                   excerpt=chapter["excerpt"]))
        if _stamp(original) != initial or _snapshot(directory, rule)[1] != current:
            raise CatalogConflict("预览期间书籍有变化，请重新预览")
        return dict(revision=current, chapters=sample, count=count, truncated=count > len(sample))

    with catalog_change(directory) as directory_fd:
        state, current = _snapshot(directory, rule)
        imported = state["local_import"]
        if revision != current:
            if imported.get("chapter_apply_revision") == revision and imported.get("chapter_rule") == rule:
                if directory_fd is not None:
                    os.fsync(directory_fd)
                return {"count": len(state["chapters"])}
            raise CatalogConflict("目录或规则已变化，请重新预览")
        with tempfile.TemporaryDirectory(prefix=".txt-chapters-", dir=directory.parent) as tmp:
            stage = Path(tmp)
            chapters, pending, retired = _stage(directory, stage, original, rule, state)
            if _stamp(original) != initial or _snapshot(directory, rule)[1] != current:
                raise CatalogConflict("分章期间书籍有变化，请重新预览")
            active = {row["url"] for row in chapters}
            expired = imported.get("previous_chapter_hashes") or {}
            installed = []
            try:
                for name in pending:
                    os.replace(stage / name, directory / name)
                    installed.append(directory / name)
                if directory_fd is not None and installed:
                    os.fsync(directory_fd)
                state.update(chapters=chapters, completed=[row["url"] for row in chapters],
                             failed={}, updated_at=now_iso())
                imported.update(chapter_rule=rule, chapter_apply_revision=revision,
                                previous_chapter_hashes=retired)
                atomic_write(directory / "_state.json", state)
            except BaseException:
                for path in installed:
                    path.unlink(missing_ok=True)
                raise
            # Only retire older generations after the active manifest's rename
            # is durable. At this point a sync failure must not remove its files.
            if directory_fd is not None:
                os.fsync(directory_fd)
            # Keep the last catalog's bodies for concurrent readers. A later
            # successful apply can reclaim caches two catalog versions old.
            for url, original_hash in expired.items():
                if url in active or url in retired:
                    continue
                path = directory / (cache_key_of(url) + ".cache")
                try:
                    if not path.is_symlink() and path.is_file() and _cached_body_digest(path) == original_hash:
                        path.unlink()
                except (OSError, CatalogConflict):
                    pass  # An orphan is preferable to reporting a failed committed apply.
            return {"count": len(chapters)}
