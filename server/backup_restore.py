"""Recoverable multi-directory replace. All replacement and rollback files are siblings of their target."""
from contextlib import ExitStack, contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
from uuid import uuid4

from engine import annotation_archive, restore_review, source_mgr
from engine.app_utils import atomic_write, text_write_lock
from engine.txt_catalog import catalog_change
from engine.manga.history import commit_offline_reads
from server.backup_archive import TOTAL, record_locks, target

JOURNAL = ".desktop-backup-restore"


class RolledBack(OSError):
    """All original targets have been reinstated."""


def sync_dir(directory):
    if os.name != "nt":
        fd = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def digest(path):
    if not path.exists():
        return None
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def siblings(path, token, index):
    prefix = f".reader-restore-{token}-{index}"
    return path.with_name(prefix + ".new"), path.with_name(prefix + ".old")


@contextmanager
def locked(data, sources, names, books):
    with ExitStack() as stack:
        for key in sorted(set(books)):
            if not key or Path(key).name != key or key in (".", ".."):
                raise ValueError("批注版本路径无效")
            directory = data / "books" / key
            if directory.is_dir() and not directory.is_symlink():
                stack.enter_context(catalog_change(directory))
        for name in sorted(names):
            if name.startswith("manga/_personal_metadata/"):
                stack.enter_context(text_write_lock(target(data, sources, name)))
        stack.enter_context(record_locks("manga/_library.json" in names))
        yield


def journal_path(data):
    journal = data / JOURNAL
    if journal.is_symlink():
        raise ValueError("恢复日志路径异常")
    return journal


def finish(data, sources, plan, *, invalidate_cache=True):
    journal = journal_path(data)
    token = plan["token"]
    if not re.fullmatch("[a-f0-9]{32}", token) or plan["sources"] != str(sources.resolve()):
        raise ValueError("恢复日志与当前数据目录不符")
    committed = (journal / "committed").exists() and (journal / "committed").read_bytes() == b"1"
    rollback = (journal / "prepared").exists() and not committed
    for index, row in reversed(list(enumerate(plan["entries"]))):
        path = target(data, sources, row["name"])
        new, old = siblings(path, token, index)
        if rollback:
            current = digest(path)
            if current != row["old"]:
                if current != row["new"]:
                    raise OSError("待回滚的文件另有变更，已保留原件和恢复日志")
                if row["old"] is None:
                    path.unlink()
                elif digest(old) == row["old"]:
                    os.replace(old, path)
                else:
                    raise OSError("回滚副本校验失败，已保留恢复日志")
        for temp in (new, old):
            temp.unlink(missing_ok=True)
        if path.parent.is_dir():
            sync_dir(path.parent)
    # Rename away as a unit before cleanup so crash recovery never sees half a journal.
    trash = journal.with_name(JOURNAL + ".finished")
    journal.rename(trash)
    sync_dir(data)
    shutil.rmtree(trash)
    if invalidate_cache:
        source_mgr.invalidate_sources_cache()
    return committed


def recover(data, sources):
    journal = journal_path(data)
    trash = data / (JOURNAL + ".finished")
    if trash.exists():
        shutil.rmtree(trash)
    if not journal.exists():
        return
    manifest = journal / "plan.json"
    if not manifest.exists():
        shutil.rmtree(journal)  # staging begins only after publishing the plan
        return
    plan = json.loads(manifest.read_bytes())
    with locked(data, sources, [r["name"] for r in plan["entries"]], plan["books"]):
        finish(data, sources, plan)


def private_file(path):
    return os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb")


def write_new(path, content):
    with private_file(path) as file:
        file.write(content)
        file.flush()
        os.fsync(file.fileno())


def replace_target(new, target_path):
    os.replace(new, target_path)
    sync_dir(target_path.parent)


