"""Initialize a separate desktop library with unmodified release sources only."""
import errno
import hashlib
import os
from pathlib import Path
from tempfile import TemporaryDirectory


def initialize(data_dir, bundled):
    destination = Path(data_dir) / "sources"
    if destination.is_symlink():
        raise ValueError("个人书源目录不能是符号链接，请显式指定书源目录")
    if destination.is_dir():
        return str(destination)
    source = Path(bundled)
    manifest = (source / ".desktop-seeds.sha256").read_text(encoding="utf-8")
    destination.parent.mkdir(parents=True, exist_ok=True)
    # A concurrent reader can observe only the complete directory, even on the
    # first launch. Deleted sources in an existing library stay deleted.
    with TemporaryDirectory(dir=destination.parent, prefix=".source-seeds-") as tmp:
        batch = Path(tmp) / "sources"
        batch.mkdir(mode=0o700)
        for line in manifest.splitlines():
            checksum, name = line.split("  ", 1)
            if Path(name).name != name or not name.endswith(".json"):
                raise ValueError("内置书源清单无效")
            file = source / name
            if file.is_symlink():
                continue
            try:
                data = file.read_bytes()
            except FileNotFoundError:
                continue
            if hashlib.sha256(data).hexdigest() == checksum:
                (batch / name).write_bytes(data)
        try:
            os.rename(batch, destination)
        except OSError as exc:
            if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not destination.is_dir():
                raise
    return str(destination)
