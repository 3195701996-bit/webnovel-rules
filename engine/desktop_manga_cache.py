"""Desktop-only cache grants, cold-start binding and resumable, non-destructive copies."""
from contextlib import contextmanager
from functools import lru_cache
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import sys
import tempfile
import uuid

DEFAULT = "default"


def directory(path):
    if path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError("目录不可用或已改为链接")
    return path


def hash_file(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def inventory(root):
    """Include dotfiles and empty directories. Never follow links or copy devices."""
    entries = {}
    def visit(folder):
        for child in folder.iterdir():
            info = child.lstat()
            mode = info.st_mode
            if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError(f"缓存中有链接：{child.relative_to(root)}")
            name = child.relative_to(root)
            if stat.S_ISDIR(mode):
                entries[name] = None
                visit(child)
            elif stat.S_ISREG(mode):
                entries[name] = info.st_size
            else:
                raise ValueError(f"缓存中有链接或特殊文件：{name}")
    visit(directory(root))
    return entries


def manifest(root):
    return {name: None if size is None else (size, hash_file(root / name))
            for name, size in inventory(root).items()}


def matches_contents(staged, actual, expected):
    # macOS creates AppleDouble companions on exFAT. Check every requested file
    # (including authored dotfiles); only allow genuine additional OS companions.
    for name in actual.keys() - expected.keys():
        if sys.platform != "darwin" or not name.name.startswith("._") or actual[name] is None:
            return False
        if len(name.name) == 2 or name.with_name(name.name[2:]) not in actual:
            return False
        with (staged / name).open("rb") as stream:
            if stream.read(8) != bytes.fromhex("0005160700020000"):
                return False
    return all(name in actual and actual[name] == entry for name, entry in expected.items())


def check_workspace(workspace, *, create=False):
    directory(workspace.parent)
    mark = workspace / ("owner-" + workspace.name)
    if create:
        workspace.mkdir(mode=0o700, exist_ok=True)
    directory(workspace)
    # mkdir is atomic. A crash between the two mkdirs leaves an empty directory
    # which the next startup can claim without changing any existing contents.
    if create and not any(workspace.iterdir()):
        mark.mkdir(mode=0o700)
    if not mark.is_dir() or mark.is_symlink():
        raise ValueError("目标盘上的暂存目录身份不符，请检查磁盘")


def preserve_time(source, dest):
    stamp = source.stat()
    os.utime(dest, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))