def review_books(data, payload):
    books = {json.loads(raw)["key"] for name, raw in payload.items() if name.startswith("novel_annotations/")}
    root = data / "books"
    pending = data / annotation_archive.FOLDER
    has_pending = pending.is_dir() and not pending.is_symlink() and any(pending.glob("*.json"))
    if root.is_dir() and not root.is_symlink():
        books.update(d.name for d in root.iterdir() if not d.name.startswith(".") and not d.is_symlink()
                     and ((d / annotation_archive.marks.STORE).is_file() or (has_pending and (d / "_state.json").is_file())))
    return books


def review_snapshot(data, sources, payload):
    with locked(data, sources, payload, review_books(data, payload)):
        for name, raw in payload.items():
            if name.startswith("novel_annotations/"):
                annotation_archive.prepare_restore(data, Path(name).stem, raw)
        return restore_review.current(data, sources, catalogs_locked=True)


def restore(data, sources, payload, progress=lambda *args: None, *, expected=None, point_id=None, invalidate_cache=True):
    progress("正在准备恢复文件", 0, len(payload))
    if expected is not None and any((data / "manga/_offline_reads").glob("*.json")):
        local = review_snapshot(data, sources, payload)
        if restore_review.revision(payload, local, point_id) != expected:
            raise restore_review.StaleReview()
    commit_offline_reads(data / "manga")
    journal = journal_path(data)
    token = uuid4().hex
    books = [json.loads(raw)["key"] for name, raw in payload.items() if name.startswith("novel_annotations/")]
    if expected is not None:
        books = sorted(review_books(data, payload))
    with locked(data, sources, payload, books):
        if expected is not None:
            local = restore_review.current(data, sources, catalogs_locked=True)
            if restore_review.revision(payload, local, point_id) != expected:
                raise restore_review.StaleReview()
        rows = []
        for name in payload:
            if name.startswith("novel_annotations/"):
                payload[name] = annotation_archive.prepare_restore(data, Path(name).stem, payload[name])
            path = target(data, sources, name)
            old = digest(path)
            new = hashlib.sha256(payload[name]).hexdigest()
            # This record contains the cover itself and its file revision keys the display cache.
            if name.startswith("manga/_personal_metadata/") and old == new:
                continue
            rows.append(dict(name=name, old=old, new=new))
        if sum(map(len, payload.values())) > TOTAL:
            raise ValueError("合并后的备份超过容量上限")
        plan = dict(token=token, entries=rows, books=books, sources=str(sources.resolve()))
        journal.mkdir(mode=0o700)
        sync_dir(data)
        atomic_write(journal / "plan.json", plan)
        sync_dir(journal)
        try:
            for index, row in enumerate(rows):
                path = target(data, sources, row["name"])
                path.parent.mkdir(parents=True, exist_ok=True)
                new, old = siblings(path, token, index)
                write_new(new, payload[row["name"]])
                if row["old"] is not None:
                    with path.open("rb") as src, private_file(old) as dst:
                        mode = stat.S_IMODE(os.fstat(src.fileno()).st_mode)
                        os.chmod(new, mode)
                        os.chmod(old, mode)
                        shutil.copyfileobj(src, dst)
                        dst.flush()
                        os.fsync(dst.fileno())
                    if digest(old) != row["old"]:
                        raise ValueError("现有数据已变化，请重新选择恢复点")
                sync_dir(path.parent)
            write_new(journal / "prepared", b"1")
            sync_dir(journal)
            progress("正在写入恢复文件", 0, len(rows))
            for index, row in enumerate(rows):
                path = target(data, sources, row["name"])
                if digest(path) != row["old"]:
                    raise ValueError("现有数据已变化，请重新选择恢复点")
                replace_target(siblings(path, token, index)[0], path)
                progress("正在写入恢复文件", index + 1, len(rows))
            progress("正在确认恢复事务", len(rows), len(rows))
            write_new(journal / "commit.tmp", b"1")
            os.replace(journal / "commit.tmp", journal / "committed")
            sync_dir(journal)
        except Exception as exc:
            progress("正在核对并回滚恢复事务")
            if not finish(data, sources, plan, invalidate_cache=invalidate_cache):
                raise RolledBack("已回滚") from exc
        else:
            finish(data, sources, plan, invalidate_cache=invalidate_cache)
    return len(rows)