def copy_cache(source, target, workspace):
    """Prepare a private complete copy. Only the final settings write publishes it."""
    if source == target or source in workspace.parents or target in workspace.parents:
        raise ValueError("缓存目录不能重叠")
    old, existing = manifest(source), manifest(target)
    for name in old.keys() & existing.keys():
        if old[name] != existing[name]:
            raise ValueError(f"同名内容冲突：{name}")
    expected = existing | old
    check_workspace(workspace, create=True)
    staged = workspace / "cache"
    staged.mkdir(mode=0o700, exist_ok=True)
    already = manifest(staged)
    temp = workspace / "part"
    temp.unlink(missing_ok=True)
    try:
        for name, entry in expected.items():
            if name in already and entry == already[name]:
                continue
            dest = staged / name
            directory(dest.parent)
            if entry is None:
                dest.mkdir(mode=0o700, exist_ok=True)
            else:
                original = (source if name in old else target) / name
                with original.open("rb") as src, temp.open("xb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                    out.flush()
                    os.fsync(out.fileno())
                # This destination is inside the unpublished private workspace.
                # Neither the original nor any file in the existing target is replaced.
                preserve_time(original, temp)
                os.replace(temp, dest)
        # Directory timestamps can drive cache eviction too. Set them last.
        for name, entry in reversed(expected.items()):
            if entry is None:
                preserve_time((source if name in old else target) / name, staged / name)
        if not matches_contents(staged, manifest(staged), expected) or manifest(source) != old or manifest(target) != existing:
            raise ValueError("复制核对失败或内容发生变化，已保留原缓存")
    finally:
        temp.unlink(missing_ok=True)
    return sum(entry is not None for entry in old.values()), sum(entry[0] for entry in old.values() if entry)


class CacheLocations:
    def __init__(self, data):
        self.data = Path(data).resolve()
        self.control = self.data / ".manga-cache-location"
        self.record = self.control / "settings.json"
        self.default = self.data / "manga" / "_cache"
        self.bound = DEFAULT
        self.lease = None
        self.directory = str(self.default)

    @contextmanager
    def locked(self):
        from engine.txt_catalog import catalog_change

        self.control.mkdir(parents=True, exist_ok=True, mode=0o700)
        directory(self.control)
        with catalog_change(self.control):
            yield

    def read(self):
        try:
            return json.loads(self.record.read_text("utf-8"))
        except FileNotFoundError:
            return {"grants": {}, "active": DEFAULT, "pending": None, "bound": DEFAULT, "notice": ""}

    def save(self, state):
        from engine.app_utils import atomic_write

        atomic_write(self.record, state)

    def grant(self, folder, label):
        from engine.app_utils import atomic_write_text

        root = Path(folder).expanduser().resolve(strict=True)
        directory(root)
        if root == self.data or self.data in root.parents:
            raise ValueError("请选择书库数据目录以外的位置")
        with self.locked():
            state = self.read()
            for ident, grant in state["grants"].items():
                managed = Path(grant["root"]) / ("webnovel-manga-" + ident)
                if root == managed or managed in root.parents:
                    raise ValueError("请选择现有缓存以外的位置")
                if Path(grant["root"]) == root:
                    self.path(state, ident)
                    return ident
            ident = uuid.uuid4().hex
            owned = root / ("webnovel-manga-" + ident)
            owned.mkdir(mode=0o700)
            atomic_write_text(owned / "owner", ident)
            (owned / "cache").mkdir(mode=0o700)
            state["grants"][ident] = {"root": str(root), "name": label or root.name or str(root)}
            self.save(state)
            return ident

    def container(self, state, ident):
        if ident == DEFAULT:
            return self.default.parent
        grant = state["grants"].get(ident)
        if grant is None:
            raise ValueError("未授权的缓存位置")
        return Path(grant["root"]) / ("webnovel-manga-" + ident)

    def cache_leaf(self, state, ident):
        token = state.get("copies", {}).get(ident)
        if token:
            return Path(".wr-cache-" + token) / "cache"
        return Path("_cache" if ident == DEFAULT else "cache")

    def runtime_path(self, state):
        owned = self.container(state, self.bound)
        leaf = self.cache_leaf(state, self.bound)
        if self.bound == DEFAULT or os.name != "posix":
            return owned / leaf
        # A dangling link prevents makedirs() in an adapter from rebuilding the
        # missing volume's path on the system disk after a live disconnect.
        link = self.control / ("volume-" + self.bound)
        if not link.is_symlink():
            link.symlink_to(owned, target_is_directory=True)
        if link.readlink() != owned:
            raise ValueError("宿主缓存授权记录与挂载位置不符")
        return link / leaf

    def path(self, state, ident):
        path = self.container(state, ident) / self.cache_leaf(state, ident)
        if ident == DEFAULT:
            if path.resolve() != path:
                raise ValueError("默认缓存目录已改为链接")
            return path if path == self.default else directory(path)
        owned = directory(self.container(state, ident))
        mark = owned / "owner"
        if mark.is_symlink() or not mark.is_file() or mark.read_bytes() != ident.encode("ascii"):
            raise ValueError("磁盘身份不匹配")
        return directory(path)

    def available(self, state, ident):
        try:
            path = self.path(state, ident)
            # External grants require the private container and its existing cache directory.
            if path.exists() or path.is_symlink():
                directory(path)
            return os.access(path, os.W_OK) if path.exists() else ident == DEFAULT
        except (OSError, ValueError):
            return False

    def start(self, *, apply_pending=True):
        if self.lease is not None:
            return
        with self.locked():
            # Concurrent first requests can both reach the directory lock.
            if self.lease is not None:
                return
            state = self.read()
            # Running desktop engines hold shared SQLite reader locks. An extra
            # WSGI worker/reloader must join their binding, never start a copy.
            lease = sqlite3.connect(self.control / "service.sqlite3", timeout=0, isolation_level=None)
            try:
                try:
                    lease.execute("BEGIN EXCLUSIVE")
                except sqlite3.OperationalError as exc:
                    if "locked" not in str(exc):
                        raise
                    self.bound = state["bound"]
                else:
                    self._cold_start(state, apply_pending)
                    lease.execute("COMMIT")
                self.directory = str(self.runtime_path(state))
                lease.execute("BEGIN")
                lease.execute("SELECT count(*) FROM sqlite_master").fetchone()
            except BaseException:
                lease.close()
                raise
            self.lease = lease

    def _cold_start(self, state, apply_pending):
        pending = state["pending"] if apply_pending else None
        notice = ""
        if pending:
            try:
                target = self.path(state, pending["target"])
                if pending["target"] == DEFAULT:
                    target.mkdir(parents=True, exist_ok=True, mode=0o700)
                directory(target)
                with tempfile.TemporaryFile(dir=target) as probe:
                    probe.write(b"1")
                    probe.flush()
                    os.fsync(probe.fileno())
                if pending["copy"]:
                    source = self.path(state, pending["source"])
                    if source == self.default and not source.exists():
                        source.mkdir(parents=True, exist_ok=True)
                    workspace = self.container(state, pending["target"]) / (".wr-cache-" + pending["token"])
                    files, size = copy_cache(source, target, workspace)
                    state.setdefault("copies", {})[pending["target"]] = pending["token"]
                    notice = f"复制并核对了 {files} 个文件，共 {size} 字节。原缓存已保留。"
                else:
                    inventory(target)
                    notice = "已切换缓存位置，原缓存已保留。"
                state["previous"] = pending["source"]
                state["active"] = pending["target"]
                state["pending"] = None
            except (ValueError, OSError) as exc:
                notice = f"切换未完成，请检查磁盘和目录：{exc}。服务完全重启后会重试。"
        self.bound = state["active"]
        if not self.available(state, self.bound):
            previous = state.get("previous", DEFAULT)
            self.bound = previous if self.available(state, previous) else DEFAULT
            name = state["grants"].get(self.bound, {}).get("name", "书库默认位置")
            notice += f" 所选磁盘缺失或授权失效，本次回退到「{name}」。重新接入后重启可恢复。"
        state["bound"] = self.bound
        if apply_pending or notice:
            state["notice"] = notice.strip()
        if self.record.exists() or pending:
            self.save(state)

    def status(self):
        with self.locked():
            state = self.read()
            options = []
            for ident in [DEFAULT, *state["grants"]]:
                grant = state["grants"].get(ident)
                path = self.container(state, ident) / self.cache_leaf(state, ident)
                ready = self.available(state, ident)
                try:
                    free = shutil.disk_usage(path if path.exists() else self.data).free if ready else None
                except OSError:
                    free = None
                options.append({"id": ident, "name": grant["name"] if grant else "书库默认位置",
                                "path": str(path), "available": ready, "free": free,
                                "selectable": ready and (ident != self.bound or ident != state["active"])})
            pending = state["pending"]
            return {"active": state["active"], "bound": self.bound, "notice": state["notice"], "locations": options,
                    "pending": {"target": pending["target"], "copy": pending["copy"], "token": pending["token"]} if pending else None}

    def cancel(self, token):
        with self.locked():
            state = self.read()
            if not state["pending"] or state["pending"]["token"] != token:
                raise ValueError("切换计划已变化，请刷新页面")
            pending = state["pending"]
            notice = "已取消待切换计划。"
            if pending["copy"]:
                if self.available(state, pending["target"]):
                    workspace = self.container(state, pending["target"]) / (".wr-cache-" + token)
                    if workspace.exists():
                        try:
                            check_workspace(workspace)
                            from engine.app_utils import remove_tree
                            remove_tree(workspace)
                        except (OSError, ValueError):
                            notice += "未能清理未提交的副本，已保留该目录。"
                else:
                    notice += "目标盘未接入，未提交的副本保留在盘上。"
            state["pending"] = None
            state["notice"] = notice
            self.save(state)

    def schedule(self, ident, copy):
        with self.locked():
            state = self.read()
            if state["pending"]:
                raise ValueError("已有待切换计划，请刷新页面")
            if not isinstance(ident, str) or type(copy) is not bool or not self.available(state, ident):
                raise ValueError("请选择已授权且可用的磁盘位置")
            if ident == self.bound and ident == state["active"]:
                raise ValueError("该位置已经在用")
            state["pending"] = {"source": self.bound, "target": ident, "copy": copy and ident != self.bound,
                                "token": uuid.uuid4().hex}
            state["notice"] = "计划已保存，完全停止所有服务进程再启动即可生效。"
            self.save(state)


@lru_cache(maxsize=1)
def locations(data):
    return CacheLocations(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="在服务器上授权一个现有磁盘目录，用于存放本书库的漫画临时缓存")
    parser.add_argument("folder")
    parser.add_argument("--name", help="存储页中显示的名称")
    parser.add_argument("--data-dir", default=os.environ.get("WR_DATA_DIR") or str(Path(__file__).resolve().parents[1] / "data"))
    args = parser.parse_args()
    try:
        registry = locations(args.data_dir)
        ident = registry.grant(args.folder, args.name)
        print("已授权：", registry.path(registry.read(), ident))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"授权失败：{exc}\n")
